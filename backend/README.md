# ContextForge

Model-agnostic, user-controllable context memory service for long-running LLM agents.

Built with **Python 3.11**, **FastAPI (async)**, **Pydantic v2**, **SQLAlchemy 2.0 (async)** (`SQLite` via `aiosqlite` or `PostgreSQL` via `asyncpg`), **AES-256-GCM** per-node encryption, and **pytest**.

---

## Part A Scope (Implemented)

1. **Domain Model & Structural-Sharing Commits**:
   - `MemoryNode` (`id`, `version_id`, `parent_node_id`, `content`, `summary`, `tier` `{KEEP, SUMMARIZE, ARCHIVE}`, `facets` map, `confidence` `0-100`, `source_link`, `trust_level` `{user, tool, external}`, `retention_policy` `{pin, decay_after_n_sessions, soft_forget}`, `status`, `extra_views`).
   - `Commit` (`id`, `parent_ids`, `branch`, `topic_label`, `trigger_reason`, `node_deltas`, `author`, `timestamp`, `is_rollback`, `rollback_target_commit_id`).
   - Unchanged nodes share `MemoryNodeVersionRecord` rows across commits and branches; commits record only changed node deltas.
2. **Commit DAG**:
   - Create commits, branch from any historical commit or branch head, 3-way LCA merge with facet-level conflict detection (never silently overwrites; returns `MergeConflict` items for user policy resolution via `fail`, `keep_ours`, `keep_theirs`, or `manual`), and state-preserving rollback (appends a new commit restoring target state while keeping full history).
3. **Subtree Isolation**:
   - Every read (`get_node`, `list_nodes`, `get_commit_history`) resolves strictly along the active/target branch's commit ancestry so parallel or abandoned branches never leak facts.
4. **Localized Incremental Updates**:
   - `edit_node` recomputes summaries only for the edited node and its `parent_node_id` ancestor chain, leaving sibling subtrees untouched, and returns `UpdateCostMetrics` (`nodes_recomputed`, `total_nodes_in_branch`, `hierarchy_depth`, `elapsed_ms`).
5. **Append-Only Audit Log**:
   - Every mutation writes an immutable `audit_log` entry recording `actor`, `action`, `decision`, `rationale`, `source_link`, `before_hash`, `after_hash`, and `timestamp` (enforced with SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers).
6. **Tombstoning & Crypto-Shredding**:
   - `purge_node` destroys the node's per-node AES-256-GCM key in `node_keys`, records a `TOMBSTONE` delta preserving graph shape (`logical_node_id`, `parent_node_id`), scrubs ancestor summaries, and prevents recovery even via historical commit reads or rollback.

---

## Database Schema

### 1. `sessions`
| Column | Type | Notes |
| --- | --- | --- |
| `id` | `VARCHAR(64)` PK | Session identifier |
| `name` | `VARCHAR(255)` | Human-readable name |
| `active_branch` | `VARCHAR(128)` | Default read scope (`main` initially) |
| `metadata_json` | `JSON` | Arbitrary session metadata |
| `created_at` | `TIMESTAMPTZ` | Creation timestamp |

### 2. `branches`
| Column | Type | Notes |
| --- | --- | --- |
| `id` | `VARCHAR(64)` PK | Branch row ID |
| `session_id` | `VARCHAR(64)` FK -> `sessions.id` | Unique with `name` |
| `name` | `VARCHAR(128)` | Branch name |
| `head_commit_id` | `VARCHAR(64)` | Current branch tip commit |
| `base_commit_id` | `VARCHAR(64)` | Commit this branch was created from |
| `created_by` | `VARCHAR(128)` | Author |
| `created_at` | `TIMESTAMPTZ` | Creation timestamp |

### 3. `commits` & `commit_parents`
- **`commits`**: `id` (PK), `session_id` (FK), `branch_name`, `topic_label`, `trigger_reason`, `author`, `timestamp`, `is_rollback`, `rollback_target_commit_id`.
- **`commit_parents`**: `commit_id` (PK, FK -> `commits.id`), `parent_id` (PK, FK -> `commits.id`), `ordinal` (`0` = primary parent, `1+` = merge parents).

### 4. `node_keys` (Crypto-Shredding Key Store)
| Column | Type | Notes |
| --- | --- | --- |
| `logical_node_id` | `VARCHAR(64)` PK | Logical memory node ID |
| `session_id` | `VARCHAR(64)` FK -> `sessions.id` | Owning session |
| `key_material` | `BLOB` (nullable) | 256-bit AES-GCM key; wiped to `NULL` on purge |
| `is_destroyed` | `BOOLEAN` | `TRUE` after crypto-shred purge |
| `created_at` | `TIMESTAMPTZ` | Key creation time |
| `destroyed_at` | `TIMESTAMPTZ` (nullable) | Destruction timestamp |

### 5. `memory_node_versions` (Content-Versioned Structural Sharing)
| Column | Type | Notes |
| --- | --- | --- |
| `version_id` | `VARCHAR(64)` PK | Immutable version identifier |
| `logical_node_id` | `VARCHAR(64)` | Logical node across versions |
| `session_id` | `VARCHAR(64)` FK -> `sessions.id` | Owning session |
| `parent_node_id` | `VARCHAR(64)` (nullable) | Hierarchy link for localized ancestor summary updates |
| `tier` | `VARCHAR(32)` | `KEEP` \| `SUMMARIZE` \| `ARCHIVE` |
| `trust_level` | `VARCHAR(32)` | `user` \| `tool` \| `external` |
| `status` | `VARCHAR(32)` | `active` \| `pending` \| `quarantined` \| `tombstoned` |
| `confidence` | `INTEGER` | `0..100` |
| `source_link` | `TEXT` (nullable) | Provenance pointer |
| `retention_policy_json` | `JSON` | `{pin, decay_after_n_sessions, soft_forget}` |
| `encrypted_content`, `content_nonce`, `content_hash` | `BLOB` / `CHAR(64)` | AES-256-GCM encrypted content + SHA-256 |
| `encrypted_facets`, `facets_nonce`, `facets_hash` | `BLOB` / `CHAR(64)` | AES-256-GCM encrypted facets JSON + SHA-256 |
| `encrypted_summary`, `summary_nonce`, `summary_hash` | `BLOB` / `CHAR(64)` | AES-256-GCM encrypted summary + SHA-256 |
| `extra_views_json` | `JSON` | Reserved slot for Part B QA pairs / valuation metadata |
| `created_at`, `created_by_commit_id` | `TIMESTAMPTZ`, `VARCHAR(64)` | Creation provenance |

### 6. `commit_deltas`
| Column | Type | Notes |
| --- | --- | --- |
| `id` | `VARCHAR(64)` PK | Delta ID |
| `commit_id` | `VARCHAR(64)` FK -> `commits.id` | Commit recording this delta |
| `logical_node_id` | `VARCHAR(64)` | Target logical node |
| `op` | `VARCHAR(32)` | `ADD` \| `UPDATE` \| `DELETE` \| `TOMBSTONE` |
| `prev_version_id` | `VARCHAR(64)` (nullable) | Previous version pointer |
| `new_version_id` | `VARCHAR(64)` (nullable) | New or shared version pointer |

### 7. `audit_log` (Append-Only)
| Column | Type | Notes |
| --- | --- | --- |
| `seq_id` | `INTEGER` PK | Monotonic sequence |
| `event_id` | `VARCHAR(64)` UNIQUE | Event UUID |
| `session_id` | `VARCHAR(64)` FK -> `sessions.id` | Owning session |
| `commit_id`, `logical_node_id`, `branch_name` | `VARCHAR` | Context identifiers |
| `actor`, `action`, `decision` | `VARCHAR` | Mutation actor & decision |
| `rationale`, `source_link` | `TEXT` | Audit justification & provenance |
| `before_hash`, `after_hash` | `CHAR(64)` | Integrity hashes before & after |
| `metadata_json`, `timestamp` | `JSON`, `TIMESTAMPTZ` | Additional context & time |

---

## Setup, Integrated Server & Running Tests

```powershell
cd C:\Users\SAITIRTHA BEHERA\Desktop\ContextForge
uv sync --python 3.11 --extra dev --extra models

# Start the unified Parts A + B + C Backend + Integrated Web UI at http://127.0.0.1:8000/
uv run python -m contextforge

# Fast unit/API/UI tests
uv run pytest -v -m "not integration"

# Real small local models integration test (all-MiniLM-L6-v2 + nli-deberta-v3-xsmall + Qdrant)
uv run pytest -v -m integration
```

---

## Part B Scope (Implemented)

1. **Asynchronous Valuation Pipeline + Read-Your-Writes Pending Overlay**:
   - `MemoryIntelligenceEngine.ingest_turn_async` immediately registers a branch-scoped draft in `PendingOverlayStore` so concurrent reads/retrievals see pending writes before background valuation commits.
   - `HybridValuationModel` computes novelty (`0.6 * embedding_distance + 0.4 * tfidf_distance`), active goal relevance (cosine vs active goal embedding), confidence `0-100`, and outputs `KEEP` / `SUMMARIZE` / `ARCHIVE` with rationale.
2. **Facet Extraction & Two-Stage Contradiction Handling**:
   - `RuleBasedFacetExtractor` extracts `budget`, `reply_language`, `deadlines`, and `constraints`.
   - `ContradictionChecker` checks structured facets deterministically first (numeric/entity compare) and invokes zero-shot NLI (`DeBERTaNLIModel` / `cross-encoder/nli-deberta-v3-xsmall`) **only** for free-text statements. Contradicting commits are held as `HeldCommit` (never applied to the DAG) and escalated to user policy (`keep_existing`, `accept_new`, `merge_manual`).
3. **Multi-View Nodes**:
   - Non-archived nodes store `facets`, precomputed answerable `qa_pairs` (in `extra_views["qa_pairs"]`), and a natural-language `summary`.
4. **Boundary Detection**:
   - `ShiftBoundaryDetector` detects `entity`, `time`, `location`, and `topic` shifts and stores `trigger_reason` as the commit `topic_label`.
5. **Hybrid Retrieval, Query Router, Adaptive Stopping & Budgeted Reconstruction**:
   - `HybridRetriever` fuses dense similarity (pluggable `ChromaVectorStoreAdapter` and `QdrantVectorStoreAdapter`, subtree-isolated via `allowed_node_ids`) + `BM25Okapi` + confidence weighting.
   - `RuleBasedQueryRouter` routes queries to `precision_priority`, `recall_priority`, or `judgment` (surfacing held conflicts), applies adaptive stopping, and enforces `token_budget` with per-item inclusion/drop explanations.
6. **Provenance Overhead**:
   - `ProvenanceTracker` measures and exposes valuation, facet extraction, multi-view, NLI, boundary, and audit tokens + latency alongside gross and net token savings.

---

## Part C Scope (Implemented)

1. **OpenAPI REST API & WebSocket Event Stream**:
   - Sessions, branches, commits, nodes (`inspect`, `edit` with mandatory rationale, `trim` respecting `pin`, `expand`, `confirm` quarantine), `merge`, `rollback`, `reconstruct`, filtered `audit`, `export`/`import` JSON, and live WebSocket `/ws/sessions/{session_id}`.
2. **RBAC & Multi-Agent Isolation**:
   - Roles `admin`, `editor`, `viewer`, `agent` enforced on every endpoint via `AuthManager`; multi-agent registration confines each agent to its own dedicated branch (`agent/<id>`).
3. **Privacy Engine & Memory-Poisoning Defense**:
   - `HybridPIIDetector` (Regex + NER) tags `EMAIL`, `SSN`, `CREDIT_CARD`, `PHONE`, `API_SECRET`, `IP_ADDRESS`, `PERSON`, `ORG`, `ADDRESS`.
   - `PrivacyEngine.selective_purge` & `verify_purge_unrecoverable` prove purged content cannot be recovered via retrieval, rollback, or JSON export.
   - `apply_poisoning_quarantine` quarantines `external`/`tool` trust-level content away from `KEEP` anchors until confirmed by an `admin`/`editor`.
4. **Integrations**:
   - OpenAI-compatible proxy (`POST /v1/chat/completions`), FastMCP server (`contextforge/integrations/mcp_server.py`), and thin `ContextForgeLangChainMemory`, `ContextForgeAutoGenMemory`, and `ContextForgeCrewAIMemory` adapters.
5. **Evaluation Harness, Locust, Dockerfile & CI**:
   - Multi-seed 1,000+ turn long-horizon evaluation (`python -m contextforge.evaluation.runner`) vs `full_history`, `sliding_window`, and `summarize_then_retrieve` with 95% CIs, measured P50/P99 latency, Precision@K/Recall@K, Contradiction F1, and Drift Recovery Rate.
   - Load test at `loadtest/locustfile.py`, container build in `Dockerfile`, CI workflow at `.github/workflows/ci.yml`, and deck claims mapping in `docs/DECK_CLAIM_TRACEABILITY.md`.

To swap to PostgreSQL, set `CONTEXTFORGE_DATABASE_URL`:
```powershell
$env:CONTEXTFORGE_DATABASE_URL = "postgresql+asyncpg://user:pass@localhost:5432/contextforge"
```

## Tests, load test and CI

```bash
pip install -e ".[dev]"
pytest -m "not slow and not integration"   # DAG, merge, rollback, isolation, tombstone, RBAC, privacy, retrieval (~5 s)
pytest -m slow                             # 1,000-turn, multi-seed evaluation harness (~20 s)
pip install -e ".[models]" && pytest -m integration   # real embedding + DeBERTa NLI models (downloads them)

# Load test (start the API first)
locust -f tests/load/locustfile.py --host http://127.0.0.1:8000 --headless -u 20 -r 5 -t 60s
```

`docs/CLAIMS.md` (repository root) maps each claim to the test that validates it. CI is in `.github/workflows/ci.yml`.
