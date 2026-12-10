import { useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useBranches, useSessions } from '../api/hooks';
import { setScope } from '../api/scope';

/**
 * The active session + branch, kept in the URL (?session=&branch=) so views are
 * linkable and survive reloads. Falls back to the first session / default branch.
 */
export function useScope() {
  const sessions = useSessions();
  const [params, setParams] = useSearchParams();

  const requestedSession = params.get('session');
  const session =
    sessions.data?.find((s) => s.id === requestedSession) ?? sessions.data?.[0];
  const sessionId = session?.id;

  const branches = useBranches(sessionId);
  const requestedBranch = params.get('branch');
  const branch =
    branches.data?.find((b) => b.id === requestedBranch) ??
    branches.data?.find((b) => b.id === session?.defaultBranchId) ??
    branches.data?.find((b) => b.isDefault) ??
    branches.data?.[0];

  // Publish synchronously so child effects that fetch on mount already see the session.
  setScope(sessionId, branch?.name);

  const setSession = useCallback(
    (id: string) => {
      setParams((prev) => {
        const next = new URLSearchParams(prev);
        next.set('session', id);
        next.delete('branch');
        next.delete('commit');
        next.delete('item');
        return next;
      });
    },
    [setParams],
  );

  const setBranch = useCallback(
    (id: string) => {
      setParams((prev) => {
        const next = new URLSearchParams(prev);
        if (sessionId) next.set('session', sessionId);
        next.set('branch', id);
        next.delete('commit');
        next.delete('item');
        return next;
      });
    },
    [setParams, sessionId],
  );

  return {
    sessions,
    session,
    sessionId,
    branches,
    branch,
    branchId: branch?.id,
    setSession,
    setBranch,
  };
}

export type Scope = ReturnType<typeof useScope>;
