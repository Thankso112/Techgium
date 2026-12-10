// NOTE: Not included in the Part C zip. Reconstructed from the keys the Part C components use.
// Part A and Part B strings are not migrated here. The t() signature matches react-i18next's, so it can be swapped later.
const en = {
  'audit.title': 'Audit log',
  'audit.search': 'Search rationale, values, commit or actor',
  'audit.export.csv': 'Export CSV',
  'audit.export.json': 'Export JSON',
  'audit.empty': 'No audit entries match these filters.',
  'eval.title': 'Evaluation',
  'eval.modelled': 'modelled',
  'health.title': 'Branch health',
  'cf.title': 'Counterfactual replay',
  'cf.ask': 'Ask both',
  'pillars.title': 'Pillar map',
} as const;

export type MessageKey = keyof typeof en;

export function t(key: MessageKey): string {
  return en[key] ?? key;
}
