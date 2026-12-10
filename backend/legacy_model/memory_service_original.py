"""Glue between your backend and contextforge_core. Independent of your existing code:
you only supply two functions that read/write a JSON-serialisable dict (use app/db.py)."""
from __future__ import annotations
import threading
from typing import Callable, Optional

from app.contextforge_core import ContextMemory, RuleClassifier

# Facets the engine uses to detect contradictions (edit for your domain).
FACETS = {"budget": r"\bbudget\b", "database": r"\bdatabase\b", "language": r"\blanguage\b"}


class MemoryService:
    def __init__(self, load: Callable[[str], Optional[dict]], save: Callable[[str, dict], None],
                 classifier=None, **memory_kwargs):
        self._load, self._save = load, save
        self._kw = dict(classifier=classifier or RuleClassifier(FACETS), **memory_kwargs)
        self._cache: dict = {}
        self._lock = threading.Lock()

    def get(self, memory_id: str) -> ContextMemory:
        with self._lock:
            if memory_id not in self._cache:
                state = self._load(memory_id)
                self._cache[memory_id] = (ContextMemory.from_export(state, **self._kw) if state
                                          else ContextMemory(memory_id, **self._kw))
            return self._cache[memory_id]

    def save(self, memory_id: str) -> None:
        self._save(memory_id, self.get(memory_id).export())

    # ---- the three calls most agent loops need ----
    def ingest(self, memory_id: str, text: str, **kw) -> dict:
        r = self.get(memory_id).ingest(text, **kw).to_dict()
        self.save(memory_id)
        return r

    def build_messages(self, memory_id: str, query: str, budget: Optional[int] = None) -> tuple:
        """Returns (messages_for_your_llm, explanation_dict). Read-only: no save needed."""
        ctx = self.get(memory_id).context(query, budget)
        return ctx.to_messages(), ctx.to_dict()

    def call(self, memory_id: str, method: str, *args, **kw):
        """Generic pass-through for any other ContextMemory method (rollback, merge, pin, purge_pii, ...);
        saves afterwards. Example: svc.call(uid, 'rollback', 'c3')."""
        out = getattr(self.get(memory_id), method)(*args, **kw)
        self.save(memory_id)
        return out.to_dict() if hasattr(out, "to_dict") else out
