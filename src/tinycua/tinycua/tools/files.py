"""File tools: read, write, edit, ls, find and grep over the workspace.

Every file access goes through the :class:`tinycua.tools.workspace.Workspace`
API (``rel``, ``exists``, ``read_bytes``, ``write_bytes``, ``listdir``,
``walk``) so sandboxed workspaces see the overlay and the fresh-read rule
is enforced. ``WorkspaceError`` is caught and returned as
``{"error": str(e)}`` so the tool never raises at the tool-call boundary.
"""

from __future__ import annotations

import difflib
import fnmatch
import re
from pathlib import PurePosixPath

from tinycua_sdk import ContentPart, FileAttachment, Tool, tool

from tinycua.tools.workspace import Workspace, WorkspaceError

_MAX_READ_CHARS = 100_000
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_GREP_FILE_BYTES = 2 * 1024 * 1024
_MAX_LS_ENTRIES = 500
_MAX_FIND_ENTRIES = 500
_MAX_GREP_LINES = 300
_DIFF_LIMIT = 4_000
_SKIP_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__"})
_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_BINARY_HEAD = 8 * 1024


def _mime_for(rel: str) -> str | None:
    """Return the image MIME type for a workspace-relative path, if any.

    Args:
        rel: Workspace-relative file path.

    Returns:
        The image MIME type, or ``None`` when the extension is not an image.
    """
    return _IMAGE_MIME.get(PurePosixPath(rel).suffix.lower())


def _render_read_lines(
    lines: list[str], offset: int, limit: int
) -> tuple[str, int, int]:
    """Render a window of lines with 1-based line numbers.

    Args:
        lines: All lines of the file, without trailing newline artifacts.
        offset: First line to render (1-based).
        limit: Maximum number of lines in the window.

    Returns:
        The rendered text (capped at 100,000 chars), the number of lines
        not shown, and the line number to use as the next offset.
    """
    window = lines[offset - 1 : offset - 1 + limit]
    rendered = [f"{offset + i}\t{line}" for i, line in enumerate(window)]
    text = "\n".join(rendered)
    if len(text) > _MAX_READ_CHARS:
        text = text[:_MAX_READ_CHARS]
        shown = text.count("\n") + 1
    else:
        shown = len(window)
    remaining = max(0, len(lines) - (offset - 1 + shown))
    return text, remaining, offset + shown


def _read_image(rel: str, data: bytes, mime: str) -> dict:
    """Build the image content parts for a file read.

    Args:
        rel: Workspace-relative path of the image.
        data: Raw file bytes.
        mime: MIME type for the file attachment.

    Returns:
        The content-part dict, or an error dict when the file is too large.
    """
    if len(data) > _MAX_IMAGE_BYTES:
        return {"error": f"image exceeds 10 MB: {rel}"}
    name = rel.rsplit("/", 1)[-1]
    return {
        "content": [
            ContentPart(type="text", text=f"Image {rel}"),
            ContentPart(type="file", file=FileAttachment.from_bytes(data, mime, name)),
        ],
    }


def _unified_diff(old: str, new: str, rel: str) -> str:
    """Return the unified diff (n=3) between two contents, cut at 4000 chars.

    Args:
        old: Previous content.
        new: New content.
        rel: Workspace-relative path for the diff headers.

    Returns:
        The diff text, cut to 4,000 characters.
    """
    diff = "\n".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=rel,
            tofile=rel,
            n=3,
        )
    )
    return diff[:_DIFF_LIMIT]


def _find_exact_matches(content: str, old_text: str) -> list[tuple[int, int]]:
    """Return all non-overlapping (start, end) spans of ``old_text``.

    Args:
        content: Full file content.
        old_text: Text to find.

    Returns:
        Character spans covering each occurrence.
    """
    matches: list[tuple[int, int]] = []
    start = 0
    while True:
        pos = content.find(old_text, start)
        if pos == -1:
            break
        matches.append((pos, pos + len(old_text)))
        start = pos + 1
    return matches


def _find_tolerant_matches(content: str, old_text: str) -> list[tuple[int, int]]:
    """Find spans whose lines match ``old_text`` after stripping whitespace.

    Each line of ``old_text`` is compared against the stripped version of
    the corresponding content line, so indentation differences are tolerated.

    Args:
        content: Full file content.
        old_text: Text to find.

    Returns:
        Character spans covering the matched original lines.
    """
    content_lines = content.split("\n")
    old_lines = old_text.split("\n")
    count = len(old_lines)
    matches: list[tuple[int, int]] = []
    for i in range(len(content_lines) - count + 1):
        window = content_lines[i : i + count]
        if all(a.strip() == b.strip() for a, b in zip(window, old_lines, strict=False)):
            start = sum(len(line) + 1 for line in content_lines[:i])
            end = sum(len(line) + 1 for line in content_lines[: i + count]) - 1
            matches.append((start, end))
    return matches


def _is_text_file(data: bytes) -> bool:
    """Whether ``data`` is a text file suitable for grep.

    Args:
        data: Raw file bytes.

    Returns:
        True when the file is at most 2 MB and has no NUL byte in the
        first 8 KB.
    """
    return len(data) <= _MAX_GREP_FILE_BYTES and b"\x00" not in data[:_BINARY_HEAD]


def file_tools(ws: Workspace) -> list[Tool]:  # noqa: C901 - nested tool closures
    """Return the file tools bound to ``ws``.

    Args:
        ws: The workspace the tools operate on (possibly sandboxed).

    Returns:
        The ``read``, ``write``, ``edit``, ``ls``, ``find`` and ``grep`` tools.
    """

    @tool(name="read")
    def read(path: str, offset: int = 1, limit: int = 2000) -> str | dict:
        """Read a text file, or view an image file (png, jpg, webp, gif).

        Args:
            path: Workspace-relative path to the file.
            offset: First line to return (1-based).
            limit: Number of lines to return.

        Returns:
            Numbered lines (``N<TAB>line``), image content parts, or an
            error dict. Text is capped at 100,000 chars with a continuation
            hint; images are returned as content parts (max 10 MB); files
            with a NUL byte in the first 8 KB report ``binary file``.
        """
        try:
            rel = ws.rel(path)
            data = ws.read_bytes(path)
        except WorkspaceError as exc:
            return {"error": str(exc)}
        mime = _mime_for(rel)
        if mime is not None:
            return _read_image(rel, data, mime)
        if b"\x00" in data[:_BINARY_HEAD]:
            return {"error": "binary file"}
        try:
            offset = max(1, int(offset))
            limit = max(1, int(limit))
        except (TypeError, ValueError):
            return {"error": "offset and limit must be integers"}
        lines = data.decode("utf-8", errors="replace").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        if not lines:
            return ""
        text, remaining, next_offset = _render_read_lines(lines, offset, limit)
        if offset > len(lines):
            return {
                "error": f"offset {offset} exceeds file length ({len(lines)} lines)"
            }
        if remaining > 0:
            text += f"\n[... {remaining} more lines; use offset={next_offset}]"
        return text

    @tool(name="write")
    async def write(path: str, content: str) -> dict:
        """Write a file, creating it or replacing it after a prior read.

        Args:
            path: Workspace-relative path to the file.
            content: New file content.

        Returns:
            Dict with the written path, whether the file was created, the
            unified diff, or an error (an existing file needs a prior read).
            In a sandbox it also carries a ``sandbox`` note.
        """
        try:
            rel = ws.rel(path)
            old = ws.peek_bytes(rel) if ws.exists(rel) else None
            await ws.write_bytes(rel, content.encode("utf-8"))
        except WorkspaceError as exc:
            return {"path": path, "error": str(exc)}
        old_text = (old or b"").decode("utf-8", errors="replace")
        return ws.mark(
            {
                "path": rel,
                "created": old is None,
                "diff": _unified_diff(old_text, content, rel),
            }
        )

    @tool(name="edit")
    async def edit(
        path: str, old_text: str, new_text: str, replace_all: bool = False
    ) -> dict:
        """Replace text in a file with exact or whitespace-tolerant matching.

        The file is read through the workspace (recording the fresh read),
        so no separate read call is needed before editing.

        Args:
            path: Workspace-relative path to the file.
            old_text: Text to find.
            new_text: Text to replace it with.
            replace_all: Replace every match instead of requiring one.

        Returns:
            Dict with the path, the number of replacements and the diff,
            or an error (``old_text not found``, or the match count when
            multiple matches exist without ``replace_all``). In a sandbox a
            successful edit also carries a ``sandbox`` note.
        """
        try:
            rel = ws.rel(path)
            data = ws.read_bytes(path)
        except WorkspaceError as exc:
            return {"path": path, "replacements": 0, "diff": "", "error": str(exc)}
        if not old_text:
            return {"path": rel, "error": "old_text must not be empty"}
        content = data.decode("utf-8", errors="replace")
        matches = _find_exact_matches(content, old_text)
        if not matches:
            matches = _find_tolerant_matches(content, old_text)
        if not matches:
            return {
                "path": rel,
                "replacements": 0,
                "diff": "",
                "error": "old_text not found",
            }
        if len(matches) > 1 and not replace_all:
            return {
                "path": rel,
                "replacements": 0,
                "diff": "",
                "error": (
                    f"old_text matched {len(matches)} times; "
                    "set replace_all=True or narrow old_text"
                ),
            }
        new_content = content
        for start, end in reversed(matches):
            new_content = new_content[:start] + new_text + new_content[end:]
        try:
            await ws.write_bytes(rel, new_content.encode("utf-8"))
        except WorkspaceError as exc:
            return {
                "path": rel,
                "replacements": len(matches),
                "diff": "",
                "error": str(exc),
            }
        return ws.mark(
            {
                "path": rel,
                "replacements": len(matches),
                "diff": _unified_diff(content, new_content, rel),
            }
        )

    @tool(name="ls")
    def ls(path: str = ".") -> str:
        """List directory entries, with directories suffixed by a slash.

        Args:
            path: Directory to list.

        Returns:
            One entry per line (up to 500 entries), or an error dict.
        """
        try:
            entries = ws.listdir(path)
        except WorkspaceError as exc:
            return {"error": str(exc)}
        lines = [
            f"{name}/" if is_dir else name for name, is_dir in entries[:_MAX_LS_ENTRIES]
        ]
        return "\n".join(lines)

    @tool(name="find")
    def find(pattern: str, path: str = ".") -> str:
        """Find files whose relative path or basename matches a glob pattern.

        Args:
            pattern: Glob pattern (e.g. ``*.py``).
            path: Directory to search under.

        Returns:
            Matching relative paths, one per line (up to 500 entries), or an
            error dict.
        """
        try:
            matches: list[str] = []
            for rel in ws.walk(path, skip=_SKIP_DIRS):
                base = rel.rsplit("/", 1)[-1]
                if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(base, pattern):
                    matches.append(rel)
                    if len(matches) >= _MAX_FIND_ENTRIES:
                        break
            return "\n".join(matches)
        except WorkspaceError as exc:
            return {"error": str(exc)}

    @tool(name="grep")
    def grep(
        pattern: str,
        path: str = ".",
        glob: str = "",
        ignore_case: bool = False,
        limit: int = 200,
    ) -> str:
        """Search file contents with a Python regex over text files.

        Args:
            pattern: Regular expression to search for.
            path: Directory to search under.
            glob: Optional glob filter for file names.
            ignore_case: Match case-insensitively.
            limit: Maximum number of matching lines to return.

        Returns:
            Lines of ``rel:lineno:line`` (line cut to 300 chars) or
            ``no matches``; an error dict when the regex is invalid or a
            file read fails.
        """
        flags = re.IGNORECASE if ignore_case else 0
        try:
            regex = re.compile(pattern, flags)
        except re.error as exc:
            return {"error": f"invalid regex: {exc}"}
        matches: list[str] = []
        try:
            for rel in ws.walk(path, skip=_SKIP_DIRS):
                base = rel.rsplit("/", 1)[-1]
                if glob and not (
                    fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(base, glob)
                ):
                    continue
                data = ws.peek_bytes(rel)
                if not _is_text_file(data):
                    continue
                text = data.decode("utf-8", errors="replace")
                for lineno, line in enumerate(text.split("\n"), 1):
                    if regex.search(line):
                        matches.append(f"{rel}:{lineno}:{line[:_MAX_GREP_LINES]}")
                        if len(matches) >= limit:
                            break
                if len(matches) >= limit:
                    break
        except WorkspaceError as exc:
            return {"error": str(exc)}
        return "\n".join(matches) if matches else "no matches"

    return [read, write, edit, ls, find, grep]
