import { useId, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { keys } from '../../api/hooks';
import { useScope } from '../../hooks/useScope';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../components/ui/Button';
import { EmptyState, LoadingRegion, Skeleton } from '../../components/ui/States';
import { Tabs, type TabItem } from '../../components/ui/Tabs';
import { useToast } from '../../components/ui/Toast';
import { MergeFlow, PendingReview, ReplyAttribution, LiveTokenBudget } from '../governance';

const TABS: TabItem[] = [
  { id: 'review', label: 'Held for review' },
  { id: 'merge', label: 'Merge branches' },
  { id: 'answers', label: 'Answers & trace back' },
  { id: 'budget', label: 'Token budget' },
];

/** Builds a URL search string that keeps the active session/branch. */
function useScopedSearch() {
  const { sessionId, branchId } = useScope();
  return (extra: Record<string, string> = {}) => {
    const p = new URLSearchParams();
    if (sessionId) p.set('session', sessionId);
    if (branchId) p.set('branch', branchId);
    for (const [k, v] of Object.entries(extra)) p.set(k, v);
    return `?${p.toString()}`;
  };
}

function MergePanel() {
  const { branches, branch, sessionId } = useScope();
  const qc = useQueryClient();
  const toast = useToast();
  const sourceId = useId();
  const targetId = useId();
  const list = branches.data ?? [];
  const [source, setSource] = useState('');
  const [target, setTarget] = useState('');
  const [open, setOpen] = useState(false);

  // Defaults: merge another branch INTO the branch you are viewing.
  const src = source || list.find((b) => b.id !== branch?.id)?.name || '';
  const tgt = target || branch?.name || '';
  const same = !!src && src === tgt;

  if (branches.isPending) {
    return (
      <LoadingRegion label="Loading branches">
        <Skeleton className="h-24 w-full" />
      </LoadingRegion>
    );
  }
  if (list.length < 2) {
    return <EmptyState icon="history" title="Nothing to merge" description="A merge needs at least two branches." />;
  }

  const select = 'h-9 rounded-md border px-3 text-sm';
  return (
    <>
      <p className="mb-3 max-w-2xl text-sm text-muted">
        Pick two branches. Conflicting facts are shown side by side and nothing is overwritten until you choose what to
        keep for each one.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor={sourceId} className="mb-1 block text-xs font-medium text-muted">
            Merge from
          </label>
          <select id={sourceId} className={select} value={src} onChange={(e) => setSource(e.target.value)}>
            {list.map((b) => (
              <option key={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={targetId} className="mb-1 block text-xs font-medium text-muted">
            Into
          </label>
          <select id={targetId} className={select} value={tgt} onChange={(e) => setTarget(e.target.value)}>
            {list.map((b) => (
              <option key={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
        <Button variant="primary" disabled={!src || !tgt || same} onClick={() => setOpen(true)}>
          Merge into {tgt ? `“${tgt}”` : 'current'}
        </Button>
      </div>
      {same && <p className="mt-2 text-sm text-muted">Choose two different branches.</p>}

      {open && (
        <MergeFlow
          source={src}
          target={tgt}
          onClose={() => setOpen(false)}
          onDone={(c) => {
            if (sessionId) {
              void qc.invalidateQueries({ queryKey: keys.commits(sessionId) });
              void qc.invalidateQueries({ queryKey: keys.branches(sessionId) });
            }
            toast.push({ tone: 'success', title: 'Merge completed', description: `Recorded as commit ${c.id}.` });
          }}
        />
      )}
    </>
  );
}

function AnswersPanel() {
  const navigate = useNavigate();
  const scoped = useScopedSearch();
  const [traced, setTraced] = useState<string | null>(null);

  return (
    <>
      {traced && (
        <p role="status" className="mb-3 rounded-md border border-info bg-info-soft p-3 text-sm text-info">
          Traced to commit <b>{traced}</b>.{' '}
          <Link
            to={{ pathname: '/history', search: scoped({ commit: traced }) }}
            className="font-medium underline underline-offset-2"
          >
            Open it in History
          </Link>
        </p>
      )}
      <ReplyAttribution
        onOpenMemory={(id) => navigate({ pathname: '/memory', search: scoped({ item: id }) })}
        onHighlightCommit={setTraced}
      />
    </>
  );
}

function BudgetPanel() {
  return (
    <>
      <p className="mb-3 max-w-2xl text-sm text-muted">
        Drag the slider to see which memories the backend would keep in full, compress to a summary, or drop for the
        question below, and the reason for each.
      </p>
      <LiveTokenBudget />
    </>
  );
}

export function GovernancePage() {
  const [tab, setTab] = useState('review');

  return (
    <>
      <PageHeader
        title="Governance"
        description="Review changes held by the contradiction check, merge branches, trace answers back to the memory behind them, and see what fits a token budget."
      />
      <Tabs tabs={TABS} value={tab} onChange={setTab} label="Governance sections" idPrefix="gov">
        {tab === 'review' && <PendingReview />}
        {tab === 'merge' && <MergePanel />}
        {tab === 'answers' && <AnswersPanel />}
        {tab === 'budget' && <BudgetPanel />}
      </Tabs>
    </>
  );
}
