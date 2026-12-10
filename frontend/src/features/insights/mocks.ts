// NOTE: Not included in the Part C zip (its README refers to "insightsHandlers"). Illustrative sample data only.
// Everything here is simulated; evaluation points are flagged `modelled: true` on purpose.
import { http, HttpResponse } from 'msw';
import type { AuditEntry, BranchHealth, EvaluationData } from './types';

const audit: AuditEntry[] = [
  { id: 'a1', at: '2026-12-03T17:30:00Z', decision: 'merge', commit: 'v9', tier: 'Keep', actor: 'Ava Ortiz',
    rationale: 'New budget confirmed in session 5, so the reviewed branch was merged.',
    sourceUrl: 'https://contextforge.example/reviews/merge-budget-shift',
    before: 'Trip budget capped at $3,500 with up to $200 per night for lodging.',
    after: 'Trip budget capped at $2,400 with up to $120 per night for lodging.' },
  { id: 'a2', at: '2026-11-30T09:05:00Z', decision: 'rollback', commit: 'v8', tier: 'Keep', actor: 'Ravi Menon',
    rationale: 'The user later said they never wanted luxury hotels; hypothesis retracted.',
    sourceUrl: 'https://contextforge.example/sessions/s1/turns/4-2',
    before: 'Likely interested in 5-star hotels and business-class upgrades.', after: '(removed)' },
  { id: 'a3', at: '2026-11-30T08:20:00Z', decision: 'edit', commit: 'v7', tier: 'Keep', actor: 'Agent',
    rationale: 'Calendar import showed school holidays constrain travel dates.',
    before: 'Prefers aisle seats on morning departures.',
    after: 'Prefers aisle seats on morning departures. Travel windows are limited to school holidays.' },
  { id: 'a4', at: '2026-11-26T10:30:00Z', decision: 'confirm', commit: 'v4', tier: 'Keep', actor: 'Ava Ortiz',
    rationale: 'User said their budget dropped; confirmed as the new anchor.',
    before: '$3,500', after: '$2,400' },
  { id: 'a5', at: '2026-11-22T12:00:00Z', decision: 'reject', commit: 'v5', tier: 'Keep', actor: 'Maya Chen',
    rationale: 'Single passing comment is not enough evidence for a luxury preference.',
    before: '(none)', after: 'Likely interested in 5-star hotels' },
  { id: 'a6', at: '2026-11-21T14:05:00Z', decision: 'purge', commit: 'v3', tier: 'Archived', actor: 'Ravi Menon',
    rationale: 'Data-subject request to erase a phone number captured in session 2.',
    before: 'Phone: 98xxxxxx10', after: '[content destroyed]' },
];

const evaluation: EvaluationData = {
  metrics: [
    { id: 'tokens', label: 'Tokens per turn', unit: 'tokens', points: [
      { system: 'Full history', value: 6200, lo: 5900, hi: 6500, modelled: true },
      { system: 'Fixed Top-k', value: 3100, lo: 2900, hi: 3300, modelled: true },
      { system: 'ContextForge', value: 1800, lo: 1650, hi: 1950, modelled: true } ] },
    { id: 'p99', label: 'P99 latency', unit: 'ms', points: [
      { system: 'Full history', value: 2400, lo: 2200, hi: 2600, modelled: true },
      { system: 'Fixed Top-k', value: 1500, lo: 1380, hi: 1620, modelled: true },
      { system: 'ContextForge', value: 1100, lo: 980, hi: 1220, modelled: true } ] },
  ],
  overhead: [
    { component: 'Valuation scoring', ms: 12, modelled: true },
    { component: 'Contradiction check', ms: 18, modelled: true },
    { component: 'Audit write', ms: 6, modelled: true },
  ],
  ablation: [2, 4, 6, 8, 10].map((k, i) => ({
    k, adaptive: [0.71, 0.79, 0.84, 0.86, 0.87][i], fixedTopK: [0.62, 0.7, 0.76, 0.81, 0.85][i], modelled: true })),
};

const health: BranchHealth[] = [
  { branch: 'main', stalenessDays: 3, coverage: 0.91, openConflicts: 1 },
  { branch: 'feature/budget-shift', stalenessDays: 10, coverage: 0.74, openConflicts: 0 },
  { branch: 'experiment/luxury', stalenessDays: 21, coverage: 0.48, openConflicts: 3 },
];

// Backend-shaped fixtures (see backend routes: /audit, /health, /branches, /counterfactual).
const S = '/api/sessions/:sid';
const decisionOf = (d: string) => ({ merge: 'RESOLVED', rollback: 'ROLLED_BACK', edit: 'ACCEPTED', confirm: 'ACCEPTED', reject: 'CONFLICT_HELD', purge: 'PURGED' } as Record<string, string>)[d] ?? 'ACCEPTED';
const backendAudit = audit.map((a, i) => ({
  seq_id: i + 1, event_id: a.id, session_id: 's1', timestamp: a.at, actor: a.actor, action: a.decision.toUpperCase(),
  decision: decisionOf(a.decision), commit_id: a.commit, rationale: a.rationale, source_link: a.sourceUrl ?? null,
  before_hash: a.before, after_hash: a.after, metadata: { tier: a.tier },
}));
const backendHealth = (branch: string) => {
  const h = health.find((x) => x.branch === branch) ?? health[0];
  return { session_id: 's1', branch: h.branch, health_score: 80, staleness_ratio: h.stalenessDays / 30, coverage_ratio: h.coverage, open_held_conflicts: h.openConflicts };
};

export const insightsHandlers = [
  http.get(`${S}/audit`, () => HttpResponse.json(backendAudit)),
  http.get(`${S}/branches`, () => HttpResponse.json(health.map((h) => ({ name: h.branch, session_id: 's1', head_commit_id: null })))),
  http.get(`${S}/health`, ({ request }) => HttpResponse.json(backendHealth(new URL(request.url).searchParams.get('branch_name') ?? 'main'))),
  http.get(`${S}/provenance`, () => HttpResponse.json({ valuation_latency_ms: 12, nli_latency_ms: 18, audit_latency_ms: 6 })),
  http.post('/api/evaluation/run', () => HttpResponse.json({ num_turns_per_run: 1000, seeds: [11, 22], aggregates: Object.fromEntries(evaluation.metrics[0].points.map((p) => [p.system.toLowerCase().replace(/\W+/g, '_'), Object.fromEntries(['net_token_reduction_pct', 'precision_at_k', 'recall_at_k', 'drift_recovery_rate', 'contradiction_f1', 'latency_p50_ms'].map((f) => [f, { mean: 0.5, ci95_half_width: 0.05 }]))])) })),
  http.post(`${S}/counterfactual`, async ({ request }) => {
    const { query, commit_a, commit_b } = (await request.json()) as { query: string; commit_a: string; commit_b: string };
    const num = (id: string) => Number(id.replace(/\D/g, '')) || 0;
    const result = (id: string) => ({ included_items: [{ rendered_text: num(id) >= 9
      ? `At ${id}: for "${query}" I would suggest 3-star or boutique hotels within $120 per night.`
      : `At ${id}: for "${query}" I would suggest mid-range hotels up to $200 per night.` }] });
    return HttpResponse.json({ query, commit_a, commit_b, result_a: result(commit_a), result_b: result(commit_b) });
  }),
];
