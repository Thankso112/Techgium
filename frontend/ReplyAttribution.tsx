import { useState } from 'react';
import { api } from './api'; import { useAsync } from './hooks';
import { Skeleton, ErrorBanner, Empty, primary, ghost } from './ui';
import type { Reply } from './types';
interface Props { onOpenMemory: (id: string) => void; onHighlightCommit: (id: string | null) => void }
export function ReplyAttribution({ onOpenMemory, onHighlightCommit }: Props) {
  const { data, error, loading, reload } = useAsync(api.replies);
  const [trace, setTrace] = useState<{ replyId: string; commitId: string; memoryId: string; text: string } | null>(null);
  const [draft, setDraft] = useState(''); const [why, setWhy] = useState(''); const [preview, setPreview] = useState<Reply[]>(); const [err, setErr] = useState<Error>();
  const [q, setQ] = useState(''); const [asking, setAsking] = useState(false);
  const run = async (fn: () => Promise<void>) => { setErr(undefined); try { await fn(); } catch (e) { setErr(e as Error); } };
  const ask = () => run(async () => { setAsking(true); try { await api.ask(q.trim()); setQ(''); reload(); } finally { setAsking(false); } });
  if (error) return <ErrorBanner error={error} retry={reload} />;
  const form = (
    <form className="mb-4 flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); if (q.trim() && !asking) void ask(); }}>
      <input aria-label="Question" className="min-w-64 flex-1 rounded border border-slate-400 bg-white p-1.5 dark:bg-slate-900" placeholder="Ask a question to see which memories answer it" value={q} onChange={e => setQ(e.target.value)} />
      <button type="submit" className={primary} disabled={!q.trim() || asking}>{asking ? 'Asking…' : 'Ask'}</button></form>);
  if (loading && !data) return <Skeleton />;
  if (!data?.length) return <section aria-label="Answers">{form}{err && <ErrorBanner error={err} retry={() => setErr(undefined)} />}<Empty text="No answers yet. Ask a question above to see the memories behind the answer." /></section>;
  return (
    <section aria-label="Answers">{form}{err && !trace && <ErrorBanner error={err} retry={() => setErr(undefined)} />}<ul className="space-y-4">{data.map(r => (
      <li key={r.id} className="rounded border border-slate-300 p-3 dark:border-slate-600">
        <p>{r.text}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2"><span className="text-xs">Memories used:</span>
          {r.memoryIds.map(m => <button key={m} className="rounded-full border border-indigo-700 px-2 py-0.5 text-xs text-indigo-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 dark:text-indigo-200" onClick={() => onOpenMemory(m)}>{m}</button>)}
          <button className={`${ghost} ml-auto`} onClick={() => run(async () => { const t = await api.trace(r.id); setTrace({ replyId: r.id, ...t }); setDraft(t.text); setPreview(undefined); onHighlightCommit(t.commitId); })}>Trace back</button></div>
        {trace?.replyId === r.id && (
          <div className="mt-3 rounded bg-slate-100 p-3 dark:bg-slate-800">
            <p className="text-sm">The bad fact came in with commit <b>{trace.commitId}</b> (highlighted in History). Patch it in place:</p>
            <label className="block text-sm">Corrected memory<textarea className="mt-1 w-full rounded border border-slate-400 bg-white p-1.5 dark:bg-slate-900" value={draft} onChange={e => setDraft(e.target.value)} /></label>
            <label className="block text-sm">Rationale (required)<input className="mt-1 w-full rounded border border-slate-400 bg-white p-1.5 dark:bg-slate-900" value={why} onChange={e => setWhy(e.target.value)} /></label>
            <div className="mt-2 flex gap-2">
              <button className={ghost} onClick={() => run(async () => setPreview(await api.replay(trace.memoryId, draft)))}>Preview replay</button>
              <button className={primary} disabled={!why.trim() || !preview} onClick={() => run(async () => { await api.patchMemory(trace.memoryId, draft, why); setTrace(null); onHighlightCommit(null); reload(); })}>Apply patch</button></div>
            {preview && <ul className="mt-2 text-sm" aria-label="Replay preview">{preview.map(p => <li key={p.id} className="border-t border-slate-300 py-1">→ {p.text}</li>)}</ul>}
            {err && <ErrorBanner error={err} retry={() => setErr(undefined)} />}
          </div>)}
      </li>))}</ul></section>);
}
