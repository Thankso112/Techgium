import { useState } from 'react';
import { api } from './api'; import { useAsync, useReloadOnServerEvent } from './hooks';
import { Skeleton, ErrorBanner, Empty, primary, ghost } from './ui';
export function PendingReview() {
  const { data, setData, error, loading, reload } = useAsync(api.pending);
  const [fail, setFail] = useState<Error>();
  const act = async (id: string, fn: () => Promise<unknown>) => {      // optimistic remove, rollback on failure
    const prev = data; setData(d => d?.filter(p => p.id !== id)); setFail(undefined);
    try { await fn(); } catch (e) { setData(prev); setFail(e as Error); }
  };
  if (loading) return <Skeleton />; if (error) return <ErrorBanner error={error} retry={reload} />;
  return (
    <section aria-labelledby="pq"><h2 id="pq" className="mb-3 text-lg font-semibold">Held for review ({data?.length ?? 0})</h2>
      {fail && <ErrorBanner error={fail} retry={reload} />}
      {!data?.length ? <Empty text="Nothing is waiting. The contradiction check hasn’t held any changes." /> :
        <ul className="space-y-3">{data.map(p => (
          <li key={p.id} className="rounded border border-slate-300 p-4 dark:border-slate-600">
            <p className="font-mono text-sm">{p.key}</p>
            <div className="my-2 grid gap-3 sm:grid-cols-2">
              <div className="rounded bg-slate-100 p-2 dark:bg-slate-800"><b className="block text-xs uppercase">Current anchor</b>{p.anchor}</div>
              <div className="rounded bg-amber-100 p-2 text-amber-950"><b className="block text-xs uppercase">Proposed change</b>{p.proposed}</div></div>
            <p className="text-sm">Confidence <b>{Math.round(p.confidence * 100)}%</b> · Source: {p.source}</p>
            <div className="mt-3 flex gap-2">
              <button className={primary} onClick={() => act(p.id, () => api.confirmPending(p.id))}>Confirm as new anchor</button>
              <button className={ghost} onClick={() => act(p.id, () => api.rejectPending(p.id))}>Reject</button></div>
          </li>))}</ul>}
    </section>);
}
