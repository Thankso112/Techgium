// Regression tests for the frontend <-> backend connection problems.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { resolveApiBase } from '../api/client';
import { connectRealtime, onServerEvent, setSocketFactory, type SocketLike } from '../api/realtime';
import { peekSessionId, requireSessionId, setScope } from '../api/scope';
import { api } from '../features/governance/api';

describe('API base URL (separately hosted backend)', () => {
  it('defaults to the same-origin /api proxy', () => {
    expect(resolveApiBase(undefined)).toBe('/api');
    expect(resolveApiBase('')).toBe('/api');
  });
  it('appends /api to a bare backend origin and tolerates trailing slashes', () => {
    expect(resolveApiBase('https://backend.example.com')).toBe('https://backend.example.com/api');
    expect(resolveApiBase('https://backend.example.com/')).toBe('https://backend.example.com/api');
  });
  it('keeps an explicit /api or /v1 base as given', () => {
    expect(resolveApiBase('https://b.example.com/api')).toBe('https://b.example.com/api');
    expect(resolveApiBase('http://localhost:8000/v1')).toBe('http://localhost:8000/v1');
  });
});

describe('session scope (fixes "Session \'health\' not found")', () => {
  afterEach(() => setScope('s1', 'main'));
  it('makes API calls wait for the session instead of using an empty id', async () => {
    setScope('', '');
    expect(peekSessionId()).toBe('');
    const pending = requireSessionId(2000);
    setScope('late-session', 'dev');
    await expect(pending).resolves.toBe('late-session');
  });
  it('fails clearly when no session ever appears', async () => {
    setScope('', '');
    await expect(requireSessionId(20)).rejects.toThrow(/No session is selected/);
  });
});

describe('real-time events from the backend', () => {
  afterEach(() => setSocketFactory(undefined));
  it('accepts the backend frame shape {event, session_id, payload} and ignores the hello frame', () => {
    let sock!: SocketLike;
    setSocketFactory(() => (sock = { onopen: null, onmessage: null, onclose: null, onerror: null, close: vi.fn() }));
    const events: unknown[] = []; const raw: string[] = [];
    const off = onServerEvent((name) => raw.push(name));
    const stop = connectRealtime({ url: 'ws://x/ws/sessions/s1', onEvent: (e: unknown) => events.push(e), onState: () => {} } as never);
    sock.onopen?.({});
    sock.onmessage?.({ data: JSON.stringify({ event: 'ws.connected', session_id: 's1' }) });
    sock.onmessage?.({ data: JSON.stringify({ event: 'commit.created', session_id: 's1', payload: { commit_id: 'c1', branch: 'main', deltas: 2 } }) });
    expect(raw).toEqual(['commit.created']);
    expect(events).toEqual([{ type: 'server', event: 'commit.created', sessionId: 's1', payload: { commit_id: 'c1', branch: 'main', deltas: 2 } }]);
    off(); stop();
  });
});

describe('token budget uses the backend’s real decisions', () => {
  it('maps content / summary views / dropped items to kept, summarized, dropped with reasons', async () => {
    const r = await api.budget('anything', 600);
    expect(r.rows.map((x) => [x.id, x.fate])).toEqual([['m-budget', 'kept'], ['m-trip', 'summarized'], ['m-old', 'dropped']]);
    expect(r.rows.every((x) => x.why)).toBe(true);
    expect(r.used).toBe(80);
  });
  it('drops everything when the budget is too small', async () => {
    const r = await api.budget('anything', 50);
    expect(r.rows.map((x) => x.fate)).toEqual(['dropped']);
  });
});

describe('answers: ask → memories used → trace back', () => {
  it('records which memories answered and traces them to the commit that introduced them', async () => {
    const reply = await api.ask('What is the budget?');
    expect(reply.memoryIds).toEqual(['m-budget', 'm-trip']);
    expect((await api.replies()).map((r) => r.id)).toContain(reply.id);
    const t = await api.trace(reply.id);
    expect(t.commitId).toBe('v9');
    const replay = await api.replay('m-budget', 'Budget is $3,000');
    expect(replay[0].text).toContain('$3,000');
  });
});
