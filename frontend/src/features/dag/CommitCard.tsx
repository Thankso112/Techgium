import { forwardRef, type FocusEventHandler } from 'react';
import { topicLabel } from '../../api/types';
import { cn } from '../../lib/cn';
import { timeAgo } from '../../lib/format';
import type { LaidOutNode } from '../../lib/dagLayout';
import { Badge } from '../../components/ui/Badge';
import { Icon } from '../../components/ui/Icon';

interface CommitCardProps {
  node: LaidOutNode;
  branchName: string;
  isHead: boolean;
  selected: boolean;
  /** Roving tabindex: exactly one card in the graph is in the tab order. */
  tabbable: boolean;
  onOpen: (id: string) => void;
  onFocus: FocusEventHandler<HTMLButtonElement>;
}

export const CommitCard = forwardRef<HTMLButtonElement, CommitCardProps>(function CommitCard(
  { node, branchName, isHead, selected, tabbable, onOpen, onFocus },
  ref,
) {
  const c = node.commit;
  const abandoned = c.status === 'abandoned';
  const merge = c.parentIds.length > 1;
  const laneColor = `rgb(var(--lane-${(node.lane % 6) + 1}))`;
  const label = topicLabel(c);

  const ariaLabel = [
    `${c.id}, ${label}`,
    `branch ${branchName}`,
    merge && 'merge commit',
    isHead && 'branch head',
    abandoned && `abandoned${node.rolledBackBy ? `, rolled back by ${node.rolledBackBy}` : ''}`,
    c.rolledBackFrom && `rolled back from ${c.rolledBackFrom}`,
  ]
    .filter(Boolean)
    .join(', ');

  return (
    <button
      ref={ref}
      type="button"
      id={`commit-${c.id}`}
      data-commit-id={c.id}
      tabIndex={tabbable ? 0 : -1}
      aria-haspopup="dialog"
      aria-label={ariaLabel}
      aria-current={selected ? 'true' : undefined}
      onClick={() => onOpen(c.id)}
      onFocus={onFocus}
      style={abandoned ? undefined : { borderColor: laneColor }}
      className={cn(
        'flex h-full w-full flex-col justify-between rounded-lg border-2 px-3 py-2 text-left shadow-sm transition-shadow hover:shadow-md',
        // Dimmed but still AA: swap tokens instead of using opacity on text.
        abandoned ? 'border-dashed border-line-strong bg-raised text-muted' : 'border-solid bg-surface text-fg',
        selected && 'ring-2 ring-ring ring-offset-2 ring-offset-surface',
      )}
    >
      <span className="flex items-center gap-1.5">
        <span className="font-mono text-xs font-semibold">{c.id}</span>
        {isHead && <Badge tone="accent">HEAD</Badge>}
        {merge && <Badge>Merge</Badge>}
        {abandoned && <Badge icon={<Icon name="x" size={10} />}>Abandoned</Badge>}
      </span>

      <span className="line-clamp-2 text-xs font-medium leading-4" title={label}>
        {label}
      </span>

      <span className="truncate text-xs leading-4 text-muted">
        {c.rolledBackFrom ? (
          <span className="inline-flex items-center gap-1 font-medium text-warning">
            <Icon name="undo" size={12} />
            rolled back from {c.rolledBackFrom}
          </span>
        ) : abandoned && node.rolledBackBy ? (
          <>rolled back in {node.rolledBackBy}</>
        ) : (
          <>
            {c.author} · {timeAgo(c.createdAt)}
          </>
        )}
      </span>
    </button>
  );
});
