import { QueryClient, useQuery } from '@tanstack/react-query';
import { api, ApiError } from './client';

export const keys = {
  sessions: ['sessions'] as const,
  branches: (sessionId: string) => ['branches', sessionId] as const,
  commits: (sessionId: string) => ['commits', sessionId] as const,
  commit: (commitId: string) => ['commit', commitId] as const,
  memory: (sessionId: string, branchId: string) => ['memory', sessionId, branchId] as const,
  conflicts: (sessionId: string) => ['conflicts', sessionId] as const,
};

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        // Retry network blips and 5xx, never 4xx.
        retry: (count, err) =>
          count < 2 && (!(err instanceof ApiError) || err.status === 0 || err.status >= 500),
        retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 4000),
        refetchOnWindowFocus: false,
      },
    },
  });
}

export function useSessions() {
  return useQuery({ queryKey: keys.sessions, queryFn: api.sessions });
}

export function useBranches(sessionId: string | undefined) {
  return useQuery({
    queryKey: keys.branches(sessionId ?? ''),
    queryFn: () => api.branches(sessionId as string),
    enabled: !!sessionId,
  });
}

export function useCommits(sessionId: string | undefined) {
  return useQuery({
    queryKey: keys.commits(sessionId ?? ''),
    queryFn: () => api.commits(sessionId as string),
    enabled: !!sessionId,
  });
}

export function useCommit(commitId: string | undefined) {
  return useQuery({
    queryKey: keys.commit(commitId ?? ''),
    queryFn: () => api.commit(commitId as string),
    enabled: !!commitId,
  });
}

export function useMemory(sessionId: string | undefined, branchId: string | undefined) {
  return useQuery({
    queryKey: keys.memory(sessionId ?? '', branchId ?? ''),
    queryFn: () => api.memory(sessionId as string, branchId as string),
    enabled: !!sessionId && !!branchId,
  });
}

export function useConflicts(sessionId: string | undefined) {
  return useQuery({
    queryKey: keys.conflicts(sessionId ?? ''),
    queryFn: () => api.conflicts(sessionId as string),
    enabled: !!sessionId,
  });
}
