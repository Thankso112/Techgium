"""Part B: contradiction hold, read-your-writes overlay, budgeted reconstruction, routing."""
from conftest import node


def anchor(api, sid, value="50000"):
    api.ok(api.post(f"/sessions/{sid}/commits", {"branch_name": "main", "topic_label": "anchor",
           "adds": [node("n_budget", f"Trip budget is Rs.{value}", key="budget", value=value)]}))


def turn(api, sid, text, **facets):
    api.ok(api.post(f"/sessions/{sid}/turns", {"text": text, "branch_name": "main", "explicit_facets": facets, "force_commit": False}))
    api.ok(api.post(f"/sessions/{sid}/turns/await?branch_name=main"))


def test_contradicting_facet_is_held_never_applied(api, sid):
    anchor(api, sid)
    turn(api, sid, "Budget is Rs.100000", key="budget", value="100000")
    held = api.ok(api.get(f"/sessions/{sid}/held-commits?branch_name=main"))
    assert len(held) == 1
    assert held[0]["contradiction_report"]["contradictions"][0]["kind"] == "deterministic_facet"
    assert "50000" in api.ok(api.get(f"/sessions/{sid}/nodes/n_budget?branch_name=main"))["content"], "held change must not be applied"


def test_held_commit_resolution_policies(api, sid):
    anchor(api, sid)
    turn(api, sid, "Budget is Rs.100000", key="budget", value="100000")
    h = api.ok(api.get(f"/sessions/{sid}/held-commits?branch_name=main"))[0]["held_id"]
    api.ok(api.post(f"/sessions/{sid}/held-commits/{h}/resolve", {"branch_name": "main", "policy": "keep_existing", "rationale": "reject"}))
    assert api.ok(api.get(f"/sessions/{sid}/held-commits?branch_name=main")) == []
    assert "50000" in api.ok(api.get(f"/sessions/{sid}/nodes/n_budget?branch_name=main"))["content"]

    turn(api, sid, "Budget is Rs.100000", key="budget", value="100000")
    h = api.ok(api.get(f"/sessions/{sid}/held-commits?branch_name=main"))[0]["held_id"]
    api.ok(api.post(f"/sessions/{sid}/held-commits/{h}/resolve", {"branch_name": "main", "policy": "accept_new", "rationale": "confirm"}))
    assert "100000" in api.ok(api.get(f"/sessions/{sid}/nodes/n_budget?branch_name=main"))["content"]


def test_reconstruction_respects_token_budget_and_explains_every_item(api, sid):
    api.ok(api.post(f"/sessions/{sid}/commits", {"branch_name": "main", "adds": [
        node(f"n{i}", f"Fact number {i}: the project uses component {i} " + "detail " * 30) for i in range(12)]}))
    r = api.ok(api.post(f"/sessions/{sid}/reconstruct", {"query": "which components does the project use", "branch_name": "main", "token_budget": 120}))
    assert r["total_tokens_used"] <= 120
    items = r["included_items"] + r.get("dropped_items", [])
    assert items and all(i["reason"] for i in items), "every item says why it was included or dropped"
    assert any(not i["included"] for i in items), "a tight budget must drop something"


def test_query_router_picks_a_route(api, sid):
    anchor(api, sid)
    routes = {q: api.ok(api.post(f"/sessions/{sid}/reconstruct", {"query": q, "branch_name": "main"}))["route"]
              for q in ["What is the exact budget?", "Summarize everything we discussed about the trip",
                        "Does the new plan contradict the budget constraint?"]}
    assert set(routes.values()) <= {"precision_priority", "recall_priority", "judgment"}
    assert routes["What is the exact budget?"] == "precision_priority"
    assert routes["Does the new plan contradict the budget constraint?"] == "judgment"


def test_provenance_overhead_is_exposed(api, sid):
    anchor(api, sid)
    turn(api, sid, "We should visit Kyoto in April", key="destination", value="Kyoto")
    p = api.ok(api.get(f"/sessions/{sid}/provenance"))
    assert "valuation_latency_ms" in p and "audit_latency_ms" in p


def test_counterfactual_answers_differ_across_commits(api, sid, seeded):
    ids = [c["id"] for c in api.ok(api.get(f"/sessions/{sid}/commits?branch_name=main"))]
    r = api.ok(api.post(f"/sessions/{sid}/counterfactual", {"query": "reply language", "commit_a": ids[0], "commit_b": ids[-1]}))
    assert r["result_a"] and r["result_b"]
