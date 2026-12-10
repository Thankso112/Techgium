// NOTE: Not included in the Part C zip. Vitest setup: jsdom + MSW (node) against the Part B and C mock handlers only
// (Part A's handlers add artificial latency, which would make the tests slow).
import '@testing-library/jest-dom/vitest';
import { afterAll, afterEach, beforeAll } from 'vitest';
import { cleanup } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { handlers as governanceHandlers } from '../features/governance/mocks';
import { insightsHandlers } from '../features/insights/mocks';
import { setScope } from '../api/scope';

// Node's fetch needs absolute URLs; the app uses relative ones ("/api/...").
const nativeFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) =>
  typeof input === 'string' && input.startsWith('/')
    ? nativeFetch(`${window.location.origin}${input}`, init)
    : nativeFetch(input, init)) as typeof fetch;

const server = setupServer(...governanceHandlers, ...insightsHandlers);

beforeAll(() => { setScope('s1', 'main'); server.listen({ onUnhandledRequest: 'error' }); });
afterEach(() => {
  cleanup();
  server.resetHandlers();
});
afterAll(() => server.close());
