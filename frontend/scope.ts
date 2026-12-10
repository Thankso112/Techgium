/**
 * The active session + branch, shared with every API module.
 *
 * Why this exists: the session used to be read from `?session=` in the URL only.
 * Pages opened without that query string (e.g. clicking "Evaluation" in the sidebar)
 * built URLs like `/sessions//health`, which the server read as a session called
 * "health" and answered with 404. `useScope()` now publishes the resolved session here,
 * and API calls wait for it instead of firing with an empty id.
 */
let current = { sessionId: '', branch: '' };
let waiters: Array<(id: string) => void> = [];

const fromUrl = (key: string) =>
  typeof window === 'undefined' ? '' : new URLSearchParams(window.location.search).get(key) || '';

export function setScope(sessionId: string | undefined, branch: string | undefined): void {
  current = { sessionId: sessionId ?? '', branch: branch ?? '' };
  if (current.sessionId && waiters.length) {
    const ready = waiters;
    waiters = [];
    ready.forEach((resolve) => resolve(current.sessionId));
  }
}

export function peekSessionId(): string {
  return current.sessionId || fromUrl('session');
}

export function currentBranchName(): string {
  return current.branch || fromUrl('branch') || 'main';
}

/** Resolves with the active session id, waiting (up to `timeoutMs`) for the session list to load. */
export function requireSessionId(timeoutMs = 20_000): Promise<string> {
  const now = peekSessionId();
  if (now) return Promise.resolve(now);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      waiters = waiters.filter((w) => w !== done);
      reject(new Error('No session is selected. Create or choose a session first.'));
    }, timeoutMs);
    const done = (id: string) => { clearTimeout(timer); resolve(id); };
    waiters.push(done);
  });
}
