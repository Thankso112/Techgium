"""Locust load test for the ContextForge API.

    locust -f tests/load/locustfile.py --host http://127.0.0.1:8000            # web UI on :8089
    locust -f tests/load/locustfile.py --host http://127.0.0.1:8000 \
           --headless -u 20 -r 5 -t 60s --csv load                              # CI / headless

Environment: CF_API_KEY (default dev-local-change-me), CF_SESSION (default: the first session).
Reads dominate (retrieval is the hot path); writes go to one branch per simulated user so users never
contend for the same branch head.
"""
from __future__ import annotations

import os
import random
import uuid

from locust import HttpUser, between, events, task

KEY = os.getenv("CF_API_KEY", "dev-local-change-me")
QUERIES = ["what is the budget", "which language should replies use", "summarize the plan",
           "does the new plan conflict with the constraints", "deadlines"]


class ContextForgeUser(HttpUser):
    wait_time = between(0.2, 1.0)

    def on_start(self):
        self.client.headers.update({"X-API-Key": KEY})
        self.sid = os.getenv("CF_SESSION") or self.client.get("/api/sessions").json()[0]["id"]
        self.branch = f"load-{uuid.uuid4().hex[:8]}"
        self.client.post(f"/api/sessions/{self.sid}/branches", json={"branch_name": self.branch, "from_branch": "main"},
                         name="POST /sessions/:id/branches")
        self.n = 0

    @task(6)
    def reconstruct(self):
        self.client.post(f"/api/sessions/{self.sid}/reconstruct",
                         json={"query": random.choice(QUERIES), "branch_name": self.branch, "token_budget": 600},
                         name="POST /sessions/:id/reconstruct")

    @task(3)
    def commit(self):
        self.n += 1
        self.client.post(f"/api/sessions/{self.sid}/commits", name="POST /sessions/:id/commits", json={
            "branch_name": self.branch, "topic_label": f"load-{self.n}",
            "adds": [{"id": f"{self.branch}-{self.n}", "content": f"Load fact {self.n}: budget item {random.randint(1, 999)}",
                      "facets": {"key": f"k{self.n}", "value": str(self.n)}}]})

    @task(2)
    def list_nodes(self):
        self.client.get(f"/api/sessions/{self.sid}/nodes?branch_name={self.branch}", name="GET /sessions/:id/nodes")

    @task(1)
    def audit_and_health(self):
        self.client.get(f"/api/sessions/{self.sid}/audit?limit=50", name="GET /sessions/:id/audit")
        self.client.get(f"/api/sessions/{self.sid}/health?branch_name={self.branch}", name="GET /sessions/:id/health")


@events.quitting.add_listener
def _fail_on_errors(environment, **_):
    """Make CI fail when more than 1% of requests fail or p95 exceeds 2 s."""
    s = environment.stats.total
    if s.num_requests and (s.fail_ratio > 0.01 or s.get_response_time_percentile(0.95) > 2000):
        environment.process_exit_code = 1
