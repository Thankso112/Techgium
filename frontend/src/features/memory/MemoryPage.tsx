import { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useMemory } from '../../api/hooks';
import { TIERS, type Tier } from '../../api/types';
import { useScope } from '../../hooks/useScope';
import { PageHeader } from '../../components/shell/PageHeader';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Icon } from '../../components/ui/Icon';
import { EmptyState, ErrorBanner, LoadingRegion, Skeleton } from '../../components/ui/States';
import { Tabs, type TabItem } from '../../components/ui/Tabs';
import { MemoryItemCard } from './MemoryItemCard';

const TIER_META: Record<Tier, { label: string; description: string; empty: string }> = {
  keep: {
    label: 'Keep',
    description: 'Active memory the agent recalls as written.',
    empty: 'Nothing is in Keep on this branch yet. Items the agent decides to retain will appear here.',
  },
  summaries: {
    label: 'Summaries',
    description: 'Condensed from many items to save context. Expand one to restore detail from its sources.',
    empty: 'No summaries yet. They are created when older items are condensed.',
  },
  archived: {
    label: 'Archived',
    description: 'Superseded or aged-out items, kept for audit and not recalled by default.',
    empty: 'Nothing has been archived on this branch.',
  },
};

function ListSkeleton() {
  return (
    <LoadingRegion label="Loading memory items" className="space-y-3">
      {[0, 1, 2].map((i) => (
        <div key={i} className="space-y-3 rounded-lg border border-line bg-surface p-4">
          <Skeleton className="h-4 w-1/3" />
          <div className="flex gap-2">
            <Skeleton className="h-5 w-24" />
            <Skeleton className="h-5 w-20" />
          </div>
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-8 w-2/3" />
        </div>
      ))}
    </LoadingRegion>
  );
}

export function MemoryPage() {
  const { sessionId, branchId, branch } = useScope();
  const memory = useMemory(sessionId, branchId);
  const [tier, setTier] = useState<Tier>('keep');

  // Deep link from Governance > Answers ("Memories used" chips): /memory?item=<id>
  const [params] = useSearchParams();
  const focusItem = params.get('item') ?? undefined;
  const handled = useRef<string | undefined>();
  useEffect(() => {
    if (!focusItem || handled.current === focusItem || !memory.data) return;
    const target = memory.data.find((i) => i.id === focusItem);
    if (!target) return;
    handled.current = focusItem;
    setTier(target.tier);
    const timer = setTimeout(() => {
      const el = document.getElementById(`memory-item-${focusItem}`);
      el?.scrollIntoView({ block: 'center' });
      el?.focus();
    }, 60);
    return () => clearTimeout(timer);
  }, [focusItem, memory.data]);

  const byTier = useMemo(() => {
    const groups: Record<Tier, NonNullable<typeof memory.data>> = { keep: [], summaries: [], archived: [] };
    for (const item of memory.data ?? []) groups[item.tier].push(item);
    return groups;
  }, [memory.data]);

  const tabs: TabItem[] = TIERS.map((t) => ({
    id: t,
    label: TIER_META[t].label,
    count: memory.data ? byTier[t].length : undefined,
  }));

  const meta = TIER_META[tier];
  const items = byTier[tier];
  const nothingAtAll = !!memory.data && memory.data.length === 0;

  return (
    <>
      <PageHeader
        title="Memory"
        description={
          <>
            Inspect what the agent remembers on{' '}
            {branch ? <Badge icon={<Icon name="history" size={12} />}>{branch.name}</Badge> : 'this branch'}. Edits need a
            rationale and are recorded as commits.
          </>
        }
      />

      {memory.isError ? (
        <ErrorBanner
          title="Couldn’t load memory"
          message={memory.error.message}
          retrying={memory.isFetching}
          onRetry={() => void memory.refetch()}
        />
      ) : nothingAtAll ? (
        <EmptyState
          icon="memory"
          title="No memory on this branch"
          description="The agent hasn’t stored anything here yet. Items show up as soon as a commit writes to memory."
          action={
            <Button onClick={() => void memory.refetch()}>
              <Icon name="refresh" /> Check again
            </Button>
          }
        />
      ) : (
        <Tabs tabs={tabs} value={tier} onChange={(id) => setTier(id as Tier)} label="Memory tiers" idPrefix="memory-tier">
          <p className="mb-4 text-sm text-muted">{meta.description}</p>
          {memory.isPending ? (
            <ListSkeleton />
          ) : items.length === 0 ? (
            <EmptyState icon="inbox" title={`No ${meta.label.toLowerCase()} items`} description={meta.empty} />
          ) : (
            <ul className="grid gap-3 xl:grid-cols-2">
              {items.map((item) => (
                <li key={item.id}>
                  <MemoryItemCard item={item} sessionId={item.sessionId} branchId={item.branchId} />
                </li>
              ))}
            </ul>
          )}
        </Tabs>
      )}
    </>
  );
}
