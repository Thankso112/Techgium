import { useCallback, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { keys, useCommits } from '../../api/hooks';
import { useToast } from '../../components/ui/Toast';
import { RollbackFlow } from '../governance';
import { useScope } from '../../hooks/useScope';
import { layoutDag } from '../../lib/dagLayout';
import { plural } from '../../lib/format';
import { PageHeader } from '../../components/shell/PageHeader';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Icon } from '../../components/ui/Icon';
import { EmptyState, ErrorBanner, LoadingRegion, Skeleton } from '../../components/ui/States';
import { CommitDrawer } from './CommitDrawer';
import { DagCanvas, commitElementId } from './DagCanvas';

function GraphSkeleton() {
  return (
    <LoadingRegion label="Loading commit history" className="space-y-3 rounded-lg border border-line bg-surface p-4">
      {[0, 1, 2].map((lane) => (
        <div key={lane} className="flex items-center gap-4">
          <Skeleton className="h-10 w-32 shrink-0" />
          <div className="flex gap-6">
            {[0, 1, 2, 3].map((n) => (
              <Skeleton key={n} className="h-16 w-48" />
            ))}
          </div>
        </div>
      ))}
    </LoadingRegion>
  );
}

function Legend() {
  return (
    <ul aria-label="Legend" className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted">
      <li className="flex items-center gap-2">
        <span aria-hidden="true" className="h-3 w-8 rounded-sm border-2 border-accent bg-surface" />
        Commit (colour = branch)
      </li>
      <li className="flex items-center gap-2">
        <span aria-hidden="true" className="h-3 w-8 rounded-sm border-2 border-dashed border-line-strong bg-raised" />
        Abandoned (dimmed, still visible)
      </li>
      <li className="flex items-center gap-2">
        <Icon name="undo" size={14} className="text-warning" />
        Rolled back from…
      </li>
      <li className="flex items-center gap-2">
        <Badge tone="accent">HEAD</Badge>
        Branch head
      </li>
    </ul>
  );
}

export function HistoryPage() {
  const { sessionId, session, branches, branchId } = useScope();
  const commits = useCommits(sessionId);
  const [params, setParams] = useSearchParams();
  const openId = params.get('commit') ?? undefined;
  const qc = useQueryClient();
  const toast = useToast();
  const [rollbackId, setRollbackId] = useState<string | undefined>();

  const layout = useMemo(
    () => (commits.data && branches.data ? layoutDag(commits.data, branches.data) : undefined),
    [commits.data, branches.data],
  );

  const open = useCallback(
    (id: string) =>
      setParams((prev) => {
        const next = new URLSearchParams(prev);
        next.set('commit', id);
        return next;
      }),
    [setParams],
  );

  const close = useCallback(() => {
    const id = openId;
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete('commit');
      return next;
    });
    // Some browsers don't focus buttons on click, so restore focus explicitly.
    if (id) setTimeout(() => document.getElementById(commitElementId(id))?.focus(), 0);
  }, [openId, setParams]);

  const openNode = layout?.nodes.find((n) => n.commit.id === openId);
  const openLane = openNode ? layout?.lanes[openNode.lane] : undefined;
  const childIds = useMemo(
    () => (layout && openId ? layout.nodes.filter((n) => n.commit.parentIds.includes(openId)).map((n) => n.commit.id) : []),
    [layout, openId],
  );

  // The drawer closes first so two dialogs are never open at once.
  const startRollback = (id: string) => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete('commit');
      return next;
    });
    setRollbackId(id);
  };
  const closeRollback = () => {
    const id = rollbackId;
    setRollbackId(undefined);
    if (id) setTimeout(() => document.getElementById(commitElementId(id))?.focus(), 0);
  };
  const rolledBack = () => {
    if (sessionId) {
      void qc.invalidateQueries({ queryKey: keys.commits(sessionId) });
      void qc.invalidateQueries({ queryKey: keys.branches(sessionId) });
    }
    toast.push({
      tone: 'success',
      title: `Rolled back ${rollbackId ?? 'commit'}`,
      description: 'Recorded as a new commit. The original stays in history, dimmed.',
    });
  };

  const error = commits.error ?? branches.error;

  return (
    <>
      <PageHeader
        title="History"
        description={
          <>
            Every change to memory as a commit graph. Branches are lanes; abandoned commits stay visible so reviewers
            can see what was tried and rolled back.
          </>
        }
        actions={
          layout && layout.nodes.length > 0 ? (
            <Badge>
              {plural(layout.nodes.length, 'commit')} · {plural(layout.lanes.length, 'branch', 'branches')}
            </Badge>
          ) : undefined
        }
      />

      {(commits.isPending || branches.isPending) && !error ? (
        <GraphSkeleton />
      ) : error ? (
        <ErrorBanner
          title="Couldn’t load the commit graph"
          message={error.message}
          retrying={commits.isFetching || branches.isFetching}
          onRetry={() => {
            void commits.refetch();
            void branches.refetch();
          }}
        />
      ) : layout && layout.nodes.length === 0 ? (
        <EmptyState
          icon="history"
          title="No commits yet"
          description={`${session?.name ?? 'This session'} has no history. Commits appear here as soon as the agent writes to memory.`}
          action={
            <Button onClick={() => void commits.refetch()}>
              <Icon name="refresh" /> Check again
            </Button>
          }
        />
      ) : layout ? (
        <>
          <Legend />
          <DagCanvas layout={layout} selectedId={openId} activeBranchId={branchId} onOpen={open} />
        </>
      ) : null}

      <CommitDrawer
        commitId={openId}
        summary={openNode?.commit}
        branchName={openLane?.branch.name}
        rolledBackBy={openNode?.rolledBackBy}
        parentIds={openNode?.commit.parentIds ?? []}
        childIds={childIds}
        onClose={close}
        onNavigate={open}
        onRollback={startRollback}
      />

      {rollbackId && <RollbackFlow commitId={rollbackId} onClose={closeRollback} onDone={rolledBack} />}
    </>
  );
}
