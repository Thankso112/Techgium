import { useMemo, useState } from 'react';
import { useAsync, useReloadOnServerEvent } from '../governance/hooks'; import { Skeleton, ErrorBanner, Empty, ghost } from '../governance/ui';
import { insightsApi } from './insightsApi'; import { filterAudit, toCsv, toJson, download } from './audit'; import { t } from './i18n';
import type { AuditFilter, Decision } from './types';
const inp = 'rounded border border-slate-400 bg-white p-1.5 text-sm dark:bg-slate-800';
export function AuditView() {
  const { data, error, loading, reload } = useAsync(insightsApi.audit); const [f, setF] = useState<AuditFilter>({}); useReloadOnServerEvent(reload);
  const rows = useMemo(() => filterAudit(data ?? [], f), [data, f]);
  const set = (k: keyof AuditFilter) => (e: { target: { value: string } }) => setF(s => ({ ...s, [k]: e.target.value }));
  return (
    <section aria-labelledby="au"><h2 id="au" className="mb-3 text-lg font-semibold">{t('audit.title')}</h2>
      <form role="search" className="mb-3 flex flex-wrap gap-2" onSubmit={e => e.preventDefault()}>
        <input aria-label={t('audit.search')} placeholder={t('audit.search')} className={`${inp} min-w-56 flex-1`} onChange={set('q')} />
        <select aria-label="Decision type" className={inp} onChange={set('decision')}><option value="">All decisions</option>{(['accepted', 'conflict_held', 'resolved', 'rolled_back', 'purged', 'branched', 'created', 'merge', 'rollback', 'edit', 'purge', 'confirm', 'reject'] as Decision[]).map(d => <option key={d}>{d}</option>)}</select>
        <select aria-label="Tier" className={inp} onChange={set('tier')}><option value="">All tiers</option><option>Keep</option><option>Summaries</option><option>Archived</option></select>
        <input aria-label="Commit" placeholder="Commit" className={`${inp} w-24`} onChange={set('commit')} />
        <input aria-label="Actor" placeholder="Actor" className={`${inp} w-28`} onChange={set('actor')} />
        <input aria-label="From date" type="date" className={inp} onChange={set('from')} /><input aria-label="To date" type="date" className={inp} onChange={set('to')} />
      </form>
      <div className="mb-3 flex items-center gap-2"><span className="text-sm" aria-live="polite">{rows.length} entries</span>
        <button className={ghost} disabled={!rows.length} onClick={() => download('audit.csv', 'text/csv', toCsv(rows))}>{t('audit.export.csv')}</button>
        <button className={ghost} disabled={!rows.length} onClick={() => download('audit.json', 'application/json', toJson(rows))}>{t('audit.export.json')}</button></div>
      {loading && <Skeleton />}{error && <ErrorBanner error={error} retry={reload} />}{data && !rows.length && <Empty text={t('audit.empty')} />}
      <ul className="space-y-2">{rows.map(r => (
        <li key={r.id} className="rounded border border-slate-300 p-3 text-sm dark:border-slate-600">
          <p><b className="uppercase">{r.decision}</b> · {r.commit} · {r.tier} · {r.actor} · <time dateTime={r.at}>{new Date(r.at).toLocaleString()}</time></p>
          <p className="my-1">{r.rationale} {r.sourceUrl && <a className="text-indigo-800 underline dark:text-indigo-300" href={r.sourceUrl}>Source</a>}</p>
          <div className="grid gap-2 sm:grid-cols-2"><p className="rounded bg-red-100 p-1.5 text-red-950"><b>Before:</b> {r.before}</p><p className="rounded bg-emerald-100 p-1.5 text-emerald-950"><b>After:</b> {r.after}</p></div></li>))}</ul>
    </section>);
}
