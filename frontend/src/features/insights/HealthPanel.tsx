import { useAsync, useReloadOnServerEvent } from '../governance/hooks'; import { Skeleton, ErrorBanner, Empty } from '../governance/ui';
import { insightsApi } from './insightsApi'; import { healthScore } from './audit'; import { t } from './i18n';
export function HealthPanel({ onOpenConflicts }: { onOpenConflicts?: (branch: string) => void }) {
  const { data, error, loading, reload } = useAsync(insightsApi.health);
  useReloadOnServerEvent(reload);
  if (loading && !data) return <Skeleton n={2} />; if (error) return <ErrorBanner error={error} retry={reload} />; if (!data?.length) return <Empty text="No branches yet." />;
  return (
    <section aria-labelledby="hp"><h2 id="hp" className="mb-3 text-lg font-semibold">{t('health.title')}</h2>
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{data.map(h => { const s = h.score ?? healthScore(h); const tone = s >= 75 ? 'text-emerald-800 dark:text-emerald-300' : s >= 50 ? 'text-amber-800 dark:text-amber-300' : 'text-red-800 dark:text-red-300';
        return (<li key={h.branch} className="rounded border border-slate-300 p-3 dark:border-slate-600">
          <p className="font-mono text-sm">{h.branch}</p><p className={`text-3xl font-bold ${tone}`} aria-label={`Health score ${s} out of 100`}>{s}<span className="text-base">/100</span></p>
          <dl className="mt-1 grid grid-cols-2 text-sm"><dt>Staleness</dt><dd>{h.stalenessDays} d</dd><dt>Coverage</dt><dd>{Math.round(h.coverage * 100)}%</dd><dt>Open conflicts</dt>
            <dd>{h.openConflicts > 0 && onOpenConflicts ? <button className="underline" onClick={() => onOpenConflicts(h.branch)}>{h.openConflicts}</button> : h.openConflicts}</dd></dl></li>); })}</ul>
    </section>);
}
