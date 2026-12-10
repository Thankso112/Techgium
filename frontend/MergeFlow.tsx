import { useState } from 'react';
import { api } from './api'; import { useAsync } from './hooks';
import { Modal, Skeleton, ErrorBanner, primary, ghost } from './ui';
import type { Resolution, Commit } from './types';
const label = { left: 'Keep left', right: 'Keep right', both: 'Keep both' } as const;
export function MergeFlow({ source, target, onClose, onDone }: { source: string; target: string; onClose: () => void; onDone: (c: Commit) => void }) {
  const { data, error, loading, reload } = useAsync(() => api.detectConflicts(source, target), [source, target]);
  const [res, setRes] = useState<Record<string, Resolution>>({}); const [busy, setBusy] = useState(false); const [err, setErr] = useState<Error>();
  const set = (key: string, choice: Resolution['choice']) => setRes(r => ({ ...r, [key]: { key, choice, note: r[key]?.note } }));
  const ready = data && data.every(c => res[c.key] && (res[c.key].choice !== 'both' || res[c.key].note?.trim()));
  const submit = async () => { setBusy(true); try { onDone(await api.merge(source, target, Object.values(res))); onClose(); } catch (e) { setErr(e as Error); } finally { setBusy(false); } };
  return (
    <Modal title={`Merge “${source}” into “${target}”`} onClose={onClose}>
      {loading && <Skeleton />}{error && <ErrorBanner error={error} retry={reload} />}{err && <ErrorBanner error={err} retry={submit} />}
      {data?.length === 0 && <p>No conflicts found. The two branches can be combined cleanly.</p>}
      {!!data?.length && <>
        <p className="mb-3 text-sm">These facts differ between the branches. Choose what to keep for each one — nothing is overwritten until you decide.</p>
        <div className="grid grid-cols-[1fr_1fr] gap-x-3 text-xs font-semibold uppercase"><span>Left · {source}</span><span>Right · {target}</span></div>
        {data.map(c => { const r = res[c.key]; return (
          <fieldset key={c.key} className="my-3 rounded border border-slate-300 p-3 dark:border-slate-600">
            <legend className="px-1 font-mono text-sm">{c.key}</legend>
            <div className="grid grid-cols-2 gap-3">
              <div className={`rounded p-2 ${r?.choice === 'left' ? 'bg-indigo-100 dark:bg-indigo-900' : 'bg-slate-100 dark:bg-slate-800'}`}>{c.left}</div>
              <div className={`rounded p-2 ${r?.choice === 'right' ? 'bg-indigo-100 dark:bg-indigo-900' : 'bg-slate-100 dark:bg-slate-800'}`}>{c.right}</div></div>
            <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label={`Resolve ${c.key}`}>
              {(['left', 'right', 'both'] as const).map(k => <button key={k} aria-pressed={r?.choice === k} className={r?.choice === k ? primary : ghost} onClick={() => set(c.key, k)}>{label[k]}</button>)}</div>
            {r?.choice === 'both' && <label className="mt-2 block text-sm">Note explaining why both are kept (required)
              <input className="mt-1 w-full rounded border border-slate-400 bg-white p-1.5 dark:bg-slate-800" value={r.note ?? ''} onChange={e => setRes(s => ({ ...s, [c.key]: { ...r, note: e.target.value } }))} /></label>}
          </fieldset>); })}</>}
      <div className="mt-4 flex justify-end gap-2"><button className={ghost} onClick={onClose}>Cancel</button>
        <button className={primary} disabled={!data || busy || !ready && !!data.length} onClick={submit}>{busy ? 'Merging…' : 'Complete merge'}</button></div>
    </Modal>);
}
