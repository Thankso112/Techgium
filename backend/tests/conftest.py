"""Shared fixtures: a real app (temp SQLite DB, deterministic embedder, mock NLI) behind a TestClient."""
from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

logging.disable(logging.CRITICAL)

ADMIN = "test-admin-token"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("CONTEXTFORGE_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("CONTEXTFORGE_BOOTSTRAP_ADMIN_TOKEN", ADMIN)
    monkeypatch.setenv("CONTEXTFORGE_CORS_ORIGINS", "https://app.example.com/")
    from contextforge.api.app import create_app

    return create_app()


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


class Api:
    """Tiny helper that calls the API the same way the frontend does."""

    def __init__(self, client: TestClient, token: str = ADMIN):
        self.c, self.h = client, {"X-API-Key": token}

    def get(self, path, **kw):
        return self.c.get("/api" + path, headers=self.h, **kw)

    def post(self, path, body=None):
        return self.c.post("/api" + path, headers=self.h, json=body)

    def patch(self, path, body):
        return self.c.patch("/api" + path, headers=self.h, json=body)

    def ok(self, r):
        assert r.status_code < 300, f"{r.request.method} {r.request.url.path}: {r.status_code} {r.text}"
        return r.json()


@pytest.fixture()
def api(client):
    return Api(client)


@pytest.fixture()
def sid(api):
    return api.ok(api.get("/sessions"))[0]["id"]


def node(nid, content, **facets):
    n = {"id": nid, "content": content}
    if facets:
        n["facets"] = facets
    return n


@pytest.fixture()
def seeded(api, sid):
    """main has n_lang=English and a PII node; branch `travel` changes language, main changes it again."""
    base = api.ok(api.post(f"/sessions/{sid}/commits", {
        "branch_name": "main", "topic_label": "base",
        "adds": [node("n_lang", "Reply language is English", key="reply_language", value="English"),
                 node("n_phone", "Call me on +91 98765 43210, I am Ravi Menon", key="contact")],
    }))
    api.ok(api.post(f"/sessions/{sid}/branches", {"branch_name": "travel", "from_branch": "main"}))
    api.ok(api.post(f"/sessions/{sid}/commits", {
        "branch_name": "travel", "topic_label": "es",
        "updates": {"n_lang": node("n_lang", "Reply language is Spanish", key="reply_language", value="Spanish")},
    }))
    api.ok(api.post(f"/sessions/{sid}/commits", {
        "branch_name": "main", "topic_label": "fr",
        "updates": {"n_lang": node("n_lang", "Reply language is French", key="reply_language", value="French")},
    }))
    return {"base": base["id"]}
