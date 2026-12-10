import type { Branch, CommitSummary } from '../api/types';

/** Geometry. Kept here (not in CSS) so edges and node boxes always agree. */
export const NODE_W = 224;
export const NODE_H = 88;
export const GAP_X = 40;
export const LANE_H = 128;
export const LABEL_W = 156;
export const PAD_X = 16;
export const PAD_Y = 12;

export interface LaidOutNode {
  commit: CommitSummary;
  lane: number;
  rank: number;
  x: number;
  y: number;
  /** Commit that abandoned/rolled back this one, if any. */
  rolledBackBy?: string;
}

export type EdgeKind = 'parent' | 'rollback';

export interface LaidOutEdge {
  id: string;
  from: string;
  to: string;
  kind: EdgeKind;
  /** True when either end is an abandoned commit (rendered dimmed). */
  dimmed: boolean;
  /** Lane of the child, used for colouring. */
  lane: number;
  path: string;
}

export interface LaidOutLane {
  branch: Branch;
  index: number;
  y: number;
  nodeIds: string[];
}

export interface DagLayout {
  nodes: LaidOutNode[];
  edges: LaidOutEdge[];
  lanes: LaidOutLane[];
  width: number;
  height: number;
}

/**
 * Lay a commit DAG out as lanes (one per branch) × ranks (topological depth).
 * Pure and deterministic so it can be unit-tested.
 */
export function layoutDag(commits: CommitSummary[], branches: Branch[]): DagLayout {
  const laneIndex = new Map<string, number>();
  const orderedBranches = [...branches].sort(
    (a, b) => Number(b.isDefault) - Number(a.isDefault) || a.name.localeCompare(b.name),
  );
  orderedBranches.forEach((b, i) => laneIndex.set(b.id, i));

  // Commits on an unknown branch still need a lane; append synthetic ones.
  const lanesBranches: Branch[] = [...orderedBranches];
  for (const c of commits) {
    if (!laneIndex.has(c.branchId)) {
      laneIndex.set(c.branchId, lanesBranches.length);
      lanesBranches.push({
        id: c.branchId,
        sessionId: c.sessionId,
        name: c.branchId,
        headCommitId: null,
        isDefault: false,
      });
    }
  }

  const byId = new Map(commits.map((c) => [c.id, c]));

  // Process in time order so a missing/cyclic reference can never recurse.
  const sorted = [...commits].sort(
    (a, b) => a.createdAt.localeCompare(b.createdAt) || a.id.localeCompare(b.id, undefined, { numeric: true }),
  );

  const rank = new Map<string, number>();
  for (const c of sorted) {
    const deps = [...c.parentIds, ...(c.rolledBackFrom ? [c.rolledBackFrom] : [])];
    let r = 0;
    for (const d of deps) {
      const pr = rank.get(d);
      if (pr !== undefined) r = Math.max(r, pr + 1);
    }
    rank.set(c.id, r);
  }

  const rolledBackBy = new Map<string, string>();
  for (const c of commits) if (c.rolledBackFrom) rolledBackBy.set(c.rolledBackFrom, c.id);

  const nodes: LaidOutNode[] = sorted.map((c) => {
    const lane = laneIndex.get(c.branchId) ?? 0;
    const r = rank.get(c.id) ?? 0;
    return {
      commit: c,
      lane,
      rank: r,
      x: LABEL_W + PAD_X + r * (NODE_W + GAP_X),
      y: PAD_Y + lane * LANE_H + (LANE_H - NODE_H) / 2,
      rolledBackBy: rolledBackBy.get(c.id),
    };
  });
  const nodeById = new Map(nodes.map((n) => [n.commit.id, n]));

  const lanes: LaidOutLane[] = lanesBranches.map((branch, index) => ({
    branch,
    index,
    y: PAD_Y + index * LANE_H,
    nodeIds: nodes
      .filter((n) => n.lane === index)
      .sort((a, b) => a.rank - b.rank || a.commit.id.localeCompare(b.commit.id, undefined, { numeric: true }))
      .map((n) => n.commit.id),
  }));

  const edges: LaidOutEdge[] = [];
  for (const child of nodes) {
    for (const pid of child.commit.parentIds) {
      const parent = nodeById.get(pid);
      if (!parent) continue;
      const crowded = hasNodeBetween(nodes, parent, child);
      edges.push({
        id: `${pid}->${child.commit.id}`,
        from: pid,
        to: child.commit.id,
        kind: 'parent',
        dimmed: parent.commit.status === 'abandoned' || child.commit.status === 'abandoned',
        lane: child.lane,
        path: parentPath(parent, child, crowded),
      });
    }
    if (child.commit.rolledBackFrom) {
      const src = nodeById.get(child.commit.rolledBackFrom);
      if (src) {
        edges.push({
          id: `${src.commit.id}~>${child.commit.id}`,
          from: src.commit.id,
          to: child.commit.id,
          kind: 'rollback',
          dimmed: false,
          lane: child.lane,
          path: rollbackPath(src, child),
        });
      }
    }
  }

  const maxRank = nodes.reduce((m, n) => Math.max(m, n.rank), 0);
  const width = LABEL_W + PAD_X * 2 + (maxRank + 1) * NODE_W + maxRank * GAP_X;
  const height = PAD_Y * 2 + Math.max(1, lanesBranches.length) * LANE_H;

  return { nodes, edges, lanes, width, height };
}

/** True if a node sits on the same lane strictly between parent and child ranks. */
function hasNodeBetween(nodes: LaidOutNode[], parent: LaidOutNode, child: LaidOutNode): boolean {
  if (child.rank - parent.rank < 2) return false;
  return nodes.some(
    (n) =>
      (n.lane === parent.lane || n.lane === child.lane) &&
      n.rank > parent.rank &&
      n.rank < child.rank &&
      n !== parent &&
      n !== child,
  );
}

function parentPath(p: LaidOutNode, c: LaidOutNode, crowded: boolean): string {
  const x1 = p.x + NODE_W;
  const y1 = p.y + NODE_H / 2;
  const x2 = c.x;
  const y2 = c.y + NODE_H / 2;
  if (crowded) {
    // Arch over the lane so the line does not run behind intermediate cards.
    const lift = NODE_H / 2 + 22;
    const top = Math.min(y1, y2) - lift;
    return `M ${x1} ${y1} C ${x1 + 28} ${top}, ${x2 - 28} ${top}, ${x2} ${y2}`;
  }
  if (p.lane === c.lane) return `M ${x1} ${y1} L ${x2} ${y2}`;
  const dx = Math.max(24, (x2 - x1) / 2);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

/** Loop-back arc beneath the cards, from the abandoned commit to the rollback commit. */
function rollbackPath(src: LaidOutNode, dst: LaidOutNode): string {
  const x1 = src.x + NODE_W / 2;
  const y1 = src.y + NODE_H;
  const x2 = dst.x + NODE_W / 2;
  const y2 = dst.y + NODE_H;
  const drop = 22;
  return `M ${x1} ${y1} C ${x1} ${y1 + drop}, ${x2} ${y2 + drop}, ${x2} ${y2}`;
}

export type NavKey = 'ArrowLeft' | 'ArrowRight' | 'ArrowUp' | 'ArrowDown' | 'Home' | 'End';

/**
 * Keyboard navigation target for the roving-focus graph.
 *  - Left/Right: previous/next commit on the same branch; at a lane edge, follow
 *    a parent/child onto another branch.
 *  - Up/Down: nearest commit (by rank) on the adjacent non-empty branch.
 *  - Home/End: first/last commit on the current branch.
 */
export function navigate(layout: DagLayout, currentId: string, key: NavKey): string | undefined {
  const node = layout.nodes.find((n) => n.commit.id === currentId);
  if (!node) return layout.nodes[0]?.commit.id;
  const lane = layout.lanes[node.lane];
  if (!lane) return undefined;
  const idx = lane.nodeIds.indexOf(currentId);
  const rankOf = (id: string) => layout.nodes.find((n) => n.commit.id === id)?.rank ?? 0;

  switch (key) {
    case 'Home':
      return lane.nodeIds[0];
    case 'End':
      return lane.nodeIds[lane.nodeIds.length - 1];
    case 'ArrowLeft': {
      if (idx > 0) return lane.nodeIds[idx - 1];
      return node.commit.parentIds.find((p) => layout.nodes.some((n) => n.commit.id === p));
    }
    case 'ArrowRight': {
      if (idx < lane.nodeIds.length - 1) return lane.nodeIds[idx + 1];
      const children = layout.nodes
        .filter((n) => n.commit.parentIds.includes(currentId))
        .sort((a, b) => a.rank - b.rank);
      return children[0]?.commit.id;
    }
    case 'ArrowUp':
    case 'ArrowDown': {
      const step = key === 'ArrowUp' ? -1 : 1;
      for (let l = node.lane + step; l >= 0 && l < layout.lanes.length; l += step) {
        const ids = layout.lanes[l].nodeIds;
        if (ids.length === 0) continue;
        return [...ids].sort((a, b) => {
          const da = Math.abs(rankOf(a) - node.rank);
          const db = Math.abs(rankOf(b) - node.rank);
          return da - db || rankOf(a) - rankOf(b);
        })[0];
      }
      return undefined;
    }
  }
}
