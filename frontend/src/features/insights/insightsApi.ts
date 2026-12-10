/**
 * Insights API — adapters over the backend's session-scoped audit, health,
 * provenance, evaluation and counterfactual endpoints.
 */
import { request, json } from '../../api/client';
import { currentBranchName, requireSessionId } from '../../api/scope';
import type { AuditEntry, BranchHealth, Decision, EvaluationData, Metric } from './types';

const enc = encodeURIComponent;
const SYSTEM_LABEL: Record<string, string> = {
  contextforge: 'ContextForge', full_history: 'Full history',
  sliding_window: 'Sliding window', summarize_then_retrieve: 'Summarise + retrieve',
};

function mapAudit(e: any): AuditEntry {
  return {
    id: e.event_id, at: e.timestamp, decision: String(e.decision).toLowerCase() as Decision,
    commit: e.commit_id || '', tier: e.metadata?.tier || '', actor: e.actor, rationale: e.rationale,
    sourceUrl: e.source_link || '', before: e.before_hash || '', after: e.after_hash || '',
  };
}

let evaluationCache: EvaluationData | undefined;

export const insightsApi = {
  audit: async (): Promise<AuditEntry[]> => {
    const sid = await requireSessionId();
    return (await request<any[]>(`/sessions/${sid}/audit?limit=2000`)).map(mapAudit);
  },

  /**
   * Real benchmark run (1,000+ simulated turns against baselines, 95% CIs). It executes on the server
   * and can take a little while, so it is only requested when this view is opened.
   */
  evaluation: async (force = false): Promise<EvaluationData> => {
    if (evaluationCache && !force) return evaluationCache;
    const sid = await requireSessionId();
    const [report, prov] = await Promise.all([
      request<any>('/evaluation/run', { method: 'POST', ...json({ seeds: [11, 22], num_turns: 1000 }) }),
      request<any>(`/sessions/${sid}/provenance`).catch(() => null),
    ]);
    const agg: Record<string, any> = report.aggregates ?? {};
    const metric = (id: string, label: string, unit: string, field: string, scale = 1): Metric => ({
      id, label, unit,
      points: Object.entries(agg).map(([sys, a]) => {
        const ci = a[field];
        return {
          system: SYSTEM_LABEL[sys] ?? sys, value: +(ci.mean * scale).toFixed(2),
          lo: +((ci.mean - ci.ci95_half_width) * scale).toFixed(2), hi: +((ci.mean + ci.ci95_half_width) * scale).toFixed(2),
        };
      }),
    });
    const ms = (n: unknown) => Math.round((Number(n) || 0) * 100) / 100;
    return (evaluationCache = {
      metrics: [
        metric('tokens', 'Net token reduction', '%', 'net_token_reduction_pct'),
        metric('precision', 'Precision@k', '%', 'precision_at_k', 100),
        metric('recall', 'Recall@k', '%', 'recall_at_k', 100),
        metric('drift', 'Drift recovery rate', '%', 'drift_recovery_rate', 100),
        metric('f1', 'Contradiction F1', '%', 'contradiction_f1', 100),
        metric('p50', 'Latency P50', 'ms', 'latency_p50_ms'),
        metric('p99', 'Latency P99', 'ms', 'latency_p99_ms'),
      ],
      overhead: prov ? [
        { component: 'Valuation', ms: ms(prov.valuation_latency_ms) },
        { component: 'Facet extraction', ms: ms(prov.facet_extraction_latency_ms) },
        { component: 'Multi-view', ms: ms(prov.multiview_latency_ms) },
        { component: 'Contradiction check (NLI)', ms: ms(prov.nli_latency_ms) },
        { component: 'Boundary detection', ms: ms(prov.boundary_latency_ms) },
        { component: 'Audit', ms: ms(prov.audit_latency_ms) },
      ] : [],
      ablation: [], // the backend does not publish an adaptive-vs-fixed-k sweep
    });
  },

  health: async (): Promise<BranchHealth[]> => {
    const sid = await requireSessionId();
    const branches = await request<any[]>(`/sessions/${sid}/branches`);
    const names = branches.length ? branches.map((b) => b.name as string) : [currentBranchName()];
    return Promise.all(names.map(async (name) => {
      const h = await request<any>(`/sessions/${sid}/health?branch_name=${enc(name)}`);
      return {
        branch: h.branch, score: h.health_score, coverage: h.coverage_ratio,
        stalenessDays: Math.round((h.staleness_ratio ?? 0) * 30), openConflicts: h.open_held_conflicts,
      } as BranchHealth;
    }));
  },

  counterfactual: async (question: string, commitA: string, commitB: string) => {
    const sid = await requireSessionId();
    const r = await request<any>(`/sessions/${sid}/counterfactual`, {
      method: 'POST', ...json({ query: question, commit_a: commitA, commit_b: commitB }),
    });
    const render = (res: any) => {
      const used = (res?.included_items ?? []).map((i: any) => i.rendered_text).filter(Boolean);
      return used.length ? used.join('\n') : 'No memory matched this question at this point in history.';
    };
    return { a: render(r.result_a), b: render(r.result_b) };
  },
};
