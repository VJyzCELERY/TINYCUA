"""Agent memory tools: ``recall``, ``pin`` and ``mark`` (VCC style).

Compaction replaces old turns with a summary whose transcript lines are
numbered ``#N`` (the message ``seq``). These tools let an agent read its own
raw history back, keep standing instructions across compactions, and label
stretches of work as notes. Every tool is bound to one agent run.
"""

from __future__ import annotations

import json
import re
import time

from tinycua_sdk import Tool, tool

from tinycua.store.db import Database

_PIN_KEY = re.compile(r"[A-Za-z0-9_.-]{1,40}")
_MAX_PIN_TEXT = 500
MAX_RANGE = 200
_LINE_WIDTH = 200


async def set_pin(
    db: Database, scope_id: str, key: str, text: str, source: str
) -> None:
    """Insert or replace the pin ``key`` in ``scope_id`` (agent or session id)."""
    await db.execute(
        "INSERT INTO pins(scope_id, key, text, source, created_at)"
        " VALUES (?, ?, ?, ?, ?) ON CONFLICT(scope_id, key)"
        " DO UPDATE SET text = excluded.text, source = excluded.source",
        (scope_id, key, text, source, time.time()),
    )


def transcript_line(row: dict) -> str:
    """Format a message row as one trimmed ``#N role: text`` line."""
    text = " ".join(str(row["text"]).split())
    if len(text) > _LINE_WIDTH:
        text = text[: _LINE_WIDTH - 1] + "…"
    return f"#{row['seq']} {row['role']}: {text}"


def _fts_query(query: str) -> str:
    """Quote each word so user text never hits FTS5 syntax; match any word."""
    return " OR ".join(f'"{word}"' for word in re.findall(r"\w+", query))


async def search_messages(
    db: Database, query: str, agent_ids: list[str], limit: int
) -> list[dict]:
    """Return messages of ``agent_ids`` matching any keyword, best (BM25) first.

    Args:
        db: Store holding the messages.
        query: Free text; each word is matched literally.
        agent_ids: Agents whose transcripts to search.
        limit: Most rows to return.

    Returns:
        Rows with ``agent_run_id``, ``seq``, ``role`` and ``text``.
    """
    match = _fts_query(query)
    if not match or not agent_ids:
        return []
    return await db.fetch_all(
        "SELECT m.agent_run_id, m.seq, m.role, m.text FROM messages_fts"
        " JOIN messages m ON m.id = messages_fts.rowid"
        " WHERE messages_fts MATCH ?"
        " AND m.agent_run_id IN (SELECT value FROM json_each(?))"
        " ORDER BY bm25(messages_fts) LIMIT ?",
        (match, json.dumps(agent_ids), limit),
    )


async def read_range(db: Database, agent_id: str, first: int, last: int) -> str:
    """Return an agent's ``#N`` range line by line (at most ``MAX_RANGE``)."""
    last = min(last, first + MAX_RANGE - 1)
    rows = await db.fetch_all(
        "SELECT seq, role, text FROM messages WHERE agent_run_id = ?"
        " AND seq BETWEEN ? AND ? ORDER BY seq",
        (agent_id, first, last),
    )
    return (
        "\n".join(transcript_line(r) for r in rows) or f"no messages #{first}-#{last}"
    )


class _Memory:
    """Queries behind the memory tools for one agent run."""

    def __init__(self, db: Database, aid: str) -> None:
        self.db, self.aid = db, aid

    async def search(self, query: str, regex: bool, limit: int) -> str:
        """Return ``#N`` lines matching keywords (BM25) or a regex."""
        if regex:
            try:
                pattern = re.compile(query)
            except re.error as exc:
                return f"invalid regex: {exc}"
            rows = await self.db.fetch_all(
                "SELECT seq, role, text FROM messages WHERE agent_run_id = ?"
                " ORDER BY seq",
                (self.aid,),
            )
            hits = [r for r in rows if pattern.search(r["text"])][:limit]
        else:
            hits = await search_messages(self.db, query, [self.aid], limit)
        return "\n".join(transcript_line(r) for r in hits) or "no matches"

    async def read_ref(self, seq: int) -> str:
        """Return one stored message in full."""
        row = await self.db.fetch_one(
            "SELECT role, content_json FROM messages"
            " WHERE agent_run_id = ? AND seq = ?",
            (self.aid, seq),
        )
        return f"#{seq} {row[0]}:\n{row[1]}" if row else f"no message #{seq}"

    async def read_range(self, first: int, last: int) -> str:
        """Return a ``#N`` range line by line."""
        return await read_range(self.db, self.aid, first, last)

    async def read_note(self, note: str) -> str:
        """Return one note with its body."""
        row = await self.db.fetch_one(
            "SELECT id, tag, from_seq, to_seq, title, body FROM notes"
            " WHERE agent_run_id = ? AND id = ?",
            (self.aid, note.removeprefix("n")),
        )
        if row is None:
            return f"no note {note}"
        return f"n{row[0]} [{row[1]}] #{row[2]}-#{row[3]} {row[4]}\n{row[5]}".rstrip()

    async def list_tag(self, tag: str) -> str:
        """List the notes of one tag."""
        rows = await self.db.fetch_all(
            "SELECT id, from_seq, to_seq, title FROM notes"
            " WHERE agent_run_id = ? AND tag = ? ORDER BY id",
            (self.aid, tag),
        )
        lines = [
            f"n{r['id']} #{r['from_seq']}-#{r['to_seq']} {r['title']}" for r in rows
        ]
        return "\n".join(lines) or f"no notes tagged {tag}"

    async def next_seq(self) -> int:
        """Return the seq the agent's next message will get."""
        row = await self.db.fetch_one(
            "SELECT COALESCE(MAX(seq) + 1, 0) FROM messages WHERE agent_run_id = ?",
            (self.aid,),
        )
        return int(row[0])

    async def add_note(
        self, tag: str, first: int, last: int | None, title: str, body: str
    ) -> int:
        """Insert a note (open when ``last`` is ``None``) and return its id."""
        return await self.db.execute(
            "INSERT INTO notes(agent_run_id, tag, from_seq, to_seq, title, body,"
            " open, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (self.aid, tag, first, last, title, body, int(last is None), time.time()),
        )

    async def close_mark(self, tag: str, title: str, body: str) -> str:
        """Close the newest open note of ``tag`` at the latest message."""
        row = await self.db.fetch_one(
            "SELECT id, from_seq FROM notes WHERE agent_run_id = ? AND tag = ?"
            " AND open = 1 ORDER BY id DESC LIMIT 1",
            (self.aid, tag),
        )
        if row is None:
            return f"no open mark {tag}"
        last = max(row[1], await self.next_seq() - 1)
        await self.db.execute(
            "UPDATE notes SET to_seq = ?, title = ?, body = ?, open = 0 WHERE id = ?",
            (last, title, body, row[0]),
        )
        return f"closed {tag}: note n{row[0]} #{row[1]}-#{last}"

    async def recall(
        self, query, regex, ref, from_seq, to_seq, note, tag, limit
    ) -> str:
        """Dispatch a recall request to the matching query."""
        if query:
            return await self.search(query, regex, max(1, min(int(limit), 30)))
        if ref is not None:
            return await self.read_ref(int(ref))
        if from_seq is not None and to_seq is not None:
            return await self.read_range(int(from_seq), int(to_seq))
        if note:
            return await self.read_note(note)
        if tag:
            return await self.list_tag(tag)
        return "give one of: query, ref, from_seq+to_seq, note, tag"

    async def pin(self, key: str, text: str | None, remove: bool) -> str:
        """Set or remove one of this agent's pins."""
        if not _PIN_KEY.fullmatch(key):
            return f"invalid pin key: {key}"
        if remove:
            await self.db.execute(
                "DELETE FROM pins WHERE scope_id = ? AND key = ?", (self.aid, key)
            )
            return f"removed pin {key}"
        if not text:
            return "text is required unless remove=true"
        await set_pin(self.db, self.aid, key, text[:_MAX_PIN_TEXT], source="agent")
        return f"pinned {key}"

    async def mark(
        self, open_tag, close_tag, from_seq, to_seq, tag, title, note
    ) -> str:
        """Open, close or add a note over a message range."""
        if open_tag:
            first = await self.next_seq()
            await self.add_note(open_tag, first, None, title, note)
            return f"opened {open_tag} at #{first}"
        if close_tag:
            return await self.close_mark(close_tag, title, note)
        if tag and from_seq is not None and to_seq is not None:
            first, last = int(from_seq), int(to_seq)
            if not 0 <= first <= last:
                return "need 0 <= from_seq <= to_seq"
            note_id = await self.add_note(tag, first, last, title, note)
            return f"note n{note_id} #{first}-#{last}"
        return "give open=tag, close=tag, or tag with from_seq and to_seq"


def memory_tools(db: Database, agent_run_id: str) -> list[Tool]:
    """Build ``recall``, ``pin`` and ``mark`` bound to one agent run.

    Args:
        db: Store holding the agent's messages, pins and notes.
        agent_run_id: The agent the tools read and write for.

    Returns:
        The three tools.
    """
    mem = _Memory(db, agent_run_id)

    @tool(name="recall")
    async def recall(
        query: str | None = None,
        regex: bool = False,
        ref: int | None = None,
        from_seq: int | None = None,
        to_seq: int | None = None,
        note: str | None = None,
        tag: str | None = None,
        limit: int = 8,
    ) -> str:
        """Read back your own earlier conversation that was compacted away.

        Give exactly one of: ``query`` (keywords, or a pattern with
        ``regex=True``), ``ref`` (one ``#N`` message in full), ``from_seq`` +
        ``to_seq`` (a ``#N`` range line by line), ``note`` (e.g. ``n3``), or
        ``tag`` (list the notes of a tag).

        Args:
            query: Keywords to search, ranked by relevance.
            regex: Treat ``query`` as a regular expression.
            ref: Message number to read in full.
            from_seq: First message number of a range.
            to_seq: Last message number of a range.
            note: Note id to read in full.
            tag: Tag whose notes to list.
            limit: Most search hits to return (max 30).
        """
        return await mem.recall(query, regex, ref, from_seq, to_seq, note, tag, limit)

    @tool(name="pin")
    async def pin(key: str, text: str | None = None, remove: bool = False) -> str:
        """Keep a standing instruction or fact in every future summary.

        Args:
            key: Short id (letters, digits, ``_.-``, up to 40).
            text: The instruction or fact (up to 500 characters).
            remove: Delete the pin instead of setting it.
        """
        return await mem.pin(key, text, remove)

    @tool(name="mark")
    async def mark(
        open: str | None = None,
        close: str | None = None,
        from_seq: int | None = None,
        to_seq: int | None = None,
        tag: str | None = None,
        title: str = "",
        note: str = "",
    ) -> str:
        """Label a stretch of your work as a note that survives compaction.

        Use ``open=tag`` when starting a piece of work and ``close=tag`` (with
        ``title`` and ``note``) when it is done, or ``from_seq``/``to_seq``
        with ``tag`` to label messages that already happened.

        Args:
            open: Tag of a group to start at the next message.
            close: Tag of the open group to end here.
            from_seq: First message number of a past range.
            to_seq: Last message number of a past range.
            tag: Tag for a past range.
            title: Short title shown in summaries.
            note: Your summary of the range, read via ``recall(note=...)``.
        """
        return await mem.mark(open, close, from_seq, to_seq, tag, title, note)

    return [recall, pin, mark]
