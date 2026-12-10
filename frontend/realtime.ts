import type { RealtimeEvent } from './types';

export type ConnectionState = 'connecting' | 'live' | 'reconnecting' | 'closed';

/** The subset of WebSocket this app uses, so tests and the mock can stand in for it. */
export interface SocketLike {
  onopen: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: string }) => void) | null;
  onclose: ((ev: unknown) => void) | null;
  onerror: ((ev: unknown) => void) | null;
  close(): void;
}

type ServerEventListener = (event: string, payload: Record<string, any>) => void;
const serverListeners = new Set<ServerEventListener>();
/** Subscribe to raw backend events (e.g. to refetch a list). Returns an unsubscribe function. */
export function onServerEvent(fn: ServerEventListener): () => void {
  serverListeners.add(fn);
  return () => { serverListeners.delete(fn); };
}

export type SocketFactory = (url: string) => SocketLike;

let factoryOverride: SocketFactory | undefined;

/** Called once at startup when the mock backend is enabled. */
export function setSocketFactory(factory: SocketFactory | undefined) {
  factoryOverride = factory;
}

function defaultFactory(url: string): SocketLike {
  return new WebSocket(url) as unknown as SocketLike;
}

/** WebSocket base: VITE_WS_BASE, else derived from an absolute VITE_API_BASE, else same-origin '/ws'. */
export function resolveWsBase(): string {
  const explicit = ((import.meta.env.VITE_WS_BASE as string | undefined) ?? '').trim().replace(/\/+$/, '');
  if (explicit) return explicit;
  const api = ((import.meta.env.VITE_API_BASE as string | undefined) ?? '').trim();
  if (/^https?:\/\//i.test(api)) {
    const u = new URL(api);
    return `${u.protocol === 'https:' ? 'wss' : 'ws'}://${u.host}/ws`;
  }
  return `${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}/ws`;
}

export function realtimeUrl(sessionId: string): string {
  const base = resolveWsBase();
  const token = encodeURIComponent(import.meta.env.VITE_API_KEY ?? 'dev-local-change-me');
  return `${base}/sessions/${sessionId}?token=${token}`;
}

export interface RealtimeOptions {
  url: string;
  onEvent: (event: RealtimeEvent) => void;
  onState: (state: ConnectionState) => void;
  /** Fired after a *re*connect so callers can refetch anything missed while offline. */
  onReconnect?: () => void;
}

/** Connects with exponential backoff + jitter. Returns a disposer. */
export function connectRealtime(opts: RealtimeOptions): () => void {
  let socket: SocketLike | null = null;
  let attempt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  let hasConnected = false;

  const open = () => {
    opts.onState(hasConnected ? 'reconnecting' : 'connecting');
    const s = (factoryOverride ?? defaultFactory)(opts.url);
    socket = s;

    s.onopen = () => {
      attempt = 0;
      opts.onState('live');
      if (hasConnected) opts.onReconnect?.();
      hasConnected = true;
    };
    s.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(msg.data) as any;
        if (parsed && typeof parsed.type === 'string') {
          opts.onEvent(parsed as RealtimeEvent);
        } else if (parsed && typeof parsed.event === 'string' && parsed.event !== 'ws.connected') {
          // The real backend sends {event, session_id, payload}.
          const payload = (parsed.payload ?? {}) as Record<string, any>;
          serverListeners.forEach((fn) => fn(parsed.event, payload));
          opts.onEvent({ type: 'server', event: parsed.event, sessionId: parsed.session_id ?? '', payload });
        }
      } catch {
        /* ignore malformed frames */
      }
    };
    s.onclose = () => {
      if (stopped) return;
      opts.onState('reconnecting');
      const delay = Math.min(15_000, 1000 * 2 ** attempt) + Math.random() * 300;
      attempt += 1;
      timer = setTimeout(open, delay);
    };
    s.onerror = () => {
      /* a close event always follows; reconnect logic lives there */
    };
  };

  open();

  return () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    if (socket) {
      socket.onclose = null;
      socket.onmessage = null;
      socket.close();
    }
    opts.onState('closed');
  };
}
