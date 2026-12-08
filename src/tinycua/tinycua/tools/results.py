"""Spilled tool output: full text kept on disk, paged back on request.

Tools that clip large output (``bash``) save the full text in the agent's
:class:`OutputStore` and return a handle; ``read_output`` pages through it.
Each agent gets its own store directory, so handles are not shared.
"""

from __future__ import annotations

import re
import secrets
from pathlib import Path

from tinycua_sdk import Tool, tool

_HANDLE = re.compile(r"out-[0-9a-f]{32}")
MAX_PAGE = 20_000


class OutputStore:
    """Directory of saved outputs for one agent run.

    Args:
        root: Directory for this agent's outputs; created on first save.
    """

    def __init__(self, root: Path) -> None:
        self.root = root

    def save(self, text: str) -> str:
        """Save ``text`` and return its handle."""
        self.root.mkdir(parents=True, exist_ok=True)
        handle = f"out-{secrets.token_hex(16)}"
        (self.root / f"{handle}.txt").write_text(text, encoding="utf-8")
        return handle

    def load(self, handle: str) -> str | None:
        """Return the saved text, or ``None`` for an unknown or malformed handle."""
        if not _HANDLE.fullmatch(handle):
            return None
        path = self.root / f"{handle}.txt"
        return path.read_text(encoding="utf-8") if path.is_file() else None


def read_output_tool(store: OutputStore) -> Tool:
    """Return the ``read_output`` tool bound to ``store``."""

    @tool(name="read_output")
    async def read_output(handle: str, offset: int = 0, limit: int = MAX_PAGE) -> dict:
        """Read a page of a full tool output that was clipped earlier.

        Args:
            handle: The ``full_output`` handle from the clipped result.
            offset: Zero-based character offset.
            limit: Maximum characters to return (max 20000).

        Returns:
            ``content``, ``total_chars`` and ``next_offset`` (``None`` at the
            end), or ``{"error": ...}``.
        """
        text = store.load(handle)
        if text is None:
            return {"error": f"unknown output handle: {handle}"}
        start = max(0, int(offset))
        end = start + max(1, min(int(limit), MAX_PAGE))
        return {
            "content": text[start:end],
            "total_chars": len(text),
            "next_offset": end if end < len(text) else None,
        }

    return read_output
