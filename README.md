# ContextForge — Integrated Frontend + Backend

This package keeps the React/Vite frontend and the uploaded ContextForge backend in separate folders.

## Structure

- `frontend/` — React + Vite UI
- `backend/` — uploaded ContextForge backend (Parts A/B/C architecture)
- `backend/legacy_model/` — prior uploaded core model retained for reference

## Requirements

- Python 3.11+
- Node.js 20+ and npm

## 1. Start the backend (Terminal 1)

```bash
cd backend
python -m venv .venv
# Windows:
.venv\\Scripts\\activate
# macOS/Linux:
# source .venv/bin/activate
pip install -e ".[dev]"
uvicorn contextforge.api.app:app --reload --env-file .env
```

Backend:
- API health: http://127.0.0.1:8000/health
- OpenAPI docs: http://127.0.0.1:8000/docs

The local `.env` sets `CONTEXTFORGE_BOOTSTRAP_ADMIN_TOKEN=dev-local-change-me`. The same token is set in `frontend/.env` and sent as `X-API-Key` for HTTP requests and as the `token` query parameter for WebSockets. On first startup, the backend creates an empty local workspace if no session exists; it does not insert mock memories.

## 2. Start the frontend (Terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

The frontend `.env` is configured for Vite proxy mode:
- `VITE_USE_MOCKS=false`
- `VITE_API_BASE=` (blank; frontend defaults to `/api`)
- `VITE_WS_BASE=` (blank; frontend uses `/ws`)
- `VITE_API_KEY=dev-local-change-me`

Restart `npm run dev` after changing frontend environment variables.

## Running frontend and backend on separate URLs

The browser calls the backend directly, so two things must line up:

1. **Frontend → backend address** (set before `npm run build`, in `frontend/.env`):
   ```
   VITE_API_BASE=https://your-backend.example.com
   VITE_API_KEY=<same token as the backend>
   ```
   `/api` is appended automatically; `VITE_WS_BASE` is derived from it (`wss://…/ws`) unless you set it.
2. **Backend allows the frontend's origin** (in `backend/.env`):
   ```
   CONTEXTFORGE_CORS_ORIGINS=https://your-frontend.example.com
   ```
   Use the exact origin (scheme + host + port, no path). Comma-separate several.

If the page shows "Cannot reach the ContextForge backend", the message includes the URL it tried. Check that URL in the
browser, then the CORS setting. Use `https` for both sites in production (an `https` page cannot open a `ws://` socket).

## How the frontend maps to the backend

Everything is session-scoped under `/v1/sessions/{id}/…` (reachable as `/api/sessions/{id}/…`):

| Screen | Backend endpoints |
| --- | --- |
| Held for review | `GET held-commits`, `POST held-commits/{id}/resolve` |
| Merge branches | `POST merge` (`dry_run: true` to detect conflicts; `policy: manual` to apply) |
| Rollback | `GET rollback/preview`, `POST rollback` |
| Answers & trace back | `POST reconstruct`, `GET nodes/{id}/history`, `PATCH nodes/{id}` |
| Privacy | `GET privacy/scan`, `POST privacy/purge/{id}`, `POST privacy/verify/{id}` |
| Evaluation | `POST /v1/evaluation/run` (on demand), `GET health`, `GET provenance`, `POST counterfactual` |
| Audit | `GET audit` |

Notes: the backend does not store "replies", so the Answers tab asks a question and shows which memories answered it.
The benchmark takes about a minute and runs only when you press **Run benchmark**.
Mock mode (`VITE_USE_MOCKS=true`) only covers the unit-test fixtures for these screens; use the real backend for everything else.

## Security

The included API token is for local development only. Change `CONTEXTFORGE_BOOTSTRAP_ADMIN_TOKEN` in `backend/.env` and `VITE_API_KEY` in `frontend/.env` together before exposing the service beyond localhost. Because `VITE_API_KEY` is compiled into the frontend bundle, anyone who can load the site can read it; put real authentication in front of a public deployment. Never commit production secrets.
