import { useState } from 'react';
import { api } from './api'; import { useAsync } from './hooks';
import { Modal, Skeleton, ErrorBanner, Empty, danger, ghost, primary } from './ui';
export function PrivacyCentre() {
  const items = useAsync(api.pii); const [sel, setSel] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState(false); const [tab, setTab] = useState<'items' | 'report'>('items');
  const report = useAsync(api.report, [tab]); const [err, setErr] = useState<Error>();
  const toggle = (id: string) => setSel(s => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const purge = async () => { try { await api.purge([...sel]); setSel(new Set()); setConfirm(false); items.reload(); } catch (e) { setErr(e as Error); } };
  return (
    <section aria-labelledby="pc"><h2 id="pc" className="mb-3 text-lg font-semibold">Privacy centre</h2>
      <div role="tablist" className="mb-3 flex gap-2">{(['items', 'report'] as const).map(t =>
        <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? primary : ghost} onClick={() => setTab(t)}>{t === 'items' ? 'Personal data' : 'Verification report'}</button>)}</div>
      {tab === 'items' ? <>
        {items.loading && <Skeleton />}{items.error && <ErrorBanner error={items.error} retry={items.reload} />}
        {items.data && !items.data.length && <Empty text="No personal data found." />}
        <ul className="space-y-2">{items.data?.map(i => (
          <li key={i.id}><label className="flex items-center gap-3 rounded border border-slate-300 p-2 dark:border-slate-600">
            <input type="checkbox" disabled={i.destroyed} checked={sel.has(i.id)} onChange={() => toggle(i.id)} />
            <span className={i.destroyed ? 'italic text-slate-600 dark:text-slate-400' : ''}>{i.destroyed ? '[content destroyed]' : i.text}</span>
            <span className="ml-auto rounded bg-rose-100 px-2 text-xs text-rose-900">{i.tag}</span></label></li>))}</ul>
        <button className={`${danger} mt-3`} disabled={!sel.size} onClick={() => setConfirm(true)}>Purge selected ({sel.size})</button></>
      : <>{report.loading && <Skeleton n={2} />}{report.error && <ErrorBanner error={report.error} retry={report.reload} />}
        <table className="w-full text-sm"><thead><tr className="text-left"><th>Item</th><th>Purged</th><th>Content hash</th><th>History kept</th></tr></thead>
          <tbody>{report.data?.map(r => <tr key={r.id} className="border-t border-slate-300"><td>{r.id}</td><td>{r.purgedAt}</td><td className="font-mono">{r.contentHash.slice(0, 12)}…</td><td>{r.historyKept ? 'Yes' : 'No'}</td></tr>)}</tbody></table></>}
      {confirm && <Modal title="Purge selected items?" onClose={() => setConfirm(false)}>
        <p><b>Content destroyed, history kept.</b> The text of {sel.size} item(s) is permanently erased and cannot be recovered. The commits stay in History, showing that something existed and was removed — but not what it said.</p>
        {err && <ErrorBanner error={err} retry={purge} />}
        <div className="mt-4 flex justify-end gap-2"><button className={ghost} onClick={() => setConfirm(false)}>Cancel</button><button className={danger} onClick={purge}>Destroy content</button></div></Modal>}
    </section>);
}
