import { delay, http, HttpResponse } from 'msw';
import { API_BASE } from '../api/client';
import type { EditMemoryBody, Retention } from '../api/types';
import { bus } from './bus';
import { db } from './db';
import { handlers as governanceHandlers } from '../features/governance/mocks';
import { insightsHandlers } from '../features/insights/mocks';

/**
 * Demo switches (query string):
 *   ?mockError=commits,memory,sessions,branches,commit,retention,edit,trim,expand,rollback
 *   ?mockEmpty=1   → commits and memory come back empty
 *   ?mockSlow=1    → 4× latency, to look at skeletons
 * Editing any memory item with "[fail]" in the text also forces a 500,
 * which exercises optimistic rollback.
 */
const params = new URLSearchParams(typeof location !== 'undefined' ? location.search : '');
const failing = new Set((params.get('mockError') ?? '').split(',').filter(Boolean));
const forceEmpty = params.has('mockEmpty');
const slow = params.has('mockSlow');

const wait = (ms: number) => delay(slow ? ms * 4 : ms);
const serverError = (message = 'The server hit an unexpected error.') =>
  HttpResponse.json({ message }, { status: 500 });
const notFound = (what: string) => HttpResponse.json({ message: `${what} not found.` }, { status: 404 });

const url = (path: string) => `${API_BASE}${path}`;

const coreHandlers = [
  http.get(url('/sessions'), async () => {
    await wait(300);
    if (failing.has('sessions')) return serverError();
    return HttpResponse.json(db.listSessions());
  }),

  http.get(url('/sessions/:sessionId/branches'), async ({ params }) => {
    await wait(250);
    if (failing.has('branches')) return serverError();
    return HttpResponse.json(db.listBranches(String(params.sessionId)));
  }),

  http.get(url('/sessions/:sessionId/commits'), async ({ params }) => {
    await wait(600);
    if (failing.has('commits')) return serverError('Could not load the commit graph.');
    return HttpResponse.json(forceEmpty ? [] : db.listCommits(String(params.sessionId)));
  }),

  http.get(url('/commits/:commitId'), async ({ params }) => {
    await wait(450);
    if (failing.has('commit')) return serverError('Could not load commit details.');
    const commit = db.getCommit(String(params.commitId));
    return commit ? HttpResponse.json(commit) : notFound('Commit');
  }),

  http.get(url('/sessions/:sessionId/branches/:branchId/memory'), async ({ params }) => {
    await wait(550);
    if (failing.has('memory')) return serverError('Could not load memory items.');
    if (forceEmpty) return HttpResponse.json([]);
    return HttpResponse.json(db.listMemory(String(params.sessionId), String(params.branchId)));
  }),

  http.get(url('/sessions/:sessionId/conflicts'), async ({ params }) => {
    await wait(200);
    return HttpResponse.json(db.listConflicts(String(params.sessionId)));
  }),

  http.patch(url('/memory/:itemId/retention'), async ({ params, request }) => {
    await wait(500);
    if (failing.has('retention')) return serverError('Could not update the retention policy.');
    const retention = (await request.json()) as Retention;
    if (retention.mode === 'decay' && !(Number(retention.decayAfterSessions) >= 1)) {
      return HttpResponse.json({ message: 'Decay needs a number of sessions of at least 1.' }, { status: 422 });
    }
    const item = db.setRetention(String(params.itemId), retention);
    return item ? HttpResponse.json(item) : notFound('Memory item');
  }),

  http.patch(url('/memory/:itemId'), async ({ params, request }) => {
    await wait(700);
    const body = (await request.json()) as EditMemoryBody;
    if (failing.has('edit') || body.content.includes('[fail]')) {
      return serverError('The edit could not be saved. Your previous value was restored.');
    }
    if (!body.rationale || body.rationale.trim().length < 8) {
      return HttpResponse.json({ message: 'A rationale of at least 8 characters is required.' }, { status: 422 });
    }
    const result = db.editMemory(String(params.itemId), body);
    if (!result) return notFound('Memory item');
    // The backend would broadcast the new commit over the socket.
    setTimeout(() => bus.emit(result.commit.sessionId, { type: 'commit.created', commit: result.commit }), 350);
    return HttpResponse.json(result.item);
  }),

  http.post(url('/memory/:itemId/trim'), async ({ params }) => {
    await wait(600);
    if (failing.has('trim')) return serverError('Could not trim this item.');
    const item = db.trim(String(params.itemId));
    return item ? HttpResponse.json(item) : notFound('Memory item');
  }),

  http.post(url('/memory/:itemId/expand'), async ({ params }) => {
    await wait(900);
    if (failing.has('expand')) return serverError('Could not expand this item.');
    const item = db.expand(String(params.itemId));
    return item ? HttpResponse.json(item) : notFound('Memory item');
  }),

  // Real rollback: marks the commit abandoned and records a new commit, so the DAG updates.
  // Registered before Part B's static rollback handler (first match wins).
  http.post(url('/rollback/:id'), async ({ params }) => {
    await wait(500);
    if (failing.has('rollback')) return serverError('Could not roll back this commit.');
    const commit = db.rollbackCommit(String(params.id));
    if (!commit) return notFound('Commit');
    setTimeout(() => bus.emit(commit.sessionId, { type: 'commit.created', commit }), 300);
    return HttpResponse.json({ id: commit.id, label: commit.message, branch: commit.branchId });
  }),
];

/** Order matters: Part A's handlers come first, so they win any overlap with Part B/C's static mocks. */
export const handlers = [...coreHandlers, ...governanceHandlers, ...insightsHandlers];
