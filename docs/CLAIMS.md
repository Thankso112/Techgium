# Claims → tests

Each row is a claim from the ContextForge brief (the backend/frontend prompt specs) and the automated test that
validates it. **The slide deck itself was not available when this table was written**, so claims are taken from the
prompt requirements. If a deck slide words a claim differently, rename the "Claim" cell to match and keep the test.

Run everything: `cd backend && pytest -m "not integration"` · `cd frontend && npm test && npm run test:e2e`

## Backend

| Claim | Validated by |
| --- | --- |
| History is a commit DAG; branches see only their own ancestry (subtree isolation) | `tests/test_dag.py::test_branch_commit_and_lineage`, `::test_subtree_isolation_between_branches` |
| Merge never silently overwrites; conflicts are returned for a user policy | `tests/test_dag.py::test_merge_detects_conflicts_and_never_overwrites_silently`, `::test_manual_merge_applies_the_users_choice` |
| Rollback is state-preserving: it creates a NEW commit and keeps history | `tests/test_dag.py::test_rollback_creates_new_commit_and_preserves_history` |
| Edits are incremental, report update cost, and log a rationale | `tests/test_dag.py::test_incremental_edit_reports_cost_and_logs_rationale` |
| Audit log is append-only and records actor and decision for every mutation | `tests/test_dag.py::test_audit_log_is_append_only_and_complete` |
| Purge destroys content (crypto-shredding) but keeps graph shape and audit entry | `tests/test_dag.py::test_tombstone_destroys_content_keeps_graph_and_audit` |
| A contradicting fact is HELD, never applied; the user resolves it | `tests/test_intelligence.py::test_contradicting_facet_is_held_never_applied`, `::test_held_commit_resolution_policies` |
| Reconstruction respects the token budget and explains every include/drop | `tests/test_intelligence.py::test_reconstruction_respects_token_budget_and_explains_every_item` |
| Query router picks Precision / Recall / Judgment routes | `tests/test_intelligence.py::test_query_router_picks_a_route` |
| Valuation/audit overhead is measured and exposed | `tests/test_intelligence.py::test_provenance_overhead_is_exposed` |
| Same question can be replayed against two points in history | `tests/test_intelligence.py::test_counterfactual_answers_differ_across_commits` |
| Real embedding + DeBERTa NLI models work end to end | `tests/test_real_models.py` (marker `integration`) |
| RBAC is enforced (viewer read-only; no token = 401) | `tests/test_api_security.py::test_requests_without_a_token_are_rejected`, `::test_viewer_can_read_but_not_write` |
| Multi-agent mode confines each agent to its own branch | `tests/test_api_security.py::test_agent_is_confined_to_its_own_branch` |
| PII is detected (regex + NER), including Indian mobile numbers | `tests/test_api_security.py::test_pii_scan_finds_phone_and_name` |
| Purged content cannot be recovered via retrieval, rollback or export | `tests/test_api_security.py::test_purge_is_verifiably_unrecoverable` |
| External/tool content is quarantined from KEEP anchors until a user confirms | `tests/test_api_security.py::test_external_content_is_quarantined_until_confirmed` |
| State exports and re-imports as JSON | `tests/test_api_security.py::test_export_import_roundtrip` |
| WebSocket stream requires a token and emits `{event, payload}` frames | `tests/test_api_security.py::test_websocket_requires_token_and_streams_backend_events` |
| Only configured frontend origins may call the API (CORS) | `tests/test_api_security.py::test_cors_allows_configured_origin_only` |
| P50/P99, F1, drift-recovery and 95% CIs are defined precisely | `tests/test_evaluation.py` (first four tests) |
| Harness runs 1,000+ turns, seeded, vs. full-history / sliding-window / summarize-then-retrieve | `tests/test_evaluation.py::test_harness_runs_all_systems_with_seeds` (marker `slow`) |
| The API holds up under concurrent load | `tests/load/locustfile.py` (CI fails on >1% errors or p95 > 2 s) |

## Frontend

| Claim | Validated by |
| --- | --- |
| Conflicting merges require a decision per conflict; "keep both" needs a note | `src/test/flows.test.tsx` → merge conflict |
| Rollback previews the change and requires confirmation | `src/test/flows.test.tsx` → rollback |
| Purge says "content destroyed, history kept" and lists purged items | `src/test/flows.test.tsx` → purge |
| Audit filtering and CSV export (with escaping) work | `src/test/flows.test.tsx` → audit |
| Audit and Health views have no accessibility violations (axe) | `src/test/flows.test.tsx` → accessibility |
| Backend WebSocket frames update the UI; the API/WS base URL works for separately hosted backends | `src/test/connection.test.ts` |
| Token budget reflects the backend's real keep/summarise/drop decisions | `src/test/connection.test.ts` → token budget |
| Shell and core screens render | `e2e/smoke.spec.ts` |
