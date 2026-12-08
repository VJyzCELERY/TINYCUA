"""Deterministic (no-LLM) context compaction in the style of VCC.

When an agent's context passes ``threshold`` of its model window, older
messages are replaced by one structured summary (pinned context, goal, files,
outstanding errors, recent requests, status, notes, and a ``#N`` one-line
transcript). The newest messages stay verbatim. Raw messages are never
deleted: ``recall`` reads them back from the store.

Example:
    >>> host.view_builder = Compactor(db, max_context=lookup).view
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from tinycua.store.db import Database

_IMAGE_TOKENS = 800
_MAX_TRANSCRIPT_LINES = 120
_PREAMBLE = (
    "<tinycua-summary>\nEarlier turns of this conversation were compacted. "
    "Continue the work from where it stopped; do not recap. Use the recall tool "
    "(query, ref=#N, or a #N range) only when a needed detail is missing.\n"
)


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """Estimate tokens at ~4 characters per token (images count fixed)."""
    total = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, list):
            total += sum(
                _IMAGE_TOKENS
                if not isinstance(p, dict) or p.get("type") == "file"
                else len(str(p.get("text", ""))) // 4
                for p in content
            )
        else:
            total += len(str(content or "")) // 4
        total += len(json.dumps(message.get("tool_calls") or "")) // 4 + 4
    return total


class Compactor:
    """Build the LLM view of an agent's history, compacting when too large."""

    def __init__(
        self,
        db: Database,
        max_context: Callable[[str], int],
        threshold: float = 0.6,
        keep_ratio: float = 0.3,
    ) -> None:
        self._db = db
        self._max_context = max_context
        self.threshold = threshold
        self.keep_ratio = keep_ratio

    async def view(self, agent_run_id: str, messages: list[dict]) -> list[dict]:
        """Return ``[system, summary?, *tail]`` within the context budget.

        Args:
            agent_run_id: Agent whose history this is.
            messages: System message followed by the full history.

        Returns:
            The message list to send to the model.
        """
        system, history = messages[0], messages[1:]
        limit = self._max_context(agent_run_id)
        last = await self._db.fetch_one(
            "SELECT upto_seq, summary_json FROM compactions WHERE agent_run_id = ?"
            " ORDER BY id DESC LIMIT 1",
            (agent_run_id,),
        )
        start, summary = (last[0] + 1, json.loads(last[1])) if last else (0, None)
        current = [system, *([summary] if summary else []), *history[start:]]
        if estimate_tokens(current) <= self.threshold * limit:
            return current
        cut = _cut_index(history, start, int(self.keep_ratio * limit))
        if cut <= start:
            return current
        summary = await self._fitted_summary(agent_run_id, history, cut, limit, system)
        await self._db.execute(
            "INSERT INTO compactions(agent_run_id, upto_seq, summary_json, created_at)"
            " VALUES (?, ?, ?, ?)",
            (agent_run_id, cut - 1, json.dumps(summary), time.time()),
        )
        return [system, summary, *history[cut:]]

    async def _fitted_summary(
        self, agent_run_id: str, history: list[dict], cut: int, limit: int, system: dict
    ) -> dict:
        """Build the summary, halving transcript lines until the view fits."""
        lines = _MAX_TRANSCRIPT_LINES
        while True:
            text = await self._summary(agent_run_id, history[:cut], lines)
            summary = {"role": "user", "content": text}
            view = [system, summary, *history[cut:]]
            if lines == 0 or estimate_tokens(view) <= self.threshold * limit:
                return summary
            lines //= 2

    async def pin(self, scope_id: str, key: str, text: str, *, source: str) -> None:
        """Set a standing instruction shown in every summary for ``scope_id``."""
        await self._db.execute(
            "INSERT INTO pins(scope_id, key, text, source, created_at)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(scope_id, key)"
            " DO UPDATE SET text = excluded.text, source = excluded.source",
            (scope_id, key, text, source, time.time()),
        )

    async def _summary(
        self, agent_run_id: str, compacted: list[dict], transcript_lines: int
    ) -> str:
        pins = await self._db.fetch_all(
            "SELECT key, text FROM pins WHERE scope_id IN (?, (SELECT session_id"
            " FROM agent_runs WHERE id = ?)) ORDER BY key",
            (agent_run_id, agent_run_id),
        )
        notes = await self._db.fetch_all(
            "SELECT id, tag, from_seq, to_seq, title FROM notes WHERE agent_run_id = ?"
            " ORDER BY id",
            (agent_run_id,),
        )
        sections = [
            ("Pinned context", [f"- {p['key']}: {p['text']}" for p in pins]),
            ("Goal", [_clip(_text(_first_user(compacted)), 600)]),
            ("Files", _files(compacted)),
            ("Outstanding", _errors(compacted)),
            (
                "Recent requests",
                [
                    f"- {_clip(_text(m), 200)}"
                    for m in [m for m in compacted if m.get("role") == "user"][-5:]
                ],
            ),
            ("Status", [_clip(_last_assistant(compacted), 300)]),
            (
                "Notes",
                [
                    f"- note n{n['id']} [{n['tag']}] #{n['from_seq']}-#{n['to_seq']}"
                    f" {n['title']}"
                    for n in notes
                ],
            ),
            ("Transcript", _transcript(compacted, transcript_lines)),
        ]
        body = "\n".join(
            f"## {title}\n" + "\n".join(lines)
            for title, lines in sections
            if any(lines)
        )
        return f"{_PREAMBLE}\n{body}\n</tinycua-summary>"


def _cut_index(history: list[dict], start: int, keep_tokens: int) -> int:
    """Index of the first kept message: before a user/assistant message."""
    kept = 0
    cut = len(history)
    for index in range(len(history) - 1, start - 1, -1):
        kept += estimate_tokens([history[index]])
        if kept > keep_tokens:
            break
        if history[index].get("role") in ("user", "assistant"):
            cut = index
    return cut


def _text(message: dict | None) -> str:
    if not message:
        return ""
    content = message.get("content")
    if isinstance(content, list):
        return " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return str(content or "")


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _first_user(messages: list[dict]) -> dict | None:
    return next((m for m in messages if m.get("role") == "user"), None)


def _last_assistant(messages: list[dict]) -> str:
    return next(
        (
            _text(m)
            for m in reversed(messages)
            if m.get("role") == "assistant" and _text(m)
        ),
        "",
    )


def _calls(message: dict) -> list[tuple[str, dict]]:
    found = []
    for call in message.get("tool_calls") or []:
        function = call.get("function", {})
        try:
            args = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        found.append(
            (function.get("name", "?"), args if isinstance(args, dict) else {})
        )
    return found


def _files(messages: list[dict]) -> list[str]:
    by_tool: dict[str, list[str]] = {}
    for message in messages:
        for name, args in _calls(message):
            path = args.get("path")
            if isinstance(path, str) and path not in by_tool.setdefault(name, []):
                by_tool[name].append(path)
    return [
        f"- {name}: {', '.join(paths[-20:])}"
        for name, paths in by_tool.items()
        if paths
    ]


def _errors(messages: list[dict]) -> list[str]:
    names: dict[str, str] = {}
    lines = []
    for message in messages:
        for call in message.get("tool_calls") or []:
            names[call.get("id", "")] = call.get("function", {}).get("name", "?")
        text = _text(message)
        if message.get("role") == "tool_result" and '"error"' in text:
            name = names.get(message.get("call_id", ""), "tool")
            lines.append(f"- [ERROR] {name}: {_clip(text, 150)}")
    return lines[-10:]


def _transcript(messages: list[dict], limit: int) -> list[str]:
    lines = []
    for seq, message in enumerate(messages):
        calls = ", ".join(
            f"{n}({_clip(json.dumps(a), 60)})" for n, a in _calls(message)
        )
        width = 60 if message.get("role") == "tool_result" else 120
        body = f"→ {calls}" if calls else _clip(_text(message), width)
        lines.append(f"#{seq} {message.get('role', '?')}: {body}")
    if len(lines) > limit:
        omitted = len(lines) - limit
        lines = [
            f"(#0-#{omitted - 1} omitted; use recall)",
            *(lines[-limit:] if limit else []),
        ]
    return lines
