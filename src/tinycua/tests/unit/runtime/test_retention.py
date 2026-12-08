"""Tests for per-agent directory retention (tinycua/runtime/retention.py)."""

import os
import shutil
import time

import pytest

from tinycua.runtime.retention import expire_files, sweep
from tinycua.tools.shell import run_command
from tinycua.tools.workspace import Workspace

DAY = 86_400


def _agent_dir(base, name, size, age_days):
    """Create base/name holding ``size`` bytes, last modified ``age_days`` ago."""
    path = base / name
    path.mkdir(parents=True)
    (path / "f.bin").write_bytes(b"x" * size)
    stamp = time.time() - age_days * DAY
    for item in (path / "f.bin", path):
        os.utime(item, (stamp, stamp))
    return path


def test_sweep_removes_expired_then_oldest_over_budget(tmp_path):
    """Condition: one dir past max age, three recent dirs over the byte budget.
    Expected: expired removed, then oldest recent until under budget."""
    base = tmp_path / "sandboxes"
    _agent_dir(base, "expired", 10, 9)
    _agent_dir(base, "old", 100, 3)
    _agent_dir(base, "mid", 100, 2)
    _agent_dir(base, "new", 100, 1)
    removed = sweep(base, max_age_days=7, max_bytes=250)
    assert sorted(removed) == ["expired", "old"]
    assert sorted(p.name for p in base.iterdir()) == ["mid", "new"]


def test_sweep_never_removes_active_agents(tmp_path):
    """Condition: expired and oversized dir belongs to an active agent.
    Expected: kept; nothing else to remove."""
    base = tmp_path / "sandboxes"
    _agent_dir(base, "running", 500, 30)
    assert sweep(base, max_age_days=7, max_bytes=10, active={"running"}) == []
    assert (base / "running").is_dir()


def test_sweep_missing_base_is_noop(tmp_path):
    """Condition: base directory does not exist. Expected: empty result."""
    assert sweep(tmp_path / "none", max_age_days=7, max_bytes=1) == []


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bubblewrap")
async def test_sweep_removes_dir_left_by_real_overlay(tmp_path):
    """Condition: sandbox dir used by a real bwrap overlay (work dir perms).
    Expected: removed without error."""
    root = tmp_path / "w"
    root.mkdir()
    base = tmp_path / "sandboxes"
    ws = Workspace(root, upper=base / "a1" / "upper")
    assert (await run_command(ws, "echo hi > f; rm -f nothing"))["exit_code"] == 0
    assert sweep(base, max_age_days=0, max_bytes=0) == ["a1"]
    assert not (base / "a1").exists()


def test_expire_files_removes_old_logs_except_kept(tmp_path):
    """Condition: old and recent display logs; one old log's display is live.

    Expected: only the old log without a live display is removed; folders
    and non-matching files are left alone.
    """
    base = tmp_path / "displays"
    base.mkdir()
    old = time.time() - 9 * DAY
    for name in ("gone.log", "live.log", "fresh.log", "keep.txt"):
        (base / name).write_text("x")
    (base / "sub").mkdir()
    for name in ("gone.log", "live.log", "keep.txt", "sub"):
        os.utime(base / name, (old, old))

    removed = expire_files(base, "*.log", max_age_days=7, keep={"live"})

    assert removed == ["gone.log"]
    assert sorted(p.name for p in base.iterdir()) == [
        "fresh.log",
        "keep.txt",
        "live.log",
        "sub",
    ]
    assert expire_files(tmp_path / "missing", "*.log", max_age_days=7) == []
