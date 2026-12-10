# ContextForge governance dashboard (Parts A + B + C)

React 18 + TypeScript + Tailwind + React Query + React Router, with a mock backend (MSW) so everything runs without a server.

## Run it locally

You need **Node 18.18 or newer** (Node 20 or 22 is best) and npm. Internet access is needed once, for `npm install`.

```bash
unzip "ContextForge Frontend.zip"
cd contextforge-frontend
npm install          # also copies the MSW service worker into /public (postinstall)
npm run dev          # open http://localhost:5173
```

The mock backend is on by default; no server, database or `.env` file is needed.

Other commands:

| Command | What it does |
| --- | --- |
| `npm run build` | type-check (`tsc`) then production build into `dist/` |
| `npm run preview` | serve the production build (mocks stay on) |
| `npm test` | unit and integration tests (Vitest + Testing Library + axe) |
| `npx playwright install chromium` then `npm run test:e2e` | browser smoke test (starts the dev server itself) |

**Do this first:** run `npm install && npm run build && npm test`. The code was assembled and checked without being able to install packages, so the first real compile may show a few small type, Tailwind or test failures (see "Verification status").

### Using a real backend

Create `.env.local`:

```
VITE_USE_MOCKS=false
# optional: VITE_API_BASE=/api   VITE_WS_BASE=ws://localhost:8000/ws
```

In dev, `/api` and `/ws` are proxied to `http://localhost:8000` (edit `vite.config.ts` to change it). Every endpoint path in this project is an assumption, because no OpenAPI document was available. Reconcile `src/api/client.ts`, `src/features/governance/api.ts` and `src/features/insights/insightsApi.ts` with the real spec.

## A quick tour (mock mode)

| Screen | Try this |
| --- | --- |
| **History** | Click a commit to open the drawer (diff, rationale, sources). Use arrow keys on the graph. `v5` is abandoned and `v8` says "rolled back from v5". In the drawer, **Roll back...** opens the Part B flow; confirm and the new commit appears and the original is dimmed. |
| **Memory** | Switch tiers. Change a retention policy, edit an item (a rationale is required), try Trim and Expand. Put `[fail]` in an edit to see optimistic rollback. |
| **Governance** | *Held for review*: confirm or reject. *Merge branches*: pick two branches and resolve a conflict. *Answers & trace back*: click a "Memories used" chip (opens that item in Memory), then **Trace back**, preview replay, apply with a rationale. *Token budget*: drag the slider. |
| **Privacy** | Tick the personal-data item, purge it, then open the verification report. |
| **Evaluation** | Charts with 95% intervals (everything is labelled "modelled"), branch health, counterfactual replay, pillar map. |
| **Audit** | Search, filter, and export CSV or JSON. |

Demo switches for the mock backend (add to the URL): `?mockSlow=1` (slow responses, to see skeletons), `?mockEmpty=1` (empty data), `?mockError=commits,memory,edit,rollback,...` (force 500s). After about 9 seconds a pending-conflict toast appears, and after about 22 seconds a teammate's commit toast appears.

## Project layout

```
src/
  api/                 typed REST client, React Query hooks, WebSocket with backoff
  mocks/               Part A handlers + seeded DB; also registers Part B and C handlers
  lib/                 pure logic: DAG layout + keyboard nav, word diff, formatting
  components/ui|shell  design system and app shell (Part A)
  features/
    dag/               History: commit graph, drawer, diff (Part A)
    memory/            Memory inspector (Part A)
    governance/        Part B: merge, pending review, rollback, reply attribution, privacy, token budget
    insights/          Part C: audit, evaluation, health, counterfactual, pillar map
    pages/             route pages that compose the features above
  providers/           realtime (socket -> query cache -> toasts)
  test/                Vitest setup + Part C's integration tests
e2e/                   Playwright smoke test
```

## What was done to combine the three parts

Part B and Part C were delivered as loose files, so they were placed and wired in as follows. Please read this list; some of it is new code, not something you wrote.

**Files that were missing from the Part C zip, and recreated here from how Part C's components use them** (all marked `NOTE` at the top of each file):
`insights/types.ts`, `insights/insightsApi.ts`, `insights/audit.ts` (filter, CSV/JSON export, health score), `insights/i18n.ts`, `insights/index.ts`, `insights/mocks.ts` (sample data), `test/setup.ts`, `vite.config.ts` test block, `playwright.config.ts`. The audit, CSV and health logic follows the Part C README (40/30/30 health formula, escaped CSV). I added one thing it did not ask for: CSV cells that start with `=`, `+`, `-` or `@` get a leading apostrophe so spreadsheets don't run them as formulas.

**Changes to Part B:**
- `api.ts` now uses the shared `API_BASE`, and `patchMemory` sends `{ content, rationale }` to match Part A's `PATCH /memory/:id`. (Part B sent `{ text, rationale }`.)
- `mocks.ts`: memory and commit ids now point at Part A's seeded data (`m-budget`, `m-hotel`, `v9`). The duplicate `PATCH /api/memory/:id` mock was removed.
- `RollbackFlow.tsx`: title changed from "Roll back to X" to "Roll back commit X", because in the History graph rolling back means undoing that commit.

**Changes to Part A:**
- The four placeholder pages are replaced by real pages (`features/pages/`).
- Commit drawer has a **Roll back...** button (hidden on abandoned commits) that opens `RollbackFlow` from `HistoryPage`; the mock backend performs a real rollback (new commit, original marked abandoned), and the realtime handler marks it in the cache too.
- Memory page supports `?item=<id>`, so the "Memories used" chips open the right tier and focus that item.
- Mock handlers: Part A's win any overlap with Part B/C's static mocks.

## Known limitations (carried over from the Parts B and C review, still true)

- All backend endpoints are guesses; the mocks are the only thing the UI has been designed against.
- Merge only handles key-value facets; Confirm-as-anchor and Purge need one click (no rationale or typed confirmation); audit filtering runs in the browser; the evaluation numbers are sample data; the pillar map contains placeholders ("Pillar 1 (fill in)") until you add the official PS 52 list.
- The merge flow does not trap focus (Part A's drawer does).
- "Trace back" shows a link to the traced commit in History rather than highlighting it in the graph.
- The `PillarMap` links do full page loads, which resets the mock state.
- Rollback semantics ("undo this commit") are an assumption about what your backend's `/rollback/:id` means.
- Mock data mixes currencies (Part B uses Rs., Part A uses $); the tests depend on Part B's values, so it was left as is.

## Verification status

Done: every file parses; every relative import and named export resolves; Part A's 13 logic tests, Part C's audit/CSV/health logic and Part B's `allocate()` were run and pass.

Not done: `npm install`, `tsc`, `vite build`, the Vitest component tests, the axe checks, the Playwright test, and any look at the app in a browser. Colour contrast was chosen by hand and not measured.
