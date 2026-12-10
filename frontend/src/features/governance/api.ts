/**
 * Governance API — adapters from the backend's session-scoped `/v1/sessions/{id}/...`
 * endpoints to the shapes the Governance and Privacy components render.
 *
 * Previously these called paths that do not exist on the backend (`/pending`,
 * `/replies`, `/privacy/pii`, ...), which is why every tab showed {"detail":"Not Found"}.
 */
import { request, json, mapNodeExport } from '../../api/client';
import { currentBranchName, requireSessionId } from '../../api/scope';
import type { Conflict, Resolution, Commit, PendingCommit, Change, Reply, PiiItem } from './types';

const enc = encodeURIComponent;
const text = (v: unknown): string =>
  v === null || v === undefined ? '' : typeof v === 'string' ? v : JSON.stringify(v);
const toCommit = (c: any): Commit => ({
  id: c.id, label: c.topic_label || c.trigger_reason || 'Commit', branch: c.branch, parent: c.parent_ids?.[0],
});

/** Merge conflicts keyed by the UI key, so a resolution can be sent back with its original identifiers. */
const conflictIndex = new Map<string, { nodeId: string; facet: string | null; ours: unknown; theirs: unknown }>();
const conflictKey = (c: { logical_node_id: string; facet_key?: string | null }) =>
  c.facet_key ? `${c.logical_node_id} · ${c.facet_key}` : c.logical_node_id;

/** Replies produced by "Ask" in the Answers tab, kept per session for the current page view. */
interface StoredReply extends Reply { question: string; texts: Record<string, string> }
const replyLog = new Map<string, StoredReply[]>();

export const api = {
  // ---- Held for review (contradiction check) -------------------------------------------------
  pending: async (): Promise<PendingCommit[]> => {
    const sid = await requireSessionId();
    const held = await request<any[]>(`/sessions/${sid}/held-commits?branch_name=${enc(currentBranchName())}`);
    return held.map((h) => {
      const first = h.contradiction_report?.contradictions?.[0];
      return {
        id: h.held_id,
        key: first?.facet_key || h.proposed_node?.facets?.key || h.topic_label || h.held_id,
        anchor: text(first?.existing_value) || first?.reason || `Existing memory ${first?.existing_node_id ?? ''}`.trim(),
        proposed: text(first?.incoming_value) || h.incoming_text || h.proposed_node?.content || '',
        confidence: (h.proposed_node?.confidence ?? 100) / 100,
        source: h.proposed_node?.source_link || h.author || 'unknown',
      };
    });
  },
  confirmPending: async (id: string): Promise<Commit> => {
    const sid = await requireSessionId();
    const c = await request<any>(`/sessions/${sid}/held-commits/${enc(id)}/resolve`, {
      method: 'POST',
      ...json({ branch_name: currentBranchName(), policy: 'accept_new', rationale: 'Confirmed as new anchor in review' }),
    });
    return c ? toCommit(c) : { id, label: 'Accepted', branch: currentBranchName() };
  },
  rejectPending: async (id: string): Promise<void> => {
    const sid = await requireSessionId();
    await request<unknown>(`/sessions/${sid}/held-commits/${enc(id)}/resolve`, {
      method: 'POST',
      ...json({ branch_name: currentBranchName(), policy: 'keep_existing', rationale: 'Rejected in review' }),
    });
  },

  // ---- Merge -----------------------------------------------------------------------------------
  detectConflicts: async (source: string, target: string): Promise<Conflict[]> => {
    const sid = await requireSessionId();
    const r = await request<any>(`/sessions/${sid}/merge`, {
      method: 'POST',
      ...json({ source_branch: source, target_branch: target, dry_run: true }),
    });
    conflictIndex.clear();
    // The merge UI shows source on the left and target on the right; the backend calls target "ours".
    return (r.conflicts ?? []).map((c: any): Conflict => {
      const key = conflictKey(c);
      conflictIndex.set(key, { nodeId: c.logical_node_id, facet: c.facet_key ?? null, ours: c.ours_value, theirs: c.theirs_value });
      return { key, left: text(c.theirs_value), right: text(c.ours_value) };
    });
  },
  merge: async (source: string, target: string, resolutions: Resolution[]): Promise<Commit> => {
    const sid = await requireSessionId();
    type ManualResolution = { logical_node_id: string; facet_key: string | null; use_side?: string; resolved_value?: unknown; resolved_content?: string };
    const manual = resolutions.flatMap((r): ManualResolution[] => {
      const c = conflictIndex.get(r.key);
      if (!c) return [];
      if (r.choice === 'left') return [{ logical_node_id: c.nodeId, facet_key: c.facet, use_side: 'theirs' }];
      if (r.choice === 'right') return [{ logical_node_id: c.nodeId, facet_key: c.facet, use_side: 'ours' }];
      // "Keep both": content conflicts get both texts; facet conflicts get both values as a list.
      return [c.facet
        ? { logical_node_id: c.nodeId, facet_key: c.facet, resolved_value: [c.ours, c.theirs] }
        : { logical_node_id: c.nodeId, facet_key: null, resolved_content: `${text(c.ours)}\n${text(c.theirs)}` }];
    });
    const notes = resolutions.filter((r) => r.note?.trim()).map((r) => `${r.key}: ${r.note}`).join('; ');
    const res = await request<any>(`/sessions/${sid}/merge`, {
      method: 'POST',
      ...json({
        source_branch: source, target_branch: target, policy: 'manual', resolutions: manual,
        rationale: notes ? `Manual merge. ${notes}` : 'Manual merge resolved in the Governance view',
      }),
    });
    if (!res.merged || !res.commit) {
      throw new Error(`${res.conflicts?.length ?? 0} conflict(s) are still unresolved. Resolve each one and try again.`);
    }
    return toCommit(res.commit);
  },

  // ---- Rollback --------------------------------------------------------------------------------
  rollbackPreview: async (id: string): Promise<Change[]> => {
    const sid = await requireSessionId();
    const p = await request<any>(`/sessions/${sid}/rollback/preview?target_commit_id=${enc(id)}&branch_name=${enc(currentBranchName())}`);
    const rows = (ids: string[] | undefined, to: string, from: string): Change[] => (ids ?? []).map((key) => ({ key, from, to }));
    return [
      ...rows(p.will_revert, 'Reverted to its earlier version', 'Current version'),
      ...rows(p.will_restore, 'Restored', 'Not present'),
      ...rows(p.will_remove, 'Removed from this branch', 'Present'),
      ...rows(p.will_stay_tombstoned, 'Stays purged (content is unrecoverable)', 'Purged'),
    ];
  },
  rollback: async (id: string): Promise<Commit> => {
    const sid = await requireSessionId();
    const c = await request<any>(`/sessions/${sid}/rollback`, {
      method: 'POST',
      ...json({ target_commit_id: id, branch_name: currentBranchName(), rationale: 'Rollback confirmed in the UI' }),
    });
    return toCommit(c);
  },

  // ---- Answers & trace back ---------------------------------------------------------------------
  /** Replies asked so far for the active session (the backend does not store replies). */
  replies: async (): Promise<Reply[]> => {
    const sid = await requireSessionId();
    return (replyLog.get(sid) ?? []).map(({ id, text: t, memoryIds }) => ({ id, text: t, memoryIds }));
  },
  /** Ask a question: rebuilds context from memory and records which memories it used. */
  ask: async (question: string): Promise<Reply> => {
    const sid = await requireSessionId();
    const r = await request<any>(`/sessions/${sid}/reconstruct`, {
      method: 'POST',
      ...json({ query: question, branch_name: currentBranchName() }),
    });
    const used: any[] = (r.included_items ?? []).filter((i: any) => i.included !== false);
    const texts: Record<string, string> = {};
    used.forEach((i) => { texts[i.logical_node_id] = i.rendered_text; });
    const reply: StoredReply = {
      id: `reply_${Date.now().toString(36)}`, question,
      text: used.length ? used.map((i) => i.rendered_text).join('\n') : 'No stored memory matched this question.',
      memoryIds: used.map((i) => i.logical_node_id), texts,
    };
    replyLog.set(sid, [reply, ...(replyLog.get(sid) ?? [])]);
    return reply;
  },
  /** Which commit introduced the memory behind a reply. */
  trace: async (replyId: string) => {
    const sid = await requireSessionId();
    const reply = (replyLog.get(sid) ?? []).find((r) => r.id === replyId);
    const memoryId = reply?.memoryIds[0];
    if (!memoryId) throw new Error('This answer did not use any stored memory, so there is nothing to trace.');
    const [history, node] = await Promise.all([
      request<any[]>(`/sessions/${sid}/nodes/${enc(memoryId)}/history`),
      request<any>(`/sessions/${sid}/nodes/${enc(memoryId)}?branch_name=${enc(currentBranchName())}`),
    ]);
    const origin = [...history].sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp)))[0];
    return { commitId: origin?.id ?? node.created_by_commit_id, memoryId, text: node.content as string };
  },
  /** Shows how stored answers that used this memory would read with the corrected text. */
  replay: async (memoryId: string, corrected: string): Promise<Reply[]> => {
    const sid = await requireSessionId();
    const affected = (replyLog.get(sid) ?? []).filter((r) => r.memoryIds.includes(memoryId));
    return affected.map((r) => {
      const old = r.texts[memoryId];
      return { id: r.id, memoryIds: r.memoryIds, text: old && r.text.includes(old) ? r.text.replace(old, corrected) : corrected };
    });
  },
  patchMemory: async (id: string, content: string, rationale: string): Promise<void> => {
    const sid = await requireSessionId();
    await request<unknown>(`/sessions/${sid}/nodes/${enc(id)}`, {
      method: 'PATCH', ...json({ content, rationale, branch_name: currentBranchName() }),
    });
    // The stored answers are now stale; the next question rebuilds them from the corrected memory.
    replyLog.delete(sid);
  },

  // ---- Token budget ---------------------------------------------------------------------------
  /** What the backend would put in context for `query` within `budget` tokens, and why. */
  budget: async (query: string, budget: number) => {
    const sid = await requireSessionId();
    const r = await request<any>(`/sessions/${sid}/reconstruct`, {
      method: 'POST', ...json({ query, branch_name: currentBranchName(), token_budget: Math.max(1, budget) }),
    });
    const all: any[] = [...(r.included_items ?? []), ...(r.dropped_items ?? [])];
    const rows = all.map((i) => ({
      id: i.logical_node_id as string, text: (i.rendered_text as string) || i.logical_node_id, tokens: (i.estimated_tokens as number) ?? 0,
      // content = full text kept; summary+facets / qa_pairs = compressed view; anything else was dropped
      fate: (!i.included ? 'dropped' : i.selected_view === 'content' ? 'kept' : 'summarized') as 'kept' | 'summarized' | 'dropped',
      why: (i.reason as string) || '',
    }));
    return { rows, used: (r.total_tokens_used as number) ?? 0, route: r.route as string };
  },

  // ---- Privacy ---------------------------------------------------------------------------------
  pii: async (): Promise<PiiItem[]> => {
    const sid = await requireSessionId();
    const branch = enc(currentBranchName());
    const [scan, nodes] = await Promise.all([
      request<any[]>(`/sessions/${sid}/privacy/scan?branch_name=${branch}`),
      request<any[]>(`/sessions/${sid}/nodes?branch_name=${branch}&include_tombstoned=true`),
    ]);
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const found: PiiItem[] = scan
      .filter((s) => s.pii_tags?.length && byId.get(s.logical_node_id)?.status !== 'tombstoned')
      .map((s) => ({ id: s.logical_node_id, text: byId.get(s.logical_node_id)?.content ?? '', tag: s.pii_tags.join(', ') }));
    const purged: PiiItem[] = nodes
      .filter((n) => n.status === 'tombstoned')
      .map((n) => ({ id: n.id, text: '', tag: 'purged', destroyed: true }));
    return [...found, ...purged];
  },
  purge: async (ids: string[]): Promise<{ purged: number }> => {
    const sid = await requireSessionId();
    let purged = 0;
    for (const id of ids) {
      await request<unknown>(`/sessions/${sid}/privacy/purge/${enc(id)}`, {
        method: 'POST', ...json({ branch_name: currentBranchName(), rationale: 'Personal data purged from the Privacy centre' }),
      });
      purged += 1;
    }
    return { purged };
  },
  report: async () => {
    const sid = await requireSessionId();
    const nodes = await request<any[]>(`/sessions/${sid}/nodes?branch_name=${enc(currentBranchName())}&include_tombstoned=true`);
    const tombstoned = nodes.filter((n) => n.status === 'tombstoned');
    return Promise.all(tombstoned.map(async (n) => {
      const [verify, history] = await Promise.allSettled([
        request<any>(`/sessions/${sid}/privacy/verify/${enc(n.id)}`, { method: 'POST', ...json({ branch_name: currentBranchName(), probe_terms: [] }) }),
        request<any[]>(`/sessions/${sid}/nodes/${enc(n.id)}/history`),
      ]);
      return {
        id: n.id,
        purgedAt: new Date(n.created_at).toLocaleString(),
        contentHash: n.content_hash as string,
        historyKept: history.status === 'fulfilled' && history.value.length > 0,
        verified: verify.status === 'fulfilled' ? !!verify.value.verified_unrecoverable : undefined,
      };
    }));
  },
};
// kept so existing imports of the node mapper from this module keep working
export { mapNodeExport };
