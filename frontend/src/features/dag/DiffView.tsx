import { wordDiff, type DiffSegment } from '../../lib/diff';
import type { ChangeOp, MemoryChange, Tier } from '../../api/types';
import { Badge, type BadgeTone } from '../../components/ui/Badge';
import { cn } from '../../lib/cn';

const TIER_LABEL: Record<Tier, string> = { keep: 'Keep', summaries: 'Summaries', archived: 'Archived' };
const OP: Record<ChangeOp, { label: string; tone: BadgeTone }> = {
  add: { label: 'Added', tone: 'success' },
  update: { label: 'Updated', tone: 'info' },
  remove: { label: 'Removed', tone: 'danger' },
};

function Line({ kind, segments }: { kind: 'added' | 'removed'; segments: DiffSegment[] }) {
  const added = kind === 'added';
  return (
    <div
      className={cn(
        'flex gap-2 px-3 py-2 text-sm leading-relaxed',
        added ? 'bg-success-soft text-success' : 'bg-danger-soft text-danger',
      )}
    >
      {/* Sign + screen-reader text so the change is not conveyed by colour alone. */}
      <span aria-hidden="true" className="w-3 shrink-0 select-none font-mono font-bold">
        {added ? '+' : '−'}
      </span>
      <p className="min-w-0 break-words">
        <span className="sr-only">{added ? 'Added: ' : 'Removed: '}</span>
        {segments.map((seg, i) => {
          if (seg.type === 'same') return <span key={i}>{seg.text}</span>;
          return seg.type === 'added' ? (
            <ins key={i} className="rounded-sm bg-success/20 font-semibold no-underline">
              {seg.text}
            </ins>
          ) : (
            <del key={i} className="rounded-sm bg-danger/20 font-semibold line-through decoration-1">
              {seg.text}
            </del>
          );
        })}
      </p>
    </div>
  );
}

export function DiffView({ changes }: { changes: MemoryChange[] }) {
  if (changes.length === 0) {
    return <p className="text-sm text-muted">This commit did not change any memory items.</p>;
  }

  return (
    <ul className="space-y-3">
      {changes.map((change, i) => {
        const op = OP[change.op];
        const both = change.before !== undefined && change.after !== undefined;
        const diff = both ? wordDiff(change.before as string, change.after as string) : null;
        return (
          <li key={`${change.itemId}-${i}`} className="overflow-hidden rounded-md border border-line">
            <div className="flex flex-wrap items-center gap-2 border-b border-line bg-raised px-3 py-2">
              <Badge tone={op.tone}>{op.label}</Badge>
              <span className="text-sm font-medium">{change.itemTitle}</span>
              <span className="ml-auto text-xs text-muted">{TIER_LABEL[change.tier]}</span>
            </div>
            {change.before !== undefined && (
              <Line
                kind="removed"
                segments={diff ? diff.before : [{ type: 'same', text: change.before }]}
              />
            )}
            {change.after !== undefined && (
              <Line
                kind="added"
                segments={diff ? diff.after : [{ type: 'same', text: change.after }]}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}
