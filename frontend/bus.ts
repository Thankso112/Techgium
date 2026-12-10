import type { RealtimeEvent } from '../api/types';

type Listener = (event: RealtimeEvent) => void;

const listeners = new Map<string, Set<Listener>>();

/** In-memory pub/sub standing in for the server's WebSocket fan-out. */
export const bus = {
  subscribe(sessionId: string, fn: Listener): () => void {
    let set = listeners.get(sessionId);
    if (!set) {
      set = new Set();
      listeners.set(sessionId, set);
    }
    set.add(fn);
    return () => {
      set?.delete(fn);
    };
  },
  emit(sessionId: string, event: RealtimeEvent) {
    listeners.get(sessionId)?.forEach((fn) => fn(event));
  },
};
