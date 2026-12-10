// NOTE: Not included in the Part C zip. Reconstructed from how the Part C components use these shapes.
export type Decision =
  | 'merge' | 'rollback' | 'edit' | 'purge' | 'confirm' | 'reject'
  // values the backend audit log emits (AuditDecision, lower-cased)
  | 'accepted' | 'conflict_held' | 'resolved' | 'rolled_back' | 'purged' | 'branched' | 'created';

export interface AuditEntry {
  id: string;
  /** ISO timestamp. */
  at: string;
  decision: Decision;
  commit: string;
  tier: string;
  actor: string;
  rationale: string;
  sourceUrl?: string;
  before: string;
  after: string;
}

export interface AuditFilter {
  q?: string;
  decision?: string;
  tier?: string;
  commit?: string;
  actor?: string;
  /** yyyy-mm-dd, inclusive. */
  from?: string;
  /** yyyy-mm-dd, inclusive. */
  to?: string;
}

export interface MetricPoint {
  system: string;
  value: number;
  /** 95% confidence interval bounds. */
  lo: number;
  hi: number;
  /** True when the number is simulated rather than measured. */
  modelled?: boolean;
}

export interface Metric {
  id: string;
  label: string;
  unit: string;
  points: MetricPoint[];
}

export interface EvaluationData {
  metrics: Metric[];
  overhead: { component: string; ms: number; modelled?: boolean }[];
  ablation: { k: number; adaptive: number; fixedTopK: number; modelled?: boolean }[];
}

export interface BranchHealth {
  branch: string;
  stalenessDays: number;
  /** 0..1 */
  coverage: number;
  openConflicts: number;
  /** 0..100. When absent the UI falls back to healthScore(). */
  score?: number;
}

export interface Pillar {
  id: string;
  name: string;
  description: string;
  screen: string;
  route: string;
}
