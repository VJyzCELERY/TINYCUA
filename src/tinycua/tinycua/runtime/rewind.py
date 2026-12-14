"""Rewind a session to just before one of the user's messages.

A rewind removes that message and everything after it from the main agent's
history, deletes the agents started since (with their work rows, approvals and
events), and restores the files those agents and the main agent changed since.
The conductor stops the agents first; this module does the stored-state work.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.messages import load_message
from tinycua.store.db import Database
from tinycua.tools.workspace import digest

NOT_YOURS = "message {seq} is not a message you sent"


class RewindError(ValueError):
    """The session cannot be rewound to the requested message."""


async def rewind_point(db: Database, main_id: str, seq: int) -> float:
    """Return when the user's message ``seq`` of the main agent was stored.

    Raises:
        RewindError: If ``seq`` is not a user message (worker reports excluded).
    """
    row = await db.fetch_one(
        "SELECT role, content_json, created_at FROM messages"
        " WHERE agent_run_id = ? AND seq = ?",
        (main_id, seq),
    )
    if row is None or row["role"] != "user":
        raise RewindError(NOT_YOURS.format(seq=seq))
    content = load_message(row["content_json"]).get("content")
    if isinstance(content, str) and content.startswith("[worker "):
        raise RewindError(NOT_YOURS.format(seq=seq))
    return row["created_at"]


async def later_agents(
    db: Database, session_id: str, main_id: str, since: float
) -> list[str]:
    """Return the agents main started at or after ``since``, with their trees.

    Agents a worker kept by the rewind started later stay: they belong to it.
    """
    rows = await db.fetch_all(
        "SELECT id, parent_id, created_at FROM agent_runs WHERE session_id = ?"
        " ORDER BY created_at",
        (session_id,),
    )
    found = {
        r["id"] for r in rows if r["parent_id"] == main_id and r["created_at"] >= since
    }
    for row in rows:  # creation order: a parent comes before its children
        if row["parent_id"] in found:
            found.add(row["id"])
    return [r["id"] for r in rows if r["id"] in found]


async def restore_files(
    db: Database,
    changes: ChangeLog,
    root: Path,
    *,
    session_id: str,
    main_id: str,
    agents: list[str],
    since: float,
) -> list[str]:
    """Revert the changes main and ``agents`` made since ``since``, newest first.

    Every affected file is checked before any is touched.

    Returns:
        Paths restored.

    Raises:
        RewindError: If a file changed since its last recorded change.
    """
    owners = {main_id, *agents}
    rows = [
        row
        for row in await db.fetch_all(
            "SELECT id, path, after_sha, agent_run_id FROM file_changes"
            " WHERE session_id = ? AND reverted_at IS NULL AND created_at >= ?"
            " ORDER BY id DESC",
            (session_id, since),
        )
        if row["agent_run_id"] in owners
    ]
    newest: dict[str, dict[str, Any]] = {}
    for row in rows:
        newest.setdefault(row["path"], row)
    changed = sorted(
        path for path, row in newest.items() if _sha(root / path) != row["after_sha"]
    )
    if changed:
        raise RewindError(
            "these files changed since TinyCUA last edited them: " + ", ".join(changed)
        )
    for row in rows:
        await changes.revert(row["id"], root)
    return sorted(newest)


def _sha(path: Path) -> str | None:
    return digest(path.read_bytes()) if path.is_file() else None


async def forget(
    db: Database,
    *,
    session_id: str,
    main_id: str,
    seq: int,
    since: float,
    agents: list[str],
) -> None:
    """Delete main's history from ``seq`` and every trace of ``agents``."""
    for sql in (
        "DELETE FROM events WHERE session_id = ? AND agent_run_id = ?"
        " AND created_at >= ?",
        "DELETE FROM approvals WHERE session_id = ? AND agent_run_id = ?"
        " AND created_at >= ?",
    ):
        await db.execute(sql, (session_id, main_id, since))
    for aid in agents:
        await db.execute(
            "DELETE FROM events WHERE session_id = ? AND agent_run_id = ?",
            (session_id, aid),
        )
        await db.execute(
            "DELETE FROM approvals WHERE session_id = ? AND agent_run_id = ?",
            (session_id, aid),
        )
        await db.execute("DELETE FROM worker_goals WHERE worker_id = ?", (aid,))
        await db.execute("DELETE FROM tasks WHERE worker_id = ?", (aid,))
        await db.execute("DELETE FROM facts WHERE worker_id = ?", (aid,))
        await db.execute("DELETE FROM agent_runs WHERE id = ?", (aid,))
    await db.execute(
        "DELETE FROM messages WHERE agent_run_id = ? AND seq >= ?", (main_id, seq)
    )
    await db.execute(
        "DELETE FROM compactions WHERE agent_run_id = ? AND upto_seq >= ?",
        (main_id, seq),
    )
    await db.execute(
        "DELETE FROM notes WHERE agent_run_id = ? AND (from_seq >= ? OR to_seq >= ?)",
        (main_id, seq, seq),
    )
