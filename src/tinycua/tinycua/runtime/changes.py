"""Content-addressed record of real workspace changes, with revert.

Example:
    >>> log = ChangeLog(db, data_dir / "blobs")
    >>> ws = Workspace(root, on_change=log.hook(session_id, agent_id))
"""

from __future__ import annotations

import difflib
import time
from pathlib import Path
from typing import Any

from tinycua.store.db import Database
from tinycua.tools.workspace import ChangeHook, digest

_SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__"})
_MAX_FILE = 2_000_000
_MAX_FILES = 5_000
_MAX_DIFF = 20_000


class ChangeError(ValueError):
    """A change cannot be reverted (safe to show)."""


def unified_diff(rel: str, before: bytes | None, after: bytes | None) -> str:
    """Return a unified diff of two versions (empty for binary content)."""
    try:
        old = (before or b"").decode().splitlines(keepends=True)
        new = (after or b"").decode().splitlines(keepends=True)
    except UnicodeDecodeError:
        return ""
    text = "".join(difflib.unified_diff(old, new, f"a/{rel}", f"b/{rel}"))
    return text[:_MAX_DIFF]


class ChangeLog:
    """Store file versions as blobs and list/revert recorded changes."""

    def __init__(self, db: Database, blob_dir: Path) -> None:
        self._db = db
        self.blob_dir = blob_dir

    def _put(self, data: bytes | None) -> str | None:
        if data is None:
            return None
        sha = digest(data)
        path = self.blob_dir / sha[:2] / sha
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return sha

    def blob(self, sha: str | None) -> bytes | None:
        """Return stored content for ``sha`` (``None`` means absent file)."""
        return None if sha is None else (self.blob_dir / sha[:2] / sha).read_bytes()

    async def record(
        self,
        session_id: str,
        agent_run_id: str | None,
        rel: str,
        before: bytes | None,
        after: bytes | None,
    ) -> int:
        """Record one file change.

        Returns:
            The change id.
        """
        return await self._db.execute(
            "INSERT INTO file_changes(session_id, agent_run_id, path, before_sha,"
            " after_sha, diff, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                agent_run_id,
                rel,
                self._put(before),
                self._put(after),
                unified_diff(rel, before, after),
                time.time(),
            ),
        )

    def hook(self, session_id: str, agent_run_id: str | None) -> ChangeHook:
        """Return a ``Workspace.on_change`` callback that records changes."""

        async def on_change(rel: str, before: bytes | None, after: bytes) -> None:
            await self.record(session_id, agent_run_id, rel, before, after)

        return on_change

    def snapshot(self, root: Path) -> dict[str, str]:
        """Hash every tracked file under ``root`` (storing blobs).

        Returns:
            ``{relative path: sha}``; large trees and files are skipped.
        """
        found: dict[str, str] = {}
        for path in _files(root):
            if len(found) >= _MAX_FILES:
                break
            if path.stat().st_size <= _MAX_FILE:
                found[path.relative_to(root).as_posix()] = self._put(path.read_bytes())
        return found

    async def record_snapshot_diff(
        self,
        session_id: str,
        agent_run_id: str | None,
        root: Path,
        before: dict[str, str],
    ) -> int:
        """Record changes between ``before`` and the current tree.

        Returns:
            Number of changed files recorded.
        """
        after = self.snapshot(root)
        changed = sorted(
            p for p in before.keys() | after.keys() if before.get(p) != after.get(p)
        )
        for rel in changed:
            await self.record(
                session_id,
                agent_run_id,
                rel,
                self.blob(before.get(rel)),
                self.blob(after.get(rel)),
            )
        return len(changed)

    async def list(self, session_id: str) -> list[dict[str, Any]]:
        """Return a session's changes, newest first."""
        return await self._db.fetch_all(
            "SELECT * FROM file_changes WHERE session_id = ? ORDER BY id DESC",
            (session_id,),
        )

    async def revert(self, change_id: int, root: Path) -> dict[str, Any]:
        """Restore a file to its version before ``change_id``.

        Raises:
            ChangeError: If unknown, already reverted, or changed since.
        """
        row = await self._db.fetch_one(
            "SELECT * FROM file_changes WHERE id = ?", (change_id,)
        )
        if row is None or row["reverted_at"] is not None:
            raise ChangeError("change not found or already reverted")
        target = root / row["path"]
        current = digest(target.read_bytes()) if target.is_file() else None
        if current != row["after_sha"]:
            raise ChangeError("file changed since; revert newer changes first")
        before = self.blob(row["before_sha"])
        if before is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(before)
        await self._db.execute(
            "UPDATE file_changes SET reverted_at = ? WHERE id = ?",
            (time.time(), change_id),
        )
        return dict(row)


def _files(root: Path):
    for path in sorted(root.iterdir()):
        if path.is_symlink():
            continue
        if path.is_dir():
            if path.name not in _SKIP_DIRS:
                yield from _files(path)
        elif path.is_file():
            yield path
