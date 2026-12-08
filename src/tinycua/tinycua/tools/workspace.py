"""Workspace path confinement with an optional copy-on-write sandbox view.

A real workspace reads and writes the session directory. A sandboxed one
reads through ``upper`` (sandbox changes) onto ``root`` and writes only to
``upper``, matching the bwrap overlay that sandboxed shell commands use
(a character device in ``upper`` is an overlay whiteout: a deleted file).

Example:
    >>> ws = Workspace(Path("/w"), upper=Path("/data/sandboxes/a1/upper"))
    >>> ws.write_path("notes.md").write_text("hi")  # lands in upper
"""

from __future__ import annotations

import hashlib
import shutil
import stat
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ChangeHook = Callable[[str, bytes | None, bytes], Awaitable[None]]


SANDBOX_NOTE = (
    "changed in your private sandbox copy only; the user's files did not change"
)


class WorkspaceError(ValueError):
    """A path or file operation the agent may not perform (safe to show)."""


def digest(data: bytes) -> str:
    """Return the sha256 hex digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


@dataclass
class Workspace:
    """Files an agent may see and change.

    Attributes:
        root: Absolute session working directory.
        upper: Sandbox upper directory, or ``None`` for real writes.
        on_change: Awaited after every real write with (rel, before, after).
        reads: Digest of each file's content when this agent last read it.
    """

    root: Path
    upper: Path | None = None
    on_change: ChangeHook | None = None
    reads: dict[str, str] = field(default_factory=dict)

    @property
    def sandboxed(self) -> bool:
        """Whether writes go to a sandbox instead of the workspace."""
        return self.upper is not None

    def mark(self, result: dict) -> dict:
        """Tell the agent when a change only reached its private sandbox.

        Args:
            result: A successful write, edit or command result.

        Returns:
            ``result``, with a ``sandbox`` note when the workspace is sandboxed.
        """
        if self.sandboxed:
            result["sandbox"] = SANDBOX_NOTE
        return result

    def rel(self, path: str) -> str:
        """Normalize ``path`` to a workspace-relative POSIX path.

        Raises:
            WorkspaceError: If the path leaves the workspace.
        """
        candidate = Path(path).expanduser()
        if candidate.is_absolute():
            try:
                candidate = candidate.relative_to(self.root)
            except ValueError as exc:
                raise WorkspaceError(f"path is outside the workspace: {path}") from exc
        parts = PurePosixPath(candidate.as_posix()).parts
        if ".." in parts:
            raise WorkspaceError(f"path is outside the workspace: {path}")
        rel = PurePosixPath(*parts).as_posix() if parts else "."
        real = (self.root / rel).resolve()
        if real != self.root.resolve() and self.root.resolve() not in real.parents:
            raise WorkspaceError(f"path is outside the workspace: {path}")
        return rel

    def _layer(self, rel: str) -> Path | None:
        if self.upper is not None:
            top = self.upper / rel
            if _whiteout(top):
                return None
            if top.exists():
                return top
            if any(_whiteout(self.upper / p) for p in _ancestors(rel)):
                return None
        bottom = self.root / rel
        return bottom if bottom.exists() else None

    def exists(self, path: str) -> bool:
        """Whether ``path`` exists in this view."""
        return self._layer(self.rel(path)) is not None

    def is_dir(self, path: str) -> bool:
        """Whether ``path`` is a directory in this view."""
        found = self._layer(self.rel(path))
        return found is not None and found.is_dir()

    def read_bytes(self, path: str) -> bytes:
        """Read a file and remember its digest for the fresh-read rule.

        Raises:
            WorkspaceError: If it is missing or a directory.
        """
        data = self.peek_bytes(path)
        self.reads[self.rel(path)] = digest(data)
        return data

    def peek_bytes(self, path: str) -> bytes:
        """Read a file without counting it as read (search, diffs).

        Raises:
            WorkspaceError: If it is missing or a directory.
        """
        rel = self.rel(path)
        found = self._layer(rel)
        if found is None or not found.is_file():
            raise WorkspaceError(f"file not found: {rel}")
        return found.read_bytes()

    async def write_bytes(
        self, path: str, data: bytes, *, create_only: bool = False
    ) -> str:
        """Write a file, enforcing the fresh-read rule for existing files.

        Args:
            path: Target path.
            data: New content.
            create_only: Refuse if the file already exists.

        Returns:
            The workspace-relative path written.

        Raises:
            WorkspaceError: On a missing parent, an unread or changed file,
                or ``create_only`` with an existing file.
        """
        rel = self.rel(path)
        found = self._layer(rel)
        before = found.read_bytes() if found is not None and found.is_file() else None
        if found is not None and found.is_dir():
            raise WorkspaceError(f"is a directory: {rel}")
        if before is not None and create_only:
            raise WorkspaceError(
                f"file exists: {rel}; read it, then edit or replace it"
            )
        if before is not None and self.reads.get(rel) != digest(before):
            raise WorkspaceError(
                f"read {rel} first (it is unread or changed since you read it)"
            )
        parent = PurePosixPath(rel).parent.as_posix()
        if not self.is_dir(parent):
            raise WorkspaceError(f"parent directory does not exist: {parent}")
        target = (self.upper or self.root) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_char_device():
            target.unlink()
        target.write_bytes(data)
        self.reads[rel] = digest(data)
        if self.on_change is not None and not self.sandboxed:
            await self.on_change(rel, before, data)
        return rel

    def listdir(self, path: str = ".") -> list[tuple[str, bool]]:
        """Return ``(name, is_dir)`` entries of a directory, sorted.

        Raises:
            WorkspaceError: If it is not a directory.
        """
        rel = self.rel(path)
        if not self.is_dir(rel):
            raise WorkspaceError(f"not a directory: {rel}")
        names: set[str] = set()
        for base in (self.root, self.upper):
            directory = base / rel if base is not None else None
            if directory is not None and directory.is_dir():
                names.update(p.name for p in directory.iterdir())
        entries = []
        for name in sorted(names):
            child = name if rel == "." else f"{rel}/{name}"
            found = self._layer(child)
            if found is not None:
                entries.append((name, found.is_dir()))
        return entries

    def walk(
        self, path: str = ".", skip: frozenset[str] = frozenset()
    ) -> Iterator[str]:
        """Yield relative paths of all files below ``path`` in this view.

        Args:
            path: Directory to start from.
            skip: Directory names not descended into (e.g. ``.git``).
        """
        rel = self.rel(path)
        for name, is_dir in self.listdir(rel):
            child = name if rel == "." else f"{rel}/{name}"
            if is_dir:
                if name not in skip:
                    yield from self.walk(child, skip)
            else:
                yield child

    def sandbox_changes(self) -> dict[str, list[str]]:
        """Summarize sandbox writes: ``{"changed": [...], "deleted": [...]}``."""
        changes: dict[str, list[str]] = {"changed": [], "deleted": []}
        if self.upper is None or not self.upper.is_dir():
            return changes
        for item in sorted(self.upper.rglob("*")):
            rel = item.relative_to(self.upper).as_posix()
            if _whiteout(item):
                changes["deleted"].append(rel)
            elif item.is_file():
                changes["changed"].append(rel)
        return changes


def remove_tree(path: Path) -> None:
    """Delete ``path`` recursively, including dirs a sandbox overlay left unreadable."""

    def fix(func, failed: str, _exc: BaseException) -> None:
        target = Path(failed)
        target.parent.chmod(target.parent.stat().st_mode | stat.S_IRWXU)
        if target.is_dir() and not target.is_symlink():
            target.chmod(stat.S_IRWXU)
            shutil.rmtree(target, onexc=fix)
        else:
            func(failed)

    shutil.rmtree(path, onexc=fix)


def _whiteout(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return False
    return stat.S_ISCHR(mode)


def _ancestors(rel: str) -> list[str]:
    parts = PurePosixPath(rel).parts
    return [PurePosixPath(*parts[:i]).as_posix() for i in range(1, len(parts))]
