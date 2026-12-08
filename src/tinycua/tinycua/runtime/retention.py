"""Retention for per-agent data directories (sandboxes, saved outputs).

Each child of a base directory belongs to one agent run. :func:`sweep`
removes children older than a maximum age, then the oldest remaining ones
until the total size fits a byte budget. Active agents are never removed.
:func:`expire_files` removes old plain files (display logs) by age only.
"""

from __future__ import annotations

import logging
import os
import stat
import time
from pathlib import Path

from tinycua.tools.workspace import remove_tree

logger = logging.getLogger(__name__)

DEFAULT_MAX_AGE_DAYS = 7
DEFAULT_MAX_BYTES = 2 * 1024**3


def _usage(path: Path) -> tuple[float, int]:
    """Return (newest mtime, total file bytes) under ``path``, not following links."""
    newest, size = path.lstat().st_mtime, 0
    for dirpath, dirnames, filenames in os.walk(path):
        for name in dirnames + filenames:
            try:
                info = (Path(dirpath) / name).lstat()
            except OSError:
                continue
            newest = max(newest, info.st_mtime)
            if stat.S_ISREG(info.st_mode):
                size += info.st_size
    return newest, size


def sweep(
    base: Path,
    max_age_days: float = DEFAULT_MAX_AGE_DAYS,
    max_bytes: int = DEFAULT_MAX_BYTES,
    active: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Remove expired agent directories, then the oldest over the byte budget.

    Args:
        base: Directory whose children are per-agent directories.
        max_age_days: Remove children not modified for this many days.
        max_bytes: Total size to stay within after expiry.
        active: Child names (agent run ids) that must be kept.

    Returns:
        Names of the removed children.
    """
    if not base.is_dir():
        return []
    cutoff = time.time() - max_age_days * 86_400
    entries = sorted(
        (*_usage(child), child)
        for child in base.iterdir()
        if child.is_dir() and not child.is_symlink() and child.name not in active
    )
    total = sum(size for _mtime, size, _path in entries)
    total += sum(_usage(base / name)[1] for name in active if (base / name).is_dir())
    removed: list[str] = []
    for mtime, size, path in entries:
        if mtime >= cutoff and total <= max_bytes:
            continue
        remove_tree(path)
        total -= size
        removed.append(path.name)
    if removed:
        logger.info("retention swept base=%s removed=%d", base, len(removed))
    return removed


def expire_files(
    base: Path,
    pattern: str,
    max_age_days: float = DEFAULT_MAX_AGE_DAYS,
    keep: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Remove regular files in ``base`` matching ``pattern`` not modified lately.

    Args:
        base: Directory holding the files (not searched recursively).
        pattern: Glob such as ``*.log``.
        max_age_days: Remove files not modified for this many days.
        keep: File stems that must be kept (e.g. sessions with a live display).

    Returns:
        Names of the removed files.
    """
    if not base.is_dir():
        return []
    cutoff = time.time() - max_age_days * 86_400
    removed = []
    for path in sorted(base.glob(pattern)):
        info = path.lstat()
        expired = stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff
        if expired and path.stem not in keep:
            path.unlink()
            removed.append(path.name)
    if removed:
        logger.info("retention expired base=%s removed=%d", base, len(removed))
    return removed
