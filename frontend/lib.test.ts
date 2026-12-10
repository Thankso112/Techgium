import { describe, expect, it } from 'vitest';
import type { Branch, CommitSummary } from '../api/types';
import { wordDiff } from './diff';
import { layoutDag, navigate } from './dagLayout';

const branch = (id: string, name: string, isDefault = false, head: string | null = null): Branch => ({
  id,
  sessionId: 's',
  name,
  isDefault,
  headCommitId: head,
});

const commit = (id: string, branchId: string, parentIds: string[], minute: number, extra: Partial<CommitSummary> = {}): CommitSummary => ({
  id,
  sessionId: 's',
  branchId,
  parentIds,
  sessionIndex: 1,
  trigger: 't',
  message: 'm',
  author: 'a',
  createdAt: `2026-01-01T00:${String(minute).padStart(2, '0')}:00Z`,
  status: 'active',
  ...extra,
});

const branches = [branch('main', 'main', true, 'v4'), branch('feat', 'feat'), branch('exp', 'exp')];
const commits = [
  commit('v1', 'main', [], 1),
  commit('v2', 'main', ['v1'], 2),
  commit('v3', 'feat', ['v2'], 3),
  commit('v4', 'main', ['v2', 'v3'], 4),
  commit('v5', 'exp', ['v2'], 5, { status: 'abandoned' }),
  commit('v6', 'exp', ['v5'], 6, { rolledBackFrom: 'v5' }),
];

describe('layoutDag', () => {
  const layout = layoutDag(commits, branches);
  const node = (id: string) => layout.nodes.find((n) => n.commit.id === id)!;

  it('puts the default branch first and one lane per branch', () => {
    expect(layout.lanes.map((l) => l.branch.name)).toEqual(['main', 'exp', 'feat']);
  });

  it('ranks children after every parent', () => {
    expect(node('v2').rank).toBeGreaterThan(node('v1').rank);
    expect(node('v4').rank).toBeGreaterThan(node('v3').rank);
    expect(node('v4').rank).toBeGreaterThan(node('v2').rank);
  });

  it('ranks a rollback after the commit it abandons', () => {
    expect(node('v6').rank).toBeGreaterThan(node('v5').rank);
  });

  it('marks the abandoned commit with its rollback and dims its edges', () => {
    expect(node('v5').rolledBackBy).toBe('v6');
    const edge = layout.edges.find((e) => e.id === 'v2->v5')!;
    expect(edge.dimmed).toBe(true);
    expect(layout.edges.some((e) => e.kind === 'rollback' && e.from === 'v5' && e.to === 'v6')).toBe(true);
  });

  it('draws two parent edges for a merge commit', () => {
    expect(layout.edges.filter((e) => e.to === 'v4' && e.kind === 'parent')).toHaveLength(2);
  });

  it('does not overlap cards in the same lane', () => {
    for (const lane of layout.lanes) {
      const xs = lane.nodeIds.map((id) => node(id).x);
      expect(new Set(xs).size).toBe(xs.length);
    }
  });

  it('survives dangling parents and unknown branches', () => {
    const odd = layoutDag([commit('x1', 'ghost', ['missing'], 1)], []);
    expect(odd.nodes).toHaveLength(1);
    expect(odd.lanes).toHaveLength(1);
    expect(odd.edges).toHaveLength(0);
  });

  it('handles an empty graph', () => {
    const empty = layoutDag([], branches);
    expect(empty.nodes).toHaveLength(0);
    expect(empty.height).toBeGreaterThan(0);
  });
});

describe('navigate', () => {
  const layout = layoutDag(commits, branches);

  it('moves along a branch and jumps with Home/End', () => {
    expect(navigate(layout, 'v1', 'ArrowRight')).toBe('v2');
    expect(navigate(layout, 'v2', 'ArrowLeft')).toBe('v1');
    expect(navigate(layout, 'v1', 'End')).toBe('v4');
    expect(navigate(layout, 'v4', 'Home')).toBe('v1');
  });

  it('follows a child onto another branch at the end of a lane', () => {
    expect(navigate(layout, 'v6', 'ArrowRight')).toBeUndefined();
    expect(navigate(layout, 'v3', 'ArrowRight')).toBe('v4');
  });

  it('switches lanes with up/down and stops at the edges', () => {
    expect(navigate(layout, 'v1', 'ArrowDown')).toBeDefined();
    expect(navigate(layout, 'v1', 'ArrowUp')).toBeUndefined();
  });
});

describe('wordDiff', () => {
  it('marks only the changed words and round-trips both sides', () => {
    const before = 'Budget capped at $3,500 per trip.';
    const after = 'Budget capped at $2,400 per trip.';
    const d = wordDiff(before, after);
    expect(d.before.map((s) => s.text).join('')).toBe(before);
    expect(d.after.map((s) => s.text).join('')).toBe(after);
    expect(d.before.filter((s) => s.type === 'removed').map((s) => s.text)).toEqual(['$3,500']);
    expect(d.after.filter((s) => s.type === 'added').map((s) => s.text)).toEqual(['$2,400']);
  });

  it('handles empty inputs', () => {
    expect(wordDiff('', 'new text').after).toEqual([{ type: 'added', text: 'new text' }]);
    expect(wordDiff('old', '').before).toEqual([{ type: 'removed', text: 'old' }]);
  });
});
