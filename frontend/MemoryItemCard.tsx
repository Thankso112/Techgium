import { memo, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { MemoryItem, Retention } from '../../api/types';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Icon, Spinner } from '../../components/ui/Icon';
import { cn } from '../../lib/cn';
import { plural, timeAgo } from '../../lib/format';
import { ConfidenceBadge, TrustBadge } from './badges';
import { ItemEditor, type EditDraft } from './ItemEditor';
import { RetentionControl } from './RetentionControl';
import { useEditMemory, useRewriteMemory, useSetRetention } from './useMemoryMutations';

interface MemoryItemCardProps {
  item: MemoryItem;
  sessionId: string;
  branchId: string;
}

export const MemoryItemCard = memo(function MemoryItemCard({ item, sessionId, branchId }: MemoryItemCardProps) {
  const titleId = useId();
  const editButtonRef = useRef<HTMLButtonElement>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<EditDraft | undefined>();

  const setRetention = useSetRetention(sessionId, branchId);
  const edit = useEditMemory(sessionId, branchId);
  const trim = useRewriteMemory(sessionId, branchId, 'trim');
  const expand = useRewriteMemory(sessionId, branchId, 'expand');

  const rewriting = trim.isPending || expand.isPending;
  const busy = !!item.pending || rewriting;
  const softForgotten = item.retention.mode === 'soft_forget';

  const focusEditButton = () => setTimeout(() => editButtonRef.current?.focus(), 0);

  const changeRetention = (retention: Retention) => setRetention.mutate({ id: item.id, retention });

  const save = (next: EditDraft) => {
    setDraft(next);
    setEditing(false);
    focusEditButton();
    edit.mutate(
      { id: item.id, ...next },
      {
        // The hook already rolled the cache back and raised a toast. Reopen the
        // editor with the user's text intact so nothing they typed is lost.
        onError: () => setEditing(true),
        onSuccess: () => setDraft(undefined),
      },
    );
  };

  const cancel = () => {
    setEditing(false);
    setDraft(undefined);
    focusEditButton();
  };

  const historyLink = {
    pathname: '/history',
    search: `?${new URLSearchParams({ session: sessionId, branch: branchId, commit: item.sourceCommitId }).toString()}`,
  };

  return (
    <article
      id={`memory-item-${item.id}`}
      tabIndex={-1}
      aria-labelledby={titleId}
      aria-busy={busy || undefined}
      className={cn(
        'rounded-lg border border-line p-4 shadow-sm focus:ring-2 focus:ring-ring',
        softForgotten ? 'bg-raised' : 'bg-surface',
      )}
    >
      <header className="flex flex-wrap items-start justify-between gap-2">
        <h3 id={titleId} className="text-sm font-semibold">
          {item.title}
        </h3>
        <span role="status" className="inline-flex items-center gap-1.5 text-xs text-muted">
          {busy && (
            <>
              <Spinner size={12} />
              {rewriting ? (trim.isPending ? 'Trimming…' : 'Expanding…') : 'Saving…'}
            </>
          )}
        </span>
      </header>

      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <ConfidenceBadge value={item.confidence} />
        <TrustBadge trust={item.trust} />
        {item.sourceCount !== undefined && (
          <Badge title="Number of items condensed into this summary">
            Condenses {plural(item.sourceCount, 'item')}
          </Badge>
        )}
        <Badge>v{item.version}</Badge>
      </div>

      {editing ? (
        <div className="mt-3">
          <ItemEditor
            title={item.title}
            originalContent={item.content}
            initial={draft ?? { content: item.content, rationale: '' }}
            onSave={save}
            onCancel={cancel}
          />
        </div>
      ) : (
        <>
          <p className={cn('mt-3 text-sm leading-relaxed', softForgotten && 'text-muted')}>{item.content}</p>
          {softForgotten && (
            <p className="mt-1 text-xs text-muted">
              Soft-forgotten: kept for audit but excluded from the agent’s recall.
            </p>
          )}
          <p className="mt-2 text-xs text-muted">
            Updated {timeAgo(item.updatedAt)} · from{' '}
            <Link
              to={historyLink}
              className="rounded font-medium text-accent underline underline-offset-2"
            >
              commit {item.sourceCommitId}
            </Link>
          </p>
        </>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
        <RetentionControl itemTitle={item.title} value={item.retention} onChange={changeRetention} />

        {!editing && (
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={`Actions for ${item.title}`}>
            <Button ref={editButtonRef} onClick={() => setEditing(true)} disabled={rewriting}>
              <Icon name="edit" /> Edit
            </Button>
            <Button
              onClick={() => trim.mutate(item.id)}
              loading={trim.isPending}
              disabled={busy && !trim.isPending}
              title="Shorten this item to its essentials"
            >
              {!trim.isPending && <Icon name="trim" />} Trim
            </Button>
            <Button
              onClick={() => expand.mutate(item.id)}
              loading={expand.isPending}
              disabled={busy && !expand.isPending}
              title="Restore detail from the item’s sources"
            >
              {!expand.isPending && <Icon name="expand" />} Expand
            </Button>
          </div>
        )}
      </div>
    </article>
  );
});
