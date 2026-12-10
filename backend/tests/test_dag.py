"""Part A: commit DAG, merge conflicts, rollback, subtree isolation, tombstoning, audit."""
from conftest import node


def test_branch_commit_and_lineage(api, sid, seeded):
    main = api.ok(api.get(f"/sessions/{sid}/commits?branch_name=main"))
    travel = api.ok(api.get(f"/sessions/{sid}/commits?branch_name=travel"))
    assert {c["topic_label"] for c in main} >= {"base", "fr"}
    assert {c["topic_label"] for c in travel} >= {"base", "es"}
    assert "fr" not in {c["topic_label"] for c in travel}, "a branch only sees its own ancestry"
    assert all("parent_ids" in c for c in main + travel)


def test_merge_detects_conflicts_and_never_overwrites_silently(api, sid, seeded):
    before = len(api.ok(api.get(f"/sessions/{sid}/commits")))
    dry = api.ok(api.post(f"/sessions/{sid}/merge", {"source_branch": "travel", "target_branch": "main", "dry_run": True}))
    assert dry["merged"] is False and dry["commit"] is None and dry["conflicts"]
    assert len(api.ok(api.get(f"/sessions/{sid}/commits"))) == before, "dry run must not commit"

    # default policy refuses to merge while conflicts exist
    blocked = api.ok(api.post(f"/sessions/{sid}/merge", {"source_branch": "travel", "target_branch": "main"}))
    assert blocked["merged"] is False and blocked["conflicts"]
    main = api.ok(api.get(f"/sessions/{sid}/nodes/n_lang?branch_name=main"))
    assert "French" in main["content"], "target branch must be untouched by a refused merge"


def test_manual_merge_applies_the_users_choice(api, sid, seeded):
    dry = api.ok(api.post(f"/sessions/{sid}/merge", {"source_branch": "travel", "target_branch": "main", "dry_run": True}))
    res = [{"logical_node_id": c["logical_node_id"], "facet_key": c["facet_key"], "use_side": "theirs"} for c in dry["conflicts"]]
    out = api.ok(api.post(f"/sessions/{sid}/merge", {
        "source_branch": "travel", "target_branch": "main", "policy": "manual", "resolutions": res, "rationale": "prefer Spanish"}))
    assert out["merged"] and out["commit"]
    assert "Spanish" in api.ok(api.get(f"/sessions/{sid}/nodes/n_lang?branch_name=main"))["content"]


def test_rollback_creates_new_commit_and_preserves_history(api, sid, seeded):
    n_before = len(api.ok(api.get(f"/sessions/{sid}/commits")))
    prev = api.ok(api.get(f"/sessions/{sid}/rollback/preview?target_commit_id={seeded['base']}&branch_name=main"))
    assert "n_lang" in prev["will_revert"]
    rb = api.ok(api.post(f"/sessions/{sid}/rollback", {"target_commit_id": seeded["base"], "branch_name": "main", "rationale": "undo"}))
    assert rb["id"] != seeded["base"]
    assert len(api.ok(api.get(f"/sessions/{sid}/commits"))) == n_before + 1, "history is preserved"
    assert "English" in api.ok(api.get(f"/sessions/{sid}/nodes/n_lang?branch_name=main"))["content"]


def test_subtree_isolation_between_branches(api, sid, seeded):
    api.ok(api.post(f"/sessions/{sid}/commits", {"branch_name": "travel", "topic_label": "only-travel",
                                                  "adds": [node("n_only_travel", "Hotel budget is 120 dollars")]}))
    on_main = {n["id"] for n in api.ok(api.get(f"/sessions/{sid}/nodes?branch_name=main"))}
    on_travel = {n["id"] for n in api.ok(api.get(f"/sessions/{sid}/nodes?branch_name=travel"))}
    assert "n_only_travel" in on_travel and "n_only_travel" not in on_main
    r = api.ok(api.post(f"/sessions/{sid}/reconstruct", {"query": "hotel budget", "branch_name": "main"}))
    assert all(i["logical_node_id"] != "n_only_travel" for i in r["included_items"]), "no cross-branch leakage"


def test_incremental_edit_reports_cost_and_logs_rationale(api, sid, seeded):
    out = api.ok(api.patch(f"/sessions/{sid}/nodes/n_lang", {"content": "Reply language is Tamil", "rationale": "user correction", "branch_name": "main"}))
    assert out["updated_node"]["content"].endswith("Tamil") and "metrics" in out
    audit = api.ok(api.get(f"/sessions/{sid}/audit?limit=500"))
    assert any(a["rationale"] == "user correction" for a in audit)


def test_audit_log_is_append_only_and_complete(api, sid, seeded):
    entries = api.ok(api.get(f"/sessions/{sid}/audit?limit=500"))
    seqs = [e["seq_id"] for e in entries]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert all(e["actor"] and e["decision"] for e in entries)


def test_tombstone_destroys_content_keeps_graph_and_audit(api, sid, seeded):
    api.ok(api.post(f"/sessions/{sid}/privacy/purge/n_phone", {"branch_name": "main", "rationale": "erase"}))
    nodes = {n["id"]: n for n in api.ok(api.get(f"/sessions/{sid}/nodes?branch_name=main&include_tombstoned=true"))}
    assert nodes["n_phone"]["status"] == "tombstoned"
    assert "98765" not in nodes["n_phone"]["content"] and "Ravi" not in nodes["n_phone"]["content"]
    assert any(a["action"] for a in api.ok(api.get(f"/sessions/{sid}/audit?limit=500")) if "PURGE" in a["action"].upper() or "TOMBSTONE" in a["action"].upper())
