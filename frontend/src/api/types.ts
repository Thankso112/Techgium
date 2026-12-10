/**
 * Domain types shared by the REST client, the mock backend and the UI.
 *
 * No OpenAPI document was available when this was built, so these are the single
 * place to reconcile against the real schema (or swap for generated types).
 */

export type Tier = 'keep' | 'summaries' | 'archived';
export const TIERS: readonly Tier[] = ['keep', 'summaries', 'archived'] as const;

export type TrustLevel = 'verified' | 'user' | 'inferred' | 'unverified';

export type RetentionMode = 'default' | 'pin' | 'decay' | 'soft_forget';

export interface Retention {
  mode: RetentionMode;
  /** Only meaningful when mode === 'decay'. */
  decayAfterSessions?: number;
}

/** A governed memory workspace (e.g. one agent deployment). */
export interface Session {
  id: string;
  name: string;
  description?: string;
  /** Number of conversation sessions recorded so far. */
  sessionCount: number;
  defaultBranchId: string;
}

export interface Branch {
  id: string;
  sessionId: string;
  name: string;
  headCommitId: string | null;
  isDefault: boolean;
}

export type CommitStatus = 'active' | 'abandoned';

export interface CommitSummary {
  id: string;
  sessionId: string;
  branchId: string;
  /** Two parents = merge commit. Empty = root. */
  parentIds: string[];
  /** Which conversation session produced this commit (the "3" in "Session 3"). */
  sessionIndex: number;
  /** Why the commit happened, e.g. "Budget Constraint Shift". */
  trigger: string;
  message: string;
  author: string;
  createdAt: string;
  status: CommitStatus;
  /** Set on a commit that rolled back an abandoned commit. */
  rolledBackFrom?: string;
}

export type ChangeOp = 'add' | 'update' | 'remove';

export interface MemoryChange {
  itemId: string;
  itemTitle: string;
  tier: Tier;
  op: ChangeOp;
  before?: string;
  after?: string;
}

export type SourceKind = 'conversation' | 'document' | 'tool' | 'user';

export interface SourceLink {
  id: string;
  label: string;
  url: string;
  kind: SourceKind;
}

export interface CommitDetail extends CommitSummary {
  rationale: string;
  changes: MemoryChange[];
  sources: SourceLink[];
}

export interface MemoryItem {
  id: string;
  sessionId: string;
  branchId: string;
  tier: Tier;
  title: string;
  content: string;
  /** 0..1 */
  confidence: number;
  trust: TrustLevel;
  retention: Retention;
  version: number;
  updatedAt: string;
  sourceCommitId: string;
  /** For summaries: how many items it condenses. */
  sourceCount?: number;
  /** Client-only: an optimistic write is in flight. */
  pending?: boolean;
}

export interface Conflict {
  id: string;
  sessionId: string;
  branchId: string;
  itemTitle: string;
  summary: string;
  detectedAt: string;
  commitIds: [string, string];
}

export type RealtimeEvent =
  | { type: 'commit.created'; commit: CommitSummary }
  | { type: 'conflict.pending'; conflict: Conflict }
  | { type: 'memory.updated'; branchId: string }
  /** Raw event from the real backend: {event, session_id, timestamp, payload}. */
  | { type: 'server'; event: string; sessionId: string; payload: Record<string, any> };

/** Request bodies. */
export interface EditMemoryBody {
  content: string;
  rationale: string;
}

export interface ApiErrorBody {
  message?: string;
}

/** "Session 3 · Budget Constraint Shift" */
export function topicLabel(c: Pick<CommitSummary, 'sessionIndex' | 'trigger'>): string {
  return `Session ${c.sessionIndex} · ${c.trigger}`;
}
