import { useState } from 'react';
import { api } from './api'; import { useAsync } from './hooks';
import { Modal, Skeleton, ErrorBanner, danger, ghost } from './ui';
import type { Commit } from './types';
export function RollbackFlow({ commitId, onClose, onDone }: { commitId: string; onClose: () => void; onDone: (c: Commit) => void }) {
  const { data, error, loading, reload } = useAsync(() => api.rollbackPreview(commitId), [commitId]);
  const [ok, setOk] = useState(false); const [err, setErr] = useState<Error>(); const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { onDone(await api.rollback(commitId)); onClose(); } catch (e) { setErr(e as Error); setBusy(false); } };
  return (
    <Modal title={`Roll back commit ${commitId}`} onClose={onClose}>
      {loading && <Skeleton n={2} />}{error && <ErrorBanner error={error} retry={reload} />}{err && <ErrorBanner error={err} retry={go} />}
      {data && <><p className="mb-2 text-sm">This will change {data.length} item(s). History is preserved — the rollback is recorded as a <b>new commit</b>.</p>
        <table className="w-full text-sm"><thead><tr className="text-left"><th>Item</th><th>Now</th><th>After rollback</th></tr></thead>
          <tbody>{data.map(c => <tr key={c.key} className="border-t border-slate-300 dark:border-slate-600"><td className="py-1 font-mono">{c.key}</td><td>{c.from}</td><td className="font-semibold">{c.to}</td></tr>)}</tbody></table>
        <label className="mt-4 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={ok} onChange={e => setOk(e.target.checked)} />I understand and want to roll back.</label></>}
      <div className="mt-4 flex justify-end gap-2"><button className={ghost} onClick={onClose}>Cancel</button>
        <button className={danger} disabled={!ok || busy} onClick={go}>{busy ? 'Rolling back…' : 'Roll back'}</button></div>
    </Modal>);
}
