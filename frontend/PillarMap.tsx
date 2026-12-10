import { t } from './i18n'; import type { Pillar } from './types';
export const PILLARS: Pillar[] = [
  { id: 'p1', name: 'Inspectable memory', description: 'Every stored fact can be viewed, edited, trimmed, expanded and pinned, with its tier, confidence and trust level.', screen: 'Memory inspector', route: '/memory' },
  { id: 'p2', name: 'Versioned history & rollback', description: 'Changes form a commit graph. Any point can be compared, and a rollback is recorded as a new commit rather than erasing history.', screen: 'DAG explorer + Rollback', route: '/history' },
  { id: 'p3', name: 'Contradiction-safe updates', description: 'Facts that contradict existing memory are held for review, and diverging branches are merged conflict by conflict.', screen: 'Pending review + Merge', route: '/governance' },
  { id: 'p4', name: 'Privacy by design', description: 'Personal data is found and its content destroyed on request, while the history proving something was removed is kept.', screen: 'Privacy centre', route: '/privacy' },
  { id: 'p5', name: 'Measured efficiency', description: 'Token savings, retrieval quality and latency are benchmarked against baselines with 95% confidence intervals.', screen: 'Evaluation', route: '/evaluation' },
  { id: 'p6', name: 'Full auditability', description: 'Every merge, rollback, edit, purge and review decision is logged with who made it and why, and can be exported.', screen: 'Audit log', route: '/audit' },
];
export function PillarMap({ pillars = PILLARS }: { pillars?: Pillar[] }) {
  return (<section aria-labelledby="pm"><h2 id="pm" className="mb-3 text-lg font-semibold">{t('pillars.title')}</h2>
    <ul className="grid gap-3 sm:grid-cols-2">{pillars.map(p => <li key={p.id} className="rounded border border-slate-300 p-3 dark:border-slate-600"><h3 className="font-semibold">{p.name}</h3><p className="text-sm">{p.description}</p>
      <a className="mt-2 inline-block text-indigo-800 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 dark:text-indigo-300" href={`${p.route}${typeof window !== 'undefined' ? window.location.search : ''}`}>See it in: {p.screen} →</a></li>)}</ul></section>);
}
