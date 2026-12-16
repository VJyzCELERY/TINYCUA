"""Export a session's agent tree and transcripts as JSON or JSONL."""

from __future__ import annotations

import json
from typing import Any, Literal

from tinycua.runtime.messages import _default, load_message
from tinycua.store.db import Database

_ROW_KEYS = (
    "id",
    "parent_id",
    "worker_id",
    "role",
    "status",
    "title",
    "brief",
    "result",
    "error",
    "created_at",
    "ended_at",
)


async def _agents_with_messages(db: Database, session_id: str) -> list[dict[str, Any]]:
    agents = await db.fetch_all(
        "SELECT * FROM agent_runs WHERE session_id = ? ORDER BY created_at",
        (session_id,),
    )
    rows = await db.fetch_all(
        "SELECT m.agent_run_id, m.seq, m.content_json, m.created_at FROM messages m"
        " JOIN agent_runs a ON a.id = m.agent_run_id WHERE a.session_id = ?"
        " ORDER BY m.agent_run_id, m.seq",
        (session_id,),
    )
    by_agent: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        message = {
            **load_message(row["content_json"]),
            "seq": row["seq"],
            "created_at": row["created_at"],
        }
        by_agent.setdefault(row["agent_run_id"], []).append(message)
    return [
        {**{k: a[k] for k in _ROW_KEYS}, "messages": by_agent.get(a["id"], [])}
        for a in agents
    ]


async def export_session(
    db: Database, session_id: str, fmt: Literal["json", "jsonl"] = "json"
) -> str:
    """Serialize every agent of a session with its full transcript.

    Args:
        db: Database.
        session_id: Session to export.
        fmt: ``json`` for a nested agent tree, ``jsonl`` for one message per line.

    Returns:
        The export text.
    """
    session = dict(
        await db.fetch_one("SELECT * FROM sessions WHERE id = ?", (session_id,))
    )
    agents = await _agents_with_messages(db, session_id)
    if fmt == "jsonl":
        lines = [
            json.dumps(
                {
                    **m,
                    "agent_id": a["id"],
                    "agent_role": a["role"],
                    "parent_id": a["parent_id"],
                },
                default=_default,
            )
            for a in agents
            for m in a["messages"]
        ]
        return "\n".join(lines)
    by_id = {a["id"]: {**a, "children": []} for a in agents}
    roots = []
    for agent in by_id.values():
        parent = by_id.get(agent["parent_id"] or "")
        (parent["children"] if parent else roots).append(agent)
    return json.dumps({"session": session, "agents": roots}, default=_default, indent=2)
