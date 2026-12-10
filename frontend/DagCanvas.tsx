import { useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import {
  LABEL_W,
  LANE_H,
  NODE_H,
  NODE_W,
  navigate as dagNavigate,
  type DagLayout,
  type NavKey,
} from '../../lib/dagLayout';
import { plural } from '../../lib/format';
import { CommitCard } from './CommitCard';

const NAV_KEYS = new Set(['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End']);
const laneVar = (i: number) => `rgb(var(--lane-${(i % 6) + 1}))`;

interface DagCanvasProps {
  layout: DagLayout;
  /** The commit whose drawer is open. */
  selectedId?: string;
  /** Branch to prefer for the initial tab stop. */
  activeBranchId?: string;
  onOpen: (commitId: string) => void;
}

/**
 * Lanes = branches, columns = topological depth. Edges are decorative SVG
 * (aria-hidden); the accessible structure is one list per branch containing a
 * button per commit, with a roving tabindex and arrow-key navigation.
 */
export function DagCanvas({ layout, selectedId, activeBranchId, onOpen }: DagCanvasProps) {
  const helpId = useId();
  const refs = useRef(new Map<string, HTMLButtonElement>());
  const [focusId, setFocusId] = useState<string | undefined>();

  const heads = useMemo(() => {
    const set = new Set<string>();
    for (const lane of layout.lanes) if (lane.branch.headCommitId) set.add(lane.branch.headCommitId);
    return set;
  }, [layout]);

  // Roving tab stop: last focused → open commit → active branch head → first node.
  const tabStop = useMemo(() => {
    const exists = (id?: string) => !!id && layout.nodes.some((n) => n.commit.id === id);
    if (exists(focusId)) return focusId;
    if (exists(selectedId)) return selectedId;
    const activeHead = layout.lanes.find((l) => l.branch.id === activeBranchId)?.branch.headCommitId;
    if (exists(activeHead ?? undefined)) return activeHead ?? undefined;
    return layout.nodes[0]?.commit.id;
  }, [focusId, selectedId, activeBranchId, layout]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!NAV_KEYS.has(e.key)) return;
    const id = (e.target as HTMLElement).closest<HTMLElement>('[data-commit-id]')?.dataset.commitId;
    if (!id) return;
    e.preventDefault();
    const next = dagNavigate(layout, id, e.key as NavKey);
    if (next && next !== id) {
      setFocusId(next);
      refs.current.get(next)?.focus();
    }
  };

  return (
    <div className="overflow-auto rounded-lg border border-line bg-surface">
      <p id={helpId} className="sr-only">
        Commit graph. Each list is a branch. Use left and right arrow keys to move along a branch, up and down to
        switch branches, Home and End to jump to the first or last commit on a branch, and Enter to open details.
      </p>

      <div
        role="group"
        aria-label="Commit graph"
        aria-describedby={helpId}
        onKeyDown={onKeyDown}
        className="relative"
        style={{ width: layout.width, height: layout.height }}
      >
        <svg
          aria-hidden="true"
          focusable="false"
          className="pointer-events-none absolute left-0 top-0"
          width={layout.width}
          height={layout.height}
        >
          <defs>
            <marker id={`${helpId}-undo`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0 0 L8 4 L0 8 z" style={{ fill: 'rgb(var(--warning))' }} />
            </marker>
          </defs>

          {layout.lanes.map((lane) =>
            lane.index % 2 === 1 ? (
              <rect
                key={lane.branch.id}
                x={0}
                y={lane.y}
                width={layout.width}
                height={LANE_H}
                style={{ fill: 'rgb(var(--raised))', fillOpacity: 0.55 }}
              />
            ) : null,
          )}

          {layout.edges.map((edge) =>
            edge.kind === 'rollback' ? (
              <path
                key={edge.id}
                d={edge.path}
                fill="none"
                strokeWidth={2}
                strokeDasharray="5 4"
                markerEnd={`url(#${helpId}-undo)`}
                style={{ stroke: 'rgb(var(--warning))' }}
              />
            ) : (
              <path
                key={edge.id}
                d={edge.path}
                fill="none"
                strokeWidth={2.5}
                strokeLinecap="round"
                strokeOpacity={edge.dimmed ? 0.4 : 1}
                strokeDasharray={edge.dimmed ? '2 5' : undefined}
                style={{ stroke: laneVar(edge.lane) }}
              />
            ),
          )}
        </svg>

        {layout.lanes.map((lane) => (
          <ul
            key={lane.branch.id}
            role="list"
            aria-label={`Branch ${lane.branch.name}, ${plural(lane.nodeIds.length, 'commit')}`}
            className="absolute left-0 m-0 list-none p-0"
            style={{ top: lane.y, height: LANE_H, width: layout.width }}
          >
            {/* Sticky lane label; decorative because the list already has an accessible name. */}
            <li
              aria-hidden="true"
              className="sticky left-0 z-20 flex items-center gap-2 border-r border-line bg-surface px-3"
              style={{ width: LABEL_W, height: LANE_H }}
            >
              <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: laneVar(lane.index) }} />
              <span className="min-w-0">
                <span className="block truncate text-sm font-semibold">{lane.branch.name}</span>
                <span className="block text-xs text-muted">
                  {lane.branch.headCommitId ? `head ${lane.branch.headCommitId}` : 'no commits'}
                </span>
              </span>
            </li>

            {layout.nodes
              .filter((n) => n.lane === lane.index)
              .map((node) => (
                <li
                  key={node.commit.id}
                  className="absolute"
                  style={{ left: node.x, top: node.y - lane.y, width: NODE_W, height: NODE_H }}
                >
                  <CommitCard
                    ref={(el) => {
                      if (el) refs.current.set(node.commit.id, el);
                      else refs.current.delete(node.commit.id);
                    }}
                    node={node}
                    branchName={lane.branch.name}
                    isHead={heads.has(node.commit.id)}
                    selected={selectedId === node.commit.id}
                    tabbable={tabStop === node.commit.id}
                    onOpen={onOpen}
                    onFocus={() => setFocusId(node.commit.id)}
                  />
                </li>
              ))}
          </ul>
        ))}
      </div>
    </div>
  );
}

/** Exposed so pages can focus a card programmatically (e.g. after closing the drawer). */
export function commitElementId(commitId: string): string {
  return `commit-${commitId}`;
}
