import type {
  Branch,
  CommitDetail,
  CommitSummary,
  Conflict,
  EditMemoryBody,
  MemoryItem,
  Retention,
  Session,
  SourceLink,
  MemoryChange,
} from '../api/types';

/* ------------------------------------------------------------------ sessions */

const sessions: Session[] = [
  {
    id: 's1',
    name: 'Trip Planner Agent',
    description: 'Long-running travel concierge',
    sessionCount: 5,
    defaultBranchId: 'b-main',
  },
  {
    id: 's2',
    name: 'Support Triage Agent',
    description: 'New workspace, no history yet',
    sessionCount: 0,
    defaultBranchId: 'b2-main',
  },
];

const branches: Branch[] = [
  { id: 'b-main', sessionId: 's1', name: 'main', headCommitId: 'v9', isDefault: true },
  { id: 'b-budget', sessionId: 's1', name: 'feature/budget-shift', headCommitId: 'v6', isDefault: false },
  { id: 'b-lux', sessionId: 's1', name: 'experiment/luxury', headCommitId: 'v8', isDefault: false },
  { id: 'b2-main', sessionId: 's2', name: 'main', headCommitId: null, isDefault: true },
];

/* ------------------------------------------------------------------- commits */

const src = (id: string, label: string, kind: SourceLink['kind'], path: string): SourceLink => ({
  id,
  label,
  kind,
  url: `https://contextforge.example/${path}`,
});

type Seed = Omit<CommitDetail, 'sessionId' | 'status'> & { status?: CommitDetail['status'] };

const seeds: Seed[] = [
  {
    id: 'v1',
    branchId: 'b-main',
    parentIds: [],
    sessionIndex: 1,
    trigger: 'Initial Onboarding',
    message: 'Capture baseline traveller profile',
    author: 'Agent',
    createdAt: '2026-11-18T09:12:00Z',
    rationale:
      'The first conversation established the home airport and who usually travels. The airport was stated explicitly; the companion detail was inferred from two mentions.',
    changes: [
      {
        itemId: 'm-home',
        itemTitle: 'Home airport',
        tier: 'keep',
        op: 'add',
        after: 'Departs from Pune (PNQ); will drive to Mumbai (BOM) only for long-haul routes.',
      },
      {
        itemId: 'm-companions',
        itemTitle: 'Travel companions',
        tier: 'keep',
        op: 'add',
        after: 'Usually travels with one partner; occasionally with a 7-year-old child who needs child-friendly activities.',
      },
    ],
    sources: [src('src-1', 'Session 1 · turns 2–4', 'conversation', 'sessions/s1/turns/1-4')],
  },
  {
    id: 'v2',
    branchId: 'b-main',
    parentIds: ['v1'],
    sessionIndex: 1,
    trigger: 'Travel Preferences Captured',
    message: 'Record seat preference and trip budget',
    author: 'Agent',
    createdAt: '2026-11-18T09:40:00Z',
    rationale:
      'User described how they like to fly and gave a budget when asked about a Lisbon trip. Budget was confirmed with a follow-up question.',
    changes: [
      {
        itemId: 'm-airline',
        itemTitle: 'Preferred airline & seat',
        tier: 'keep',
        op: 'add',
        after: 'Prefers aisle seats on morning departures; no preferred airline loyalty programme.',
      },
      {
        itemId: 'm-budget-old',
        itemTitle: 'Trip budget',
        tier: 'keep',
        op: 'add',
        after: 'Trip budget capped at $3,500 with up to $200 per night for lodging.',
      },
    ],
    sources: [
      src('src-2', 'Session 1 · turns 9–14', 'conversation', 'sessions/s1/turns/9-14'),
      src('src-3', 'Booking preferences form', 'document', 'docs/booking-preferences'),
    ],
  },
  {
    id: 'v3',
    branchId: 'b-main',
    parentIds: ['v2'],
    sessionIndex: 2,
    trigger: 'Dietary Update',
    message: 'Add dietary restrictions; summarise past trips',
    author: 'Agent',
    createdAt: '2026-11-21T14:05:00Z',
    rationale:
      'A restaurant request in Session 2 revealed dietary restrictions. Three past trips were condensed into one summary to keep the working set small.',
    changes: [
      {
        itemId: 'm-diet',
        itemTitle: 'Dietary restrictions',
        tier: 'keep',
        op: 'add',
        after: 'Vegetarian; avoids shellfish. Prefers restaurants with clearly marked vegetarian mains.',
      },
      {
        itemId: 'm-sum-trips',
        itemTitle: 'Summary · past trips',
        tier: 'summaries',
        op: 'add',
        after:
          'Three prior trips (Lisbon 2024, Kyoto 2025, Cape Town 2025) skewed toward cultural itineraries, mid-range hotels and shoulder-season dates.',
      },
    ],
    sources: [src('src-4', 'Session 2 · turns 3–6', 'conversation', 'sessions/s1/turns/2-3')],
  },
  {
    id: 'v4',
    branchId: 'b-budget',
    parentIds: ['v3'],
    sessionIndex: 3,
    trigger: 'Budget Constraint Shift',
    message: 'Lower trip budget after job change',
    author: 'Ava Ortiz',
    createdAt: '2026-11-26T10:30:00Z',
    rationale:
      'The user said their budget dropped. Branching rather than editing main lets the team review the change before it overrides a verified value.',
    changes: [
      {
        itemId: 'f-budget',
        itemTitle: 'Trip budget',
        tier: 'keep',
        op: 'update',
        before: 'Trip budget capped at $3,500 with up to $200 per night for lodging.',
        after: 'Trip budget capped at $2,400 with up to $120 per night for lodging.',
      },
    ],
    sources: [
      src('src-5', 'Session 3 · turns 1–5', 'conversation', 'sessions/s1/turns/3-1'),
      src('src-6', 'Reviewer note by Ava Ortiz', 'user', 'notes/ava-budget-shift'),
    ],
  },
  {
    id: 'v5',
    branchId: 'b-lux',
    parentIds: ['v3'],
    sessionIndex: 3,
    trigger: 'Luxury Upgrade Hypothesis',
    message: 'Hypothesis: user wants luxury tier',
    author: 'Agent',
    status: 'abandoned',
    createdAt: '2026-11-26T11:10:00Z',
    rationale:
      'The agent guessed the user wanted luxury hotels after a single comment about a nice view. Confidence was low and no source confirmed it.',
    changes: [
      {
        itemId: 'l-luxury',
        itemTitle: 'Luxury upgrade interest',
        tier: 'keep',
        op: 'add',
        after: 'Likely interested in 5-star hotels and business-class upgrades.',
      },
    ],
    sources: [src('src-7', 'Session 3 · turn 12', 'conversation', 'sessions/s1/turns/3-12')],
  },
  {
    id: 'v6',
    branchId: 'b-budget',
    parentIds: ['v4'],
    sessionIndex: 3,
    trigger: 'Hotel Tier Downgrade',
    message: 'Prefer 3-star or boutique hotels',
    author: 'Ava Ortiz',
    createdAt: '2026-11-26T15:45:00Z',
    rationale: 'Follows from the lower budget: the user explicitly asked to avoid chain luxury hotels.',
    changes: [
      {
        itemId: 'f-hotel',
        itemTitle: 'Hotel tier preference',
        tier: 'keep',
        op: 'add',
        after: 'Prefers 3-star or boutique hotels; avoid chain luxury properties.',
      },
    ],
    sources: [src('src-8', 'Session 3 · turns 14–16', 'conversation', 'sessions/s1/turns/3-14')],
  },
  {
    id: 'v7',
    branchId: 'b-main',
    parentIds: ['v3'],
    sessionIndex: 4,
    trigger: 'Calendar Merge',
    message: 'Fold school-holiday constraints into travel windows',
    author: 'Agent',
    createdAt: '2026-11-30T08:20:00Z',
    rationale:
      'A calendar import showed school holidays constrain travel dates, which changes how seat and departure preferences should be applied.',
    changes: [
      {
        itemId: 'm-airline',
        itemTitle: 'Preferred airline & seat',
        tier: 'keep',
        op: 'update',
        before: 'Prefers aisle seats on morning departures; no preferred airline loyalty programme.',
        after:
          'Prefers aisle seats on morning departures; no preferred airline loyalty programme. Travel windows are limited to school holidays.',
      },
    ],
    sources: [src('src-9', 'Imported calendar (Nov 2026)', 'tool', 'tools/calendar-import/4821')],
  },
  {
    id: 'v8',
    branchId: 'b-lux',
    parentIds: ['v5'],
    sessionIndex: 4,
    trigger: 'Luxury Hypothesis Retracted',
    message: 'Roll back the luxury hypothesis',
    author: 'Ravi Menon',
    rolledBackFrom: 'v5',
    createdAt: '2026-11-30T09:05:00Z',
    rationale:
      'The user later said they never wanted luxury. The hypothesis is removed and v5 is kept for audit but abandoned.',
    changes: [
      {
        itemId: 'l-luxury',
        itemTitle: 'Luxury upgrade interest',
        tier: 'keep',
        op: 'remove',
        before: 'Likely interested in 5-star hotels and business-class upgrades.',
      },
    ],
    sources: [src('src-10', 'Session 4 · turn 2', 'conversation', 'sessions/s1/turns/4-2')],
  },
  {
    id: 'v9',
    branchId: 'b-main',
    parentIds: ['v7', 'v6'],
    sessionIndex: 5,
    trigger: 'Budget Branch Merged',
    message: 'Merge feature/budget-shift into main',
    author: 'Ava Ortiz',
    createdAt: '2026-12-03T17:30:00Z',
    rationale:
      'The new budget was confirmed in Session 5, so the reviewed branch is merged. The old budget moves to Archived rather than being deleted.',
    changes: [
      {
        itemId: 'm-budget',
        itemTitle: 'Trip budget',
        tier: 'keep',
        op: 'update',
        before: 'Trip budget capped at $3,500 with up to $200 per night for lodging.',
        after: 'Trip budget capped at $2,400 with up to $120 per night for lodging.',
      },
      {
        itemId: 'm-hotel',
        itemTitle: 'Hotel tier preference',
        tier: 'keep',
        op: 'add',
        after: 'Prefers 3-star or boutique hotels; avoid chain luxury properties.',
      },
      {
        itemId: 'm-budget-old',
        itemTitle: 'Trip budget (superseded)',
        tier: 'archived',
        op: 'add',
        after: 'Trip budget capped at $3,500 with up to $200 per night for lodging.',
      },
    ],
    sources: [
      src('src-11', 'Session 5 · turns 1–3', 'conversation', 'sessions/s1/turns/5-1'),
      src('src-12', 'Merge review thread', 'user', 'reviews/merge-budget-shift'),
    ],
  },
];

const commits: CommitDetail[] = seeds.map((s) => ({
  ...s,
  sessionId: 's1',
  status: s.status ?? 'active',
}));

/* -------------------------------------------------------------------- memory */

type ItemSeed = Pick<MemoryItem, 'id' | 'branchId' | 'tier' | 'title' | 'content' | 'confidence' | 'trust' | 'sourceCommitId'> &
  Partial<Pick<MemoryItem, 'retention' | 'sourceCount' | 'updatedAt'>>;

const item = (s: ItemSeed): MemoryItem => ({
  sessionId: 's1',
  retention: { mode: 'default' },
  version: 1,
  updatedAt: commits.find((c) => c.id === s.sourceCommitId)?.createdAt ?? '2026-11-18T09:12:00Z',
  ...s,
});

const memory: MemoryItem[] = [
  // main
  item({ id: 'm-budget', branchId: 'b-main', tier: 'keep', title: 'Trip budget', content: 'Trip budget capped at $2,400 with up to $120 per night for lodging.', confidence: 0.94, trust: 'verified', retention: { mode: 'pin' }, sourceCommitId: 'v9' }),
  item({ id: 'm-diet', branchId: 'b-main', tier: 'keep', title: 'Dietary restrictions', content: 'Vegetarian; avoids shellfish. Prefers restaurants with clearly marked vegetarian mains.', confidence: 0.98, trust: 'user', sourceCommitId: 'v3' }),
  item({ id: 'm-airline', branchId: 'b-main', tier: 'keep', title: 'Preferred airline & seat', content: 'Prefers aisle seats on morning departures; no preferred airline loyalty programme. Travel windows are limited to school holidays.', confidence: 0.71, trust: 'inferred', retention: { mode: 'decay', decayAfterSessions: 4 }, sourceCommitId: 'v7' }),
  item({ id: 'm-home', branchId: 'b-main', tier: 'keep', title: 'Home airport', content: 'Departs from Pune (PNQ); will drive to Mumbai (BOM) only for long-haul routes.', confidence: 0.88, trust: 'user', sourceCommitId: 'v1' }),
  item({ id: 'm-companions', branchId: 'b-main', tier: 'keep', title: 'Travel companions', content: 'Usually travels with one partner; occasionally with a 7-year-old child who needs child-friendly activities.', confidence: 0.62, trust: 'inferred', sourceCommitId: 'v1' }),
  item({ id: 'm-hotel', branchId: 'b-main', tier: 'keep', title: 'Hotel tier preference', content: 'Prefers 3-star or boutique hotels; avoid chain luxury properties.', confidence: 0.77, trust: 'inferred', sourceCommitId: 'v9' }),
  item({ id: 'm-sum-trips', branchId: 'b-main', tier: 'summaries', title: 'Summary · past trips', content: 'Three prior trips (Lisbon 2024, Kyoto 2025, Cape Town 2025) skewed toward cultural itineraries, mid-range hotels and shoulder-season dates.', confidence: 0.83, trust: 'inferred', sourceCount: 3, sourceCommitId: 'v3' }),
  item({ id: 'm-sum-s12', branchId: 'b-main', tier: 'summaries', title: 'Summary · sessions 1–2 dialogue', content: 'Early conversations focused on logistics: airports, seating, dietary needs. Tone was brief and practical; the user rarely asked for sightseeing ideas.', confidence: 0.69, trust: 'inferred', sourceCount: 14, retention: { mode: 'decay', decayAfterSessions: 6 }, sourceCommitId: 'v3' }),
  item({ id: 'm-budget-old', branchId: 'b-main', tier: 'archived', title: 'Trip budget (superseded)', content: 'Trip budget capped at $3,500 with up to $200 per night for lodging.', confidence: 0.9, trust: 'user', retention: { mode: 'soft_forget' }, sourceCommitId: 'v9' }),
  item({ id: 'm-home-old', branchId: 'b-main', tier: 'archived', title: 'Previous home airport', content: 'Earlier notes mention departing from Delhi (DEL) before relocating.', confidence: 0.55, trust: 'unverified', retention: { mode: 'decay', decayAfterSessions: 2 }, sourceCommitId: 'v1' }),

  // feature/budget-shift
  item({ id: 'f-budget', branchId: 'b-budget', tier: 'keep', title: 'Trip budget', content: 'Trip budget capped at $2,400 with up to $120 per night for lodging.', confidence: 0.9, trust: 'user', sourceCommitId: 'v4' }),
  item({ id: 'f-diet', branchId: 'b-budget', tier: 'keep', title: 'Dietary restrictions', content: 'Vegetarian; avoids shellfish. Prefers restaurants with clearly marked vegetarian mains.', confidence: 0.98, trust: 'user', sourceCommitId: 'v3' }),
  item({ id: 'f-hotel', branchId: 'b-budget', tier: 'keep', title: 'Hotel tier preference', content: 'Prefers 3-star or boutique hotels; avoid chain luxury properties.', confidence: 0.77, trust: 'inferred', sourceCommitId: 'v6' }),
  item({ id: 'f-sum-trips', branchId: 'b-budget', tier: 'summaries', title: 'Summary · past trips', content: 'Three prior trips (Lisbon 2024, Kyoto 2025, Cape Town 2025) skewed toward cultural itineraries, mid-range hotels and shoulder-season dates.', confidence: 0.83, trust: 'inferred', sourceCount: 3, sourceCommitId: 'v3' }),
  item({ id: 'f-budget-old', branchId: 'b-budget', tier: 'archived', title: 'Trip budget (superseded)', content: 'Trip budget capped at $3,500 with up to $200 per night for lodging.', confidence: 0.9, trust: 'user', retention: { mode: 'soft_forget' }, sourceCommitId: 'v4' }),

  // experiment/luxury
  item({ id: 'l-budget', branchId: 'b-lux', tier: 'keep', title: 'Trip budget', content: 'Trip budget capped at $3,500 with up to $200 per night for lodging.', confidence: 0.9, trust: 'user', retention: { mode: 'pin' }, sourceCommitId: 'v2' }),
  item({ id: 'l-diet', branchId: 'b-lux', tier: 'keep', title: 'Dietary restrictions', content: 'Vegetarian; avoids shellfish. Prefers restaurants with clearly marked vegetarian mains.', confidence: 0.98, trust: 'user', sourceCommitId: 'v3' }),
  item({ id: 'l-sum-trips', branchId: 'b-lux', tier: 'summaries', title: 'Summary · past trips', content: 'Three prior trips (Lisbon 2024, Kyoto 2025, Cape Town 2025) skewed toward cultural itineraries, mid-range hotels and shoulder-season dates.', confidence: 0.83, trust: 'inferred', sourceCount: 3, sourceCommitId: 'v3' }),
];

const conflicts: Conflict[] = [];

/* ----------------------------------------------------------------- accessors */

const toSummary = ({ rationale: _r, changes: _c, sources: _s, ...summary }: CommitDetail): CommitSummary => summary;
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

export const db = {
  listSessions: (): Session[] => clone(sessions),
  listBranches: (sessionId: string): Branch[] => clone(branches.filter((b) => b.sessionId === sessionId)),
  listCommits: (sessionId: string): CommitSummary[] =>
    commits.filter((c) => c.sessionId === sessionId).map((c) => clone(toSummary(c))),
  getCommit: (id: string): CommitDetail | undefined => {
    const c = commits.find((x) => x.id === id);
    return c ? clone(c) : undefined;
  },
  listMemory: (sessionId: string, branchId: string): MemoryItem[] =>
    clone(memory.filter((m) => m.sessionId === sessionId && m.branchId === branchId)),
  listConflicts: (sessionId: string): Conflict[] => clone(conflicts.filter((c) => c.sessionId === sessionId)),

  addConflict(conflict: Conflict) {
    conflicts.push(conflict);
  },

  /** Mark a commit abandoned and record the rollback as a NEW commit on the same branch (history is kept). */
  rollbackCommit(commitId: string): CommitSummary | undefined {
    const target = commits.find((c) => c.id === commitId);
    if (!target) return undefined;
    target.status = 'abandoned';
    const inverse: MemoryChange[] = target.changes.map((ch) => ({
      ...ch,
      op: ch.op === 'add' ? 'remove' : ch.op === 'remove' ? 'add' : 'update',
      before: ch.after,
      after: ch.before,
    }));
    return db.addCommit({
      sessionId: target.sessionId,
      branchId: target.branchId,
      sessionIndex: sessions.find((s) => s.id === target.sessionId)?.sessionCount || 1,
      trigger: 'Rolled Back',
      message: `Roll back ${target.id}`,
      author: 'You',
      rationale: `Rolled back ${target.id} (${target.trigger}). The original commit is kept, dimmed, for audit.`,
      changes: inverse,
      rolledBackFrom: target.id,
    });
  },

  /** Append a commit and move the branch head. Returns the new summary. */
  addCommit(input: {
    sessionId: string;
    branchId: string;
    sessionIndex: number;
    trigger: string;
    message: string;
    author: string;
    rationale: string;
    changes: MemoryChange[];
    sources?: SourceLink[];
    rolledBackFrom?: string;
  }): CommitSummary {
    const branch = branches.find((b) => b.id === input.branchId);
    const nextNumber = commits.reduce((m, c) => Math.max(m, Number(c.id.replace(/\D/g, '')) || 0), 0) + 1;
    const commit: CommitDetail = {
      id: `v${nextNumber}`,
      sessionId: input.sessionId,
      branchId: input.branchId,
      parentIds: branch?.headCommitId ? [branch.headCommitId] : [],
      sessionIndex: input.sessionIndex,
      trigger: input.trigger,
      message: input.message,
      author: input.author,
      createdAt: new Date().toISOString(),
      status: 'active',
      rationale: input.rationale,
      changes: input.changes,
      sources: input.sources ?? [],
      ...(input.rolledBackFrom ? { rolledBackFrom: input.rolledBackFrom } : {}),
    };
    commits.push(commit);
    if (branch) branch.headCommitId = commit.id;
    return clone(toSummary(commit));
  },

  setRetention(id: string, retention: Retention): MemoryItem | undefined {
    const m = memory.find((x) => x.id === id);
    if (!m) return undefined;
    m.retention = clone(retention);
    m.version += 1;
    m.updatedAt = new Date().toISOString();
    return clone(m);
  },

  editMemory(id: string, body: EditMemoryBody): { item: MemoryItem; commit: CommitSummary } | undefined {
    const m = memory.find((x) => x.id === id);
    if (!m) return undefined;
    const before = m.content;
    const commit = db.addCommit({
      sessionId: m.sessionId,
      branchId: m.branchId,
      sessionIndex: sessions.find((s) => s.id === m.sessionId)?.sessionCount || 1,
      trigger: 'Manual Edit',
      message: `Edit "${m.title}"`,
      author: 'You',
      rationale: body.rationale,
      changes: [{ itemId: m.id, itemTitle: m.title, tier: m.tier, op: 'update', before, after: body.content }],
    });
    m.content = body.content;
    m.version += 1;
    m.trust = 'user';
    m.sourceCommitId = commit.id;
    m.updatedAt = commit.createdAt;
    return { item: clone(m), commit };
  },

  trim(id: string): MemoryItem | undefined {
    const m = memory.find((x) => x.id === id);
    if (!m) return undefined;
    const sentences = m.content.match(/[^.!?]+[.!?]*\s*/g) ?? [m.content];
    if (sentences.length > 1) {
      m.content = sentences.slice(0, Math.max(1, Math.ceil(sentences.length / 2))).join('').trim();
    } else {
      const words = m.content.split(/\s+/);
      m.content = `${words.slice(0, Math.max(4, Math.ceil(words.length * 0.6))).join(' ')}…`;
    }
    m.version += 1;
    m.updatedAt = new Date().toISOString();
    return clone(m);
  },

  expand(id: string): MemoryItem | undefined {
    const m = memory.find((x) => x.id === id);
    if (!m) return undefined;
    m.content = `${m.content.replace(/…$/, '')} Detail recovered from sources: confirmed across multiple conversation turns.`;
    m.version += 1;
    m.updatedAt = new Date().toISOString();
    return clone(m);
  },
};
