import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { keys } from '../api/hooks';
import { connectRealtime, realtimeUrl, type ConnectionState } from '../api/realtime';
import { topicLabel, type CommitSummary, type Conflict, type RealtimeEvent } from '../api/types';
import { useToast } from '../components/ui/Toast';

const RealtimeContext = createContext<ConnectionState>('closed');

export function useConnectionState(): ConnectionState {
  return useContext(RealtimeContext);
}

/**
 * Owns the WebSocket for the active session and folds server pushes into the
 * query cache, so every view updates without refetching. New commits and pending
 * conflicts also raise a non-modal toast.
 */
export function RealtimeProvider({ sessionId, children }: { sessionId: string | undefined; children: ReactNode }) {
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const [state, setState] = useState<ConnectionState>('closed');

  // Latest values without re-opening the socket when they change identity.
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  useEffect(() => {
    if (!sessionId) return;

    const handle = (event: RealtimeEvent) => {
      switch (event.type) {
        case 'commit.created': {
          const commit: CommitSummary = event.commit;
          qc.setQueryData<CommitSummary[]>(keys.commits(commit.sessionId), (old) => {
            if (!old || old.some((c) => c.id === commit.id)) return old;
            const next = commit.rolledBackFrom
              ? old.map((c) => (c.id === commit.rolledBackFrom ? { ...c, status: 'abandoned' as const } : c))
              : old;
            return [...next, commit];
          });
          void qc.invalidateQueries({ queryKey: keys.branches(commit.sessionId) });
          const own = commit.author === 'You';
          toast.push({
            id: `commit-${commit.id}`,
            tone: own ? 'success' : 'info',
            title: own
              ? commit.rolledBackFrom
                ? `Rolled back ${commit.rolledBackFrom} as ${commit.id}`
                : `Your edit was recorded as ${commit.id}`
              : `New commit ${commit.id} from ${commit.author}`,
            description: topicLabel(commit),
            action: {
              label: 'View commit',
              onClick: () => {
                const p = new URLSearchParams({ session: commit.sessionId, branch: commit.branchId, commit: commit.id });
                navigateRef.current({ pathname: '/history', search: `?${p.toString()}` });
              },
            },
          });
          break;
        }
        case 'conflict.pending': {
          const conflict: Conflict = event.conflict;
          qc.setQueryData<Conflict[]>(keys.conflicts(conflict.sessionId), (old) =>
            old ? (old.some((c) => c.id === conflict.id) ? old : [...old, conflict]) : [conflict],
          );
          toast.push({
            id: `conflict-${conflict.id}`,
            tone: 'warning',
            title: 'A conflict needs review',
            description: `${conflict.itemTitle}: ${conflict.summary}`,
            duration: 10_000,
            action: {
              label: 'Review',
              onClick: () =>
                navigateRef.current({ pathname: '/governance', search: `?session=${conflict.sessionId}` }),
            },
          });
          break;
        }
        case 'server': {
          const { event: name, payload } = event;
          // Any change can affect these views; refetching is cheap and always correct.
          void qc.invalidateQueries({ queryKey: keys.commits(sessionId) });
          void qc.invalidateQueries({ queryKey: keys.branches(sessionId) });
          void qc.invalidateQueries({ queryKey: keys.conflicts(sessionId) });
          void qc.invalidateQueries({ queryKey: ['memory', sessionId] });
          const view = (search: Record<string, string>, pathname = '/history') => () =>
            navigateRef.current({ pathname, search: `?${new URLSearchParams({ session: sessionId, ...search }).toString()}` });
          const note = (id: string, title: string, description: string, tone: 'info' | 'success' | 'warning', action?: { label: string; onClick: () => void }) =>
            toast.push({ id, tone, title, description, action, ...(tone === 'warning' ? { duration: 10_000 } : {}) });
          if (name === 'commit.created') {
            note(`commit-${payload.commit_id}`, `New commit ${payload.commit_id}`, `${payload.deltas ?? 0} change(s) on ${payload.branch}`, 'info',
              { label: 'View commit', onClick: view({ branch: String(payload.branch), commit: String(payload.commit_id) }) });
          } else if (name === 'turn.held_contradiction') {
            note(`held-${payload.pending_id}`, 'A conflict needs review', 'A new fact contradicts existing memory and was held.', 'warning',
              { label: 'Review', onClick: view({}, '/governance') });
          } else if (name === 'merge.resolved') {
            note(`merge-${payload.commit_id}`, 'Branches merged', `Recorded as commit ${payload.commit_id}.`, 'success');
          } else if (name === 'merge.conflict') {
            note(`mc-${Date.now()}`, 'Merge held', `${payload.conflicts} conflict(s) need a decision.`, 'warning');
          } else if (name === 'rollback.executed') {
            note(`rb-${payload.commit_id}`, 'Rolled back', `Recorded as commit ${payload.commit_id}.`, 'success');
          } else if (name === 'node.purged') {
            note(`purge-${payload.node_id}`, 'Content destroyed', 'The history that shows it was removed is kept.', 'info');
          }
          break;
        }
        case 'memory.updated': {
          void qc.invalidateQueries({ queryKey: keys.memory(sessionId, event.branchId) });
          break;
        }
      }
    };

    return connectRealtime({
      url: realtimeUrl(sessionId),
      onState: setState,
      onEvent: handle,
      // Catch up on anything missed while the socket was down.
      onReconnect: () => {
        void qc.invalidateQueries({ queryKey: keys.commits(sessionId) });
        void qc.invalidateQueries({ queryKey: keys.branches(sessionId) });
        void qc.invalidateQueries({ queryKey: keys.conflicts(sessionId) });
        void qc.invalidateQueries({ queryKey: ['memory', sessionId] });
      },
    });
  }, [sessionId, qc, toast]);

  return <RealtimeContext.Provider value={state}>{children}</RealtimeContext.Provider>;
}
