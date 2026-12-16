"""Attachment files a client uploads for a session (BE-FR-014 to 018, BE-FR-029).

Files live only directly inside ``<workdir>/.tinycua/attachments/``. A message
refers to them by their workdir-relative path; the agent opens them with ``read``.

Example:
    >>> stored = store_attachment(Path("/repo"), "notes.md", b"# hi", None)
    >>> stored["path"]
    '.tinycua/attachments/20261211-142301-notes.md'
"""

from __future__ import annotations

import mimetypes
import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_BYTES = 10 * 1024 * 1024
FOLDER = ".tinycua/attachments"
IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg", "webp", "gif"})
_MAX_NAME = 100
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
_STORED_PATH = re.compile(r"^\.tinycua/attachments/([A-Za-z0-9._-]{1,120})$")


class AttachmentError(Exception):
    """A refused attachment request, with its HTTP status and error code."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _invalid(message: str) -> AttachmentError:
    return AttachmentError(422, "invalid_input", message)


def _unavailable() -> AttachmentError:
    return AttachmentError(
        409, "workdir_unavailable", "The session folder can't store attachments"
    )


def safe_name(name: str) -> str:
    """Return the stored form of an uploaded file name, or raise ``422``.

    Args:
        name: The client's file name: a base name, 1 to 255 characters.

    Returns:
        The name reduced to letters, digits, ``.``, ``-`` and ``_``, at most
        100 characters with its extension kept.

    Raises:
        AttachmentError: The name is empty, too long, has a separator or a
            control character, or is only dots.
    """
    if not name or len(name) > 255:
        raise _invalid("File name must be 1 to 255 characters")
    if "/" in name or "\\" in name:
        raise _invalid("File name must not contain a folder")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise _invalid("File name must not contain control characters")
    if name.strip(".") == "":
        raise _invalid("File name must not be only dots")
    safe = _UNSAFE.sub("_", name)
    if len(safe) > _MAX_NAME:
        stem, dot, ext = safe.rpartition(".")
        ext = ext[:20] if dot and stem else ""
        safe = f"{safe[: _MAX_NAME - len(ext) - 1]}.{ext}" if ext else safe[:_MAX_NAME]
    return safe


def _folder(workdir: Path, *, create: bool) -> Path | None:
    """Resolve the attachments folder, refusing symlinks and non-folders.

    Returns ``None`` when the folder does not exist and ``create`` is false.
    """
    if not workdir.is_dir() or (create and not os.access(workdir, os.W_OK)):
        raise _unavailable()
    root = workdir.resolve()
    current = root
    for part in Path(FOLDER).parts:
        current = current / part
        if create:
            try:
                current.mkdir(exist_ok=True)
            except FileExistsError:
                raise _unavailable() from None
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            return None
        if not stat.S_ISDIR(mode):
            raise _unavailable()
    if current.resolve() != current or not current.is_relative_to(root):
        raise _unavailable()
    return current


def _content_type(name: str, given: str | None) -> str:
    if given:
        return given[:255]
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def store_attachment(
    workdir: Path, name: str, data: bytes, content_type: str | None
) -> dict[str, Any]:
    """Write ``data`` as a new file in the session's attachments folder.

    Args:
        workdir: The session's working folder.
        name: The client's file name, checked with :func:`safe_name`.
        data: The file's bytes, 1 byte to 10 MB.
        content_type: The request's ``Content-Type``, if any.

    Returns:
        ``{path, name, size, content_type, is_image}`` with ``path`` relative to
        the workdir.

    Raises:
        AttachmentError: Bad name or empty body (422), too large (413), or the
            folder can't hold attachments (409).
    """
    safe = safe_name(name)
    if not data:
        raise _invalid("The file is empty")
    if len(data) > MAX_BYTES:
        raise AttachmentError(413, "too_large", "Attachments are limited to 10 MB")
    folder = _folder(workdir, create=True)
    if folder is None:
        raise _unavailable()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    for attempt in range(1000):
        stored = f"{stamp}-{attempt}-{safe}" if attempt else f"{stamp}-{safe}"
        target = folder / stored
        try:
            fd = os.open(target, flags, 0o644)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return {
            "path": f"{FOLDER}/{stored}",
            "name": name,
            "size": len(data),
            "content_type": _content_type(safe, content_type),
            "is_image": safe.rpartition(".")[2].lower() in IMAGE_EXTENSIONS,
        }
    raise AttachmentError(409, "conflict", "Too many attachments with this name")


def delete_attachment(workdir: Path, path: str) -> None:
    """Delete one stored attachment, never anything else.

    Args:
        workdir: The session's working folder.
        path: Exactly a path :func:`store_attachment` returned.

    Raises:
        AttachmentError: The path is not of that form or not a regular file
            (422), the file is gone (404), or the folder is unusable (409).
    """
    match = _STORED_PATH.match(path)
    if match is None or match.group(1).strip(".") == "":
        raise _invalid("Not an attachment path")
    folder = _folder(workdir, create=False)
    gone = AttachmentError(404, "not_found", "attachment not found")
    if folder is None:
        raise gone
    target = folder / match.group(1)
    try:
        mode = target.lstat().st_mode
    except FileNotFoundError:
        raise gone from None
    if not stat.S_ISREG(mode):
        raise _invalid("Not an attachment file")
    try:
        target.unlink()
    except FileNotFoundError:
        raise gone from None
