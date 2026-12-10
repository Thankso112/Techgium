import type {
  ApiErrorBody, Branch, CommitDetail, CommitSummary, Conflict, EditMemoryBody,
  MemoryItem, Retention, Session,
} from './types';

import { currentBranchName, requireSessionId } from './scope';

/**
 * Resolves the REST base URL.
 *  - blank            -> '/api' (same origin; the Vite dev server proxies it to the backend)
 *  - 'https://host'   -> 'https://host/api' (separately hosted backend; '/api' is appended)
 *  - 'https://host/api' or '.../v1' are used as given.
 */
export function resolveApiBase(raw: string | undefined): string {
  const v = (raw ?? '').trim().replace(/\/+$/, '');
  if (!v) return '/api';
  if (/^https?:\/\//i.test(v) && !/\/(api|v1)$/i.test(v)) return `${v}/api`;
  return v;
}

export const API_BASE: string = resolveApiBase(import.meta.env.VITE_API_BASE);
export const API_KEY: string = import.meta.env.VITE_API_KEY ?? 'dev-local-change-me';

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) { super(message); this.name = 'ApiError'; this.status = status; }
}

const currentSessionId = (): Promise<string> => requireSessionId();
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: 'application/json', 'X-API-Key': API_KEY,
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}), ...init?.headers },
    });
  } catch {
    throw new ApiError(
      `Cannot reach the ContextForge backend at ${API_BASE.startsWith('http') ? API_BASE : `${window.location.origin}${API_BASE}`}. ` +
        'Check that it is running, that VITE_API_BASE points at it, and that its CORS origins include this site.',
      0,
    );
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json() as ApiErrorBody & { detail?: unknown };
      const d = body.detail;
      message = body.message || (typeof d === 'string' ? d : Array.isArray(d) ? d.map((x: any) => x?.msg ?? JSON.stringify(x)).join('; ') : message);
    } catch { /* non JSON */ }
    throw new ApiError(message, res.status);
  }
  if (res.status === 204) return undefined as T;
  return await res.json() as T;
}
export const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });
const tier = (v: string): MemoryItem['tier'] => v.toLowerCase() === 'summarize' ? 'summaries' : v.toLowerCase() === 'archive' ? 'archived' : 'keep';
export function mapNodeExport(n: any, sessionId: string, branchId: string) { return mapNode(n, sessionId, branchId); }
function mapSession(s: any): Session {
  return { id: s.id, name: s.name, description: s.metadata?.description || 'ContextForge memory workspace',
    sessionCount: 1, defaultBranchId: s.active_branch || 'main' };
}
function mapBranch(b: any): Branch {
  return { id: b.name, sessionId: b.session_id, name: b.name, headCommitId: b.head_commit_id ?? null, isDefault: b.name === 'main' };
}
function mapCommit(c: any): CommitSummary {
  return { id: c.id, sessionId: c.session_id, branchId: c.branch, parentIds: c.parent_ids || [],
    sessionIndex: 1, trigger: c.topic_label || c.trigger_reason || 'Memory update', message: c.trigger_reason || '',
    author: c.author || 'ContextForge', createdAt: c.timestamp, status: 'active',
    ...(c.is_rollback && c.rollback_target_commit_id ? { rolledBackFrom: c.rollback_target_commit_id } : {}) };
}
function mapNode(n: any, sessionId: string, branchId: string): MemoryItem {
  const rp = n.retention_policy || {};
  return { id: n.id, sessionId, branchId, tier: tier(n.tier), title: n.facets?.title || n.facets?.key || n.summary || n.content.slice(0, 64),
    content: n.content, confidence: (n.confidence ?? 100) / 100,
    trust: n.trust_level === 'user' ? 'user' : n.trust_level === 'tool' ? 'verified' : 'inferred',
    retention: { mode: rp.pin ? 'pin' : rp.decay_after_n_sessions != null ? 'decay' : rp.soft_forget ? 'soft_forget' : 'default', decayAfterSessions: rp.decay_after_n_sessions },
    version: 1, updatedAt: n.created_at, sourceCommitId: n.created_by_commit_id || '' };
}
export const api = {
  sessions: async () => (await request<any[]>('/sessions')).map(mapSession),
  branches: async (sessionId: string) => (await request<any[]>(`/sessions/${sessionId}/branches`)).map(mapBranch),
  commits: async (sessionId: string) => (await request<any[]>(`/sessions/${sessionId}/commits`)).map(mapCommit),
  commit: async (commitId: string) => {
    const sid = await currentSessionId();
    const c = mapCommit(await request<any>(`/sessions/${sid}/commits/${commitId}`));
    return { ...c, rationale: c.message, changes: [], sources: [] } as CommitDetail;
  },
  memory: async (sessionId: string, branchId: string) =>
    (await request<any[]>(`/sessions/${sessionId}/nodes?branch_name=${encodeURIComponent(branchId)}`)).map(n => mapNode(n, sessionId, branchId)),
  conflicts: async (sessionId: string) => {
    const held = await request<any[]>(`/sessions/${sessionId}/held-commits?branch_name=${encodeURIComponent(currentBranchName())}`);
    return held.map((h: any) => ({ id: h.held_id, sessionId, branchId: h.branch_name || currentBranchName(), itemTitle: h.proposed_node?.summary || h.proposed_node?.content?.slice(0, 60) || 'Pending memory', summary: h.contradiction_report?.contradictions?.[0]?.reason || h.incoming_text || 'Requires review', detectedAt: h.created_at || new Date().toISOString(), commitIds: ['', ''] })) as Conflict[];
  },
  setRetention: async (itemId: string, retention: Retention) => {
    const sid = await currentSessionId();
    const body = { content: undefined, retention_policy: { pin: retention.mode === 'pin', decay_after_n_sessions: retention.mode === 'decay' ? retention.decayAfterSessions ?? 3 : null, soft_forget: retention.mode === 'soft_forget' }, rationale: 'Updated retention policy', branch_name: currentBranchName() };
    const r = await request<any>(`/sessions/${sid}/nodes/${itemId}`, { method: 'PATCH', ...json(body) });
    const n = r.updated_node || r.node || r;
    return mapNode(n, sid, currentBranchName());
  },
  editMemory: async (itemId: string, body: EditMemoryBody) => {
    const sid = await currentSessionId();
    const r = await request<any>(`/sessions/${sid}/nodes/${itemId}`, { method: 'PATCH', ...json({ content: body.content, rationale: body.rationale, branch_name: currentBranchName() }) });
    return mapNode(r.updated_node || r.node || r, sid, currentBranchName());
  },
  trimMemory: async (itemId: string) => {
    const sid = await currentSessionId();
    const r = await request<any>(`/sessions/${sid}/nodes/${itemId}/trim`, { method: 'POST', ...json({ rationale: 'Trim memory item', branch_name: currentBranchName() }) });
    return mapNode(r.updated_node || r.node || r, sid, currentBranchName());
  },
  expandMemory: async (itemId: string) => {
    const sid = await currentSessionId();
    const r = await request<any>(`/sessions/${sid}/nodes/${itemId}/expand`, { method: 'POST', ...json({ rationale: 'Expand memory item', branch_name: currentBranchName() }) });
    return mapNode(r.updated_node || r.node || r, sid, currentBranchName());
  },
};
