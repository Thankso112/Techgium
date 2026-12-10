// MSW handlers that mirror the REAL backend contract (`/v1/sessions/{id}/...`, reached through `/api`).
// Used by the unit tests. Response shapes follow the backend's Pydantic models.
import { http, HttpResponse } from 'msw';

const S = '/api/sessions/:sid';
const now = '2026-12-09T00:00:00Z';
const commit = (id: string, label: string) => ({ id, branch: 'main', topic_label: label, trigger_reason: label, parent_ids: [], timestamp: now, session_id: 's1' });

let held = [{
  held_id: 'p1', session_id: 's1', branch_name: 'main', incoming_text: 'Rs.1,00,000', author: 'Session 4 chat',
  proposed_node: { content: 'budget is Rs.1,00,000', confidence: 72, source_link: 'Session 4 chat', facets: { key: 'budget' } },
  contradiction_report: { has_contradiction: true, contradictions: [{ existing_node_id: 'n1', kind: 'deterministic_facet', facet_key: 'budget', existing_value: 'Rs.50,000', incoming_value: 'Rs.1,00,000', reason: 'budget differs' }] },
}];
const nodes = [
  { id: 'm9', status: 'active', content: 'Phone: 98xxxxxx10', created_at: now, content_hash: 'ab12'.repeat(16), created_by_commit_id: 'c1' },
  { id: 'm-budget', status: 'active', content: 'Trip budget capped at $2,400.', created_at: now, content_hash: 'cd34'.repeat(16), created_by_commit_id: 'c1' },
];

export const handlers = [
  http.get(`${S}/held-commits`, () => HttpResponse.json(held)),
  http.post(`${S}/held-commits/:id/resolve`, ({ params }) => { held = held.filter((h) => h.held_id !== params.id); return HttpResponse.json(commit('c-held', 'Anchor updated')); }),

  http.post(`${S}/merge`, async ({ request }) => {
    const b = (await request.json()) as { dry_run?: boolean; resolutions?: unknown[] };
    const conflicts = [{ logical_node_id: 'reply_language', conflict_type: 'content_conflict', facet_key: null, ours_value: 'English', theirs_value: 'Spanish', reason: 'Concurrent content edits' }];
    if (b.dry_run) return HttpResponse.json({ merged: false, source_branch: 'travel', target_branch: 'main', conflicts });
    return b.resolutions?.length
      ? HttpResponse.json({ merged: true, source_branch: 'travel', target_branch: 'main', commit: commit('c-merge', 'Merge'), conflicts: [] })
      : HttpResponse.json({ merged: false, source_branch: 'travel', target_branch: 'main', commit: null, conflicts });
  }),

  http.get(`${S}/rollback/preview`, () => HttpResponse.json({ will_restore: [], will_revert: ['budget'], will_remove: [], will_stay_tombstoned: [] })),
  http.post(`${S}/rollback`, () => HttpResponse.json(commit('c-rb', 'Rolled back'))),

  http.post(`${S}/reconstruct`, async ({ request }) => {
    const { token_budget = 800 } = (await request.json()) as { token_budget?: number };
    const item = (id: string, view: string, included: boolean, reason: string) => ({ logical_node_id: id, rendered_text: `text of ${id}`, estimated_tokens: 40, selected_view: view, included, reason });
    return HttpResponse.json({
      route: 'precision_priority', token_budget, total_tokens_used: token_budget >= 100 ? 80 : 0,
      included_items: token_budget >= 100 ? [item('m-budget', 'content', true, 'High relevance'), item('m-trip', 'summary+facets', true, 'Compressed to fit')] : [],
      dropped_items: [item('m-old', 'dropped', false, 'No room left in the budget')],
    });
  }),
  http.get(`${S}/nodes/:id/history`, () => HttpResponse.json([{ ...commit('v9', 'Budget set') }])),
  http.get(`${S}/nodes`, () => HttpResponse.json(nodes)),
  http.get(`${S}/nodes/:id`, ({ params }) => HttpResponse.json(nodes.find((n) => n.id === params.id) ?? nodes[1])),
  http.patch(`${S}/nodes/:id`, () => HttpResponse.json({ updated_node: nodes[1] })),

  http.get(`${S}/privacy/scan`, () => HttpResponse.json(nodes.filter((n) => n.status === 'active' && n.id === 'm9').map((n) => ({ logical_node_id: n.id, spans: [], pii_tags: ['PHONE'] })))),
  http.post(`${S}/privacy/purge/:id`, ({ params }) => {
    const n = nodes.find((x) => x.id === params.id); if (n) { n.status = 'tombstoned'; n.content = ''; }
    return HttpResponse.json({ logical_node_id: params.id, key_destroyed: true, commit: commit('c-purge', 'Purge') });
  }),
  http.post(`${S}/privacy/verify/:id`, ({ params }) => HttpResponse.json({ logical_node_id: params.id, verified_unrecoverable: true, checks: [] })),
];
