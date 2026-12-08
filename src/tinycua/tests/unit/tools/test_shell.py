import asyncio
import time

import pytest

from tinycua.tools.shell import run_command
from tinycua.tools.workspace import Workspace


async def test_runs_in_workspace_and_reports_exit_code(tmp_path):
    """Condition: command fails after printing cwd. Expected: output and exit code."""
    result = await run_command(Workspace(tmp_path), "pwd; exit 3")
    assert result["exit_code"] == 3
    assert str(tmp_path) in result["output"]


async def test_timeout_kills_process_group(tmp_path):
    """Condition: sleep longer than timeout. Expected: timed_out promptly."""
    started = time.monotonic()
    result = await run_command(Workspace(tmp_path), "sleep 30 & sleep 30", timeout=1)
    assert result["timed_out"] is True
    assert time.monotonic() - started < 5


async def test_blocked_command_refused(tmp_path):
    """Condition: destructive command. Expected: blocked error, not run."""
    assert "blocked" in (await run_command(Workspace(tmp_path), "sudo ls"))["error"]


async def test_cancel_kills_running_command(tmp_path):
    """Condition: task cancelled mid-command. Expected: CancelledError, no hang."""
    task = asyncio.ensure_future(run_command(Workspace(tmp_path), "sleep 30"))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_sandboxed_command_cannot_change_workspace(tmp_path):
    """Condition: sandboxed edits, delete, home write. Expected: only upper changes.

    The merged workspace view sees the deletion as a whiteout.
    """
    root = tmp_path / "w"
    root.mkdir()
    (root / "keep.txt").write_text("orig")
    (root / "gone.txt").write_text("x")
    ws = Workspace(root, upper=tmp_path / "sb" / "upper")
    result = await run_command(
        ws, "echo new > keep.txt; echo n > made.txt; rm gone.txt; touch ~/escape-probe"
    )
    assert (root / "keep.txt").read_text() == "orig"
    assert (root / "gone.txt").exists()
    assert not (root / "made.txt").exists()
    assert "Read-only" in result["output"]
    assert ws.read_bytes("keep.txt") == b"new\n"
    assert not ws.exists("gone.txt")
    assert ws.sandbox_changes() == {
        "changed": ["keep.txt", "made.txt"],
        "deleted": ["gone.txt"],
    }
