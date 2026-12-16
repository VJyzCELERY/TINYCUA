"""Session event bus: persist, then broadcast; replay from a sequence number.

Example:
    >>> bus = EventBus(db)
    >>> await bus.publish(session_id, "agent.status", {"status": "running"})
    >>> async for event in bus.subscribe(session_id, since=0): ...
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from tinycua.store.db import Database


class EventBus:
    """Fan-out of session events with durable replay.

    Persisted events get a monotonically increasing ``seq``; ephemeral events
    (e.g. token deltas) are broadcast with ``seq=None`` and never replayed.
    """

    def __init__(self, db: Database) -> None:
        self._db = db
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)

    async def publish(
        self,
        session_id: str,
        type_: str,
        payload: dict[str, Any],
        *,
        agent_run_id: str | None = None,
        ephemeral: bool = False,
    ) -> dict[str, Any]:
        """Persist (unless ephemeral) and broadcast one event.

        Args:
            session_id: Owning session.
            type_: Event type, e.g. ``agent.status``.
            payload: JSON-serializable body.
            agent_run_id: Agent the event belongs to, if any.
            ephemeral: Broadcast only; do not persist or assign ``seq``.

        Returns:
            The event as delivered to subscribers.
        """
        now = time.time()
        seq = None
        if not ephemeral:
            seq = await self._db.execute(
                "INSERT INTO events(session_id, agent_run_id, type, payload_json,"
                " created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    session_id,
                    agent_run_id,
                    type_,
                    json.dumps(payload, default=str),
                    now,
                ),
            )
        event = {
            "seq": seq,
            "session_id": session_id,
            "agent_run_id": agent_run_id,
            "type": type_,
            "payload": payload,
            "created_at": now,
        }
        for queue in list(self._subscribers[session_id]):
            queue.put_nowait(event)
        return event

    async def subscribe(
        self, session_id: str, since: int = 0
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield persisted events after ``since``, then live events.

        Args:
            session_id: Session to follow.
            since: Last ``seq`` the caller already has.

        Yields:
            Event dicts in order, without duplicates.
        """
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers[session_id].add(queue)
        try:
            last = since
            for event in await self.replay(session_id, since):
                last = event["seq"]
                yield event
            while True:
                event = await queue.get()
                if event["seq"] is not None and event["seq"] <= last:
                    continue
                last = event["seq"] or last
                yield event
        finally:
            self._subscribers[session_id].discard(queue)

    async def replay(self, session_id: str, since: int = 0) -> list[dict[str, Any]]:
        """Return persisted events with ``seq > since`` in order."""
        rows = await self._db.fetch_all(
            "SELECT * FROM events WHERE session_id = ? AND seq > ? ORDER BY seq",
            (session_id, since),
        )
        return [
            {
                **{
                    k: row[k]
                    for k in ("seq", "session_id", "agent_run_id", "type", "created_at")
                },
                "payload": json.loads(row["payload_json"]),
            }
            for row in rows
        ]
