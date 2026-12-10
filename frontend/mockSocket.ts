import type { SocketLike } from '../api/realtime';
import type { RealtimeEvent } from '../api/types';
import { bus } from './bus';
import { db } from './db';

/** Demo events fire once per page load so reloading replays them. */
let scriptedConflictFired = false;
let scriptedCommitFired = false;

/**
 * Stand-in for a WebSocket. Relays whatever the mock backend emits on the bus
 * and, for session s1, scripts a pending conflict and a teammate's commit so the
 * live-update toast can be seen without a real server.
 */
export class MockSocket implements SocketLike {
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: unknown) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;

  private timers: ReturnType<typeof setTimeout>[] = [];
  private unsubscribe: (() => void) | null = null;
  private closed = false;

  constructor(url: string) {
    const sessionId = url.split('/').pop() ?? '';

    this.timers.push(
      setTimeout(() => {
        if (this.closed) return;
        this.onopen?.({});
        this.unsubscribe = bus.subscribe(sessionId, (event) => this.send(event));
        if (sessionId === 's1') this.scheduleDemoEvents(sessionId);
      }, 350),
    );
  }

  private scheduleDemoEvents(sessionId: string) {
    if (!scriptedConflictFired) {
      this.timers.push(
        setTimeout(() => {
          scriptedConflictFired = true;
          const conflict = {
            id: 'c1',
            sessionId,
            branchId: 'b-main',
            itemTitle: 'Dietary restrictions',
            summary: 'main says "vegetarian" while experiment/luxury adds "pescatarian".',
            detectedAt: new Date().toISOString(),
            commitIds: ['v3', 'v8'] as [string, string],
          };
          db.addConflict(conflict);
          bus.emit(sessionId, { type: 'conflict.pending', conflict });
        }, 9_000),
      );
    }
    if (!scriptedCommitFired) {
      this.timers.push(
        setTimeout(() => {
          scriptedCommitFired = true;
          const commit = db.addCommit({
            sessionId,
            branchId: 'b-budget',
            sessionIndex: 5,
            trigger: 'Flight Window Widened',
            message: 'Allow flexible dates within school holidays',
            author: 'Maya Chen',
            rationale: 'Reviewer widened the acceptable flight window after the calendar merge.',
            changes: [],
          });
          bus.emit(sessionId, { type: 'commit.created', commit });
        }, 22_000),
      );
    }
  }

  private send(event: RealtimeEvent) {
    if (!this.closed) this.onmessage?.({ data: JSON.stringify(event) });
  }

  close() {
    this.closed = true;
    this.timers.forEach(clearTimeout);
    this.timers = [];
    this.unsubscribe?.();
    this.unsubscribe = null;
    this.onclose?.({});
  }
}
