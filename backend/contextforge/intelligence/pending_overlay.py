"""Pending overlay (read-your-writes) and held-contradiction state management."""

from __future__ import annotations

import uuid
from collections import defaultdict

from contextforge.domain.models import MemoryNodeCreate
from contextforge.intelligence.models import HeldCommit, PendingWriteEntry


class PendingOverlayStore:
    """Maintains per-(session, branch) in-flight writes and held contradicting commits."""

    def __init__(self) -> None:
        # (session_id, branch_name) -> {pending_id: PendingWriteEntry}
        self._inflight: dict[tuple[str, str], dict[str, PendingWriteEntry]] = defaultdict(dict)
        # (session_id, branch_name) -> {held_id: HeldCommit}
        self._held: dict[tuple[str, str], dict[str, HeldCommit]] = defaultdict(dict)
        # (session_id, branch_name) -> recent turn texts for boundary detection
        self._recent_turns: dict[tuple[str, str], list[str]] = defaultdict(list)

    def add_inflight(
        self,
        session_id: str,
        branch_name: str,
        node_draft: MemoryNodeCreate,
        author: str,
    ) -> PendingWriteEntry:
        pid = f"pend_{uuid.uuid4().hex[:12]}"
        entry = PendingWriteEntry(
            pending_id=pid,
            session_id=session_id,
            branch_name=branch_name,
            node_draft=node_draft,
            author=author,
        )
        self._inflight[(session_id, branch_name)][pid] = entry
        return entry

    def remove_inflight(self, session_id: str, branch_name: str, pending_id: str) -> None:
        self._inflight[(session_id, branch_name)].pop(pending_id, None)

    def list_inflight(self, session_id: str, branch_name: str) -> list[PendingWriteEntry]:
        return list(self._inflight[(session_id, branch_name)].values())

    def add_held(self, held: HeldCommit) -> HeldCommit:
        self._held[(held.session_id, held.branch_name)][held.held_id] = held
        return held

    def get_held(self, session_id: str, branch_name: str, held_id: str) -> HeldCommit | None:
        return self._held[(session_id, branch_name)].get(held_id)

    def list_held(self, session_id: str, branch_name: str) -> list[HeldCommit]:
        return [
            h
            for h in self._held[(session_id, branch_name)].values()
            if h.status == "pending_resolution"
        ]

    def mark_held_resolved(
        self, session_id: str, branch_name: str, held_id: str, status: str
    ) -> HeldCommit | None:
        entry = self._held[(session_id, branch_name)].get(held_id)
        if entry is not None:
            entry.status = status
        return entry

    def record_turn(self, session_id: str, branch_name: str, text: str, *, window: int = 8) -> None:
        buf = self._recent_turns[(session_id, branch_name)]
        buf.append(text)
        if len(buf) > window:
            del buf[:-window]

    def recent_turns(self, session_id: str, branch_name: str) -> list[str]:
        return list(self._recent_turns[(session_id, branch_name)])
