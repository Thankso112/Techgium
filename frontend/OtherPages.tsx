import { useNavigate } from 'react-router-dom';
import { useCommits } from '../../api/hooks';
import { useScope } from '../../hooks/useScope';
import { PageHeader } from '../../components/shell/PageHeader';
import { EmptyState, ErrorBanner, LoadingRegion, Skeleton } from '../../components/ui/States';
import { PrivacyCentre } from '../governance';
import { AuditView, CounterfactualReplay, EvaluationView, HealthPanel, PillarMap } from '../insights';

export function PrivacyPage() {
  return (
    <>
      <PageHeader
        title="Privacy"
        description="Find personal data in memory and destroy its content on request, while keeping the history that shows something was removed."
      />
      <PrivacyCentre />
    </>
  );
}

export function AuditPage() {
  return (
    <>
      <PageHeader
        title="Audit"
        description="Every merge, rollback, edit, purge and review decision, with who made it and why. Filter, then export what you see."
      />
      <AuditView />
    </>
  );
}

function Replay() {
  const { sessionId } = useScope();
  const commits = useCommits(sessionId);

  if (commits.isPending) {
    return (
      <LoadingRegion label="Loading commits">
        <Skeleton className="h-20 w-full" />
      </LoadingRegion>
    );
  }
  if (commits.isError) {
    return (
      <ErrorBanner
        title="Couldn’t load commits"
        message={commits.error.message}
        onRetry={() => void commits.refetch()}
        retrying={commits.isFetching}
      />
    );
  }
  if (commits.data.length < 2) {
    return <EmptyState icon="history" title="Not enough history" description="Counterfactual replay compares two commits, so it needs at least two." />;
  }
  return <CounterfactualReplay commits={commits.data.map((c) => c.id)} />;
}

export function EvaluationPage() {
  const navigate = useNavigate();
  const { sessionId } = useScope();

  return (
    <>
      <PageHeader
        title="Evaluation"
        description="Measured and modelled results, branch health, and a what-if replay across two points in history. Anything simulated is labelled “modelled”."
      />
      <div className="space-y-10">
        <EvaluationView />
        <HealthPanel
          onOpenConflicts={() => navigate({ pathname: '/governance', search: sessionId ? `?session=${sessionId}` : '' })}
        />
        <Replay />
        <PillarMap />
      </div>
    </>
  );
}
