import type { ReactNode } from 'react';
import { useCommit } from '../../api/hooks';
import { topicLabel, type CommitSummary, type SourceKind } from '../../api/types';
import { formatDateTime } from '../../lib/format';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Drawer } from '../../components/ui/Drawer';
import { Icon } from '../../components/ui/Icon';
import { ErrorBanner, LoadingRegion, Skeleton } from '../../components/ui/States';
import { DiffView } from './DiffView';

const SOURCE_KIND: Record<SourceKind, string> = {
  conversation: 'Conversation',
  document: 'Document',
  tool: 'Tool output',
  user: 'User note',
};

interface CommitDrawerProps {
  commitId: string | undefined;
  /** Summary from the graph, so the header renders instantly while detail loads. */
  summary: CommitSummary | undefined;
  branchName: string | undefined;
  rolledBackBy: string | undefined;
  parentIds: string[];
  childIds: string[];
  onClose: () => void;
  onNavigate: (commitId: string) => void;
  /** Opens the Part B rollback flow for this commit. Hidden for already-abandoned commits. */
  onRollback?: (commitId: string) => void;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-6 last:mb-0">
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h3>
      {children}
    </section>
  );
}

export function CommitDrawer({
  commitId,
  summary,
  branchName,
  rolledBackBy,
  parentIds,
  childIds,
  onClose,
  onNavigate,
  onRollback,
}: CommitDrawerProps) {
  const detail = useCommit(commitId);
  const commit = detail.data ?? summary;
  const open = !!commitId;

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={commit ? `${commit.id} · ${topicLabel(commit)}` : `Commit ${commitId ?? ''}`}
      subtitle={commit ? commit.message : undefined}
      footer={
        parentIds.length + childIds.length > 0 || (onRollback && commit) ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
          <nav aria-label="Related commits" className="flex flex-wrap items-center gap-2">
            {parentIds.map((id) => (
              <Button key={`p-${id}`} onClick={() => onNavigate(id)}>
                <Icon name="arrowLeft" />
                Parent {id}
              </Button>
            ))}
            {childIds.map((id) => (
              <Button key={`c-${id}`} onClick={() => onNavigate(id)}>
                Child {id}
                <Icon name="arrowRight" />
              </Button>
            ))}
          </nav>
          {onRollback && commit && commit.status !== 'abandoned' && (
            <Button variant="danger" onClick={() => onRollback(commit.id)}>
              <Icon name="undo" /> Roll back…
            </Button>
          )}
          </div>
        ) : undefined
      }
    >
      {commit && (
        <div className="mb-5 flex flex-wrap items-center gap-2 text-sm text-muted">
          {branchName && <Badge icon={<Icon name="history" size={12} />}>{branchName}</Badge>}
          {commit.status === 'abandoned' && <Badge tone="warning">Abandoned</Badge>}
          {commit.parentIds.length > 1 && <Badge>Merge commit</Badge>}
          <span>
            {commit.author} · {formatDateTime(commit.createdAt)}
          </span>
        </div>
      )}

      {commit?.rolledBackFrom && (
        <p className="mb-5 flex items-start gap-2 rounded-md border border-warning bg-warning-soft p-3 text-sm text-warning">
          <Icon name="undo" size={16} className="mt-0.5 shrink-0" />
          <span>
            Rolled back from <strong>{commit.rolledBackFrom}</strong>. That commit stays in history, dimmed, for
            audit.
          </span>
        </p>
      )}
      {commit?.status === 'abandoned' && rolledBackBy && (
        <p className="mb-5 flex items-start gap-2 rounded-md border border-line-strong bg-raised p-3 text-sm">
          <Icon name="info" size={16} className="mt-0.5 shrink-0" />
          <span>
            This commit was abandoned and rolled back in <strong>{rolledBackBy}</strong>.
          </span>
        </p>
      )}

      {detail.isPending && (
        <LoadingRegion label="Loading commit details" className="space-y-5">
          <Skeleton className="h-4 w-1/3" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-4 w-1/4" />
          <Skeleton className="h-24 w-full" />
        </LoadingRegion>
      )}

      {detail.isError && (
        <ErrorBanner
          title="Couldn’t load commit details"
          message={detail.error.message}
          onRetry={() => void detail.refetch()}
          retrying={detail.isFetching}
        />
      )}

      {detail.data && (
        <>
          <Section title="Rationale">
            <p className="text-sm leading-relaxed">{detail.data.rationale}</p>
          </Section>

          <Section title={`Changes (${detail.data.changes.length})`}>
            <DiffView changes={detail.data.changes} />
          </Section>

          <Section title={`Sources (${detail.data.sources.length})`}>
            {detail.data.sources.length === 0 ? (
              <p className="text-sm text-muted">No sources were linked to this commit.</p>
            ) : (
              <ul className="space-y-2">
                {detail.data.sources.map((s) => (
                  <li key={s.id} className="flex items-center gap-2 text-sm">
                    <Badge>{SOURCE_KIND[s.kind]}</Badge>
                    <a
                      href={s.url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex min-w-0 items-center gap-1 rounded text-accent underline underline-offset-2 hover:brightness-110"
                    >
                      <span className="truncate">{s.label}</span>
                      <Icon name="external" size={14} className="shrink-0" />
                      <span className="sr-only">(opens in a new tab)</span>
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </>
      )}
    </Drawer>
  );
}
