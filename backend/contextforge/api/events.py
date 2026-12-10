"""WebSocket event bus broadcasting real-time ContextForge session mutations."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect


class WebSocketEventBus:
    """In-process pub/sub event bus for WebSocket subscribers per session."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, session_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._subscribers[session_id].add(websocket)

    def disconnect(self, session_id: str, websocket: WebSocket) -> None:
        self._subscribers[session_id].discard(websocket)

    async def publish(
        self,
        session_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        message = {
            "event": event_type,
            "session_id": session_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "payload": payload,
        }
        stale: list[WebSocket] = []
        for ws in list(self._subscribers.get(session_id, ())):
            try:
                await ws.send_json(message)
            except (RuntimeError, WebSocketDisconnect, ConnectionError):
                stale.append(ws)
        for ws in stale:
            self.disconnect(session_id, ws)
