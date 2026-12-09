import asyncio
import shutil
import time
from pathlib import Path

import pytest

from tinycua.tools import shell
from tinycua.tools.shell import SANDBOX_HOME, probe_sandbox, run_command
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

    The merged workspace view sees the deletion as a whiteout, and the result
    says that only a private copy changed.
    """
    root = tmp_path / "w"
    root.mkdir()
    (root / "keep.txt").write_text("orig")
    (root / "gone.txt").write_text("x")
    ws = Workspace(root, upper=tmp_path / "sb" / "upper")
    result = await run_command(
        ws,
        "echo new > keep.txt; echo n > made.txt; rm gone.txt; "
        f"touch {Path.home()}/escape-probe",
    )
    assert (root / "keep.txt").read_text() == "orig"
    assert (root / "gone.txt").exists()
    assert not (root / "made.txt").exists()
    assert "Read-only" in result["output"]
    assert "user's files did not change" in result["sandbox"]
    assert ws.read_bytes("keep.txt") == b"new\n"
    assert not ws.exists("gone.txt")
    assert ws.sandbox_changes() == {
        "changed": ["keep.txt", "made.txt"],
        "deleted": ["gone.txt"],
    }


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bubblewrap")
async def test_probe_sandbox_passes_when_overlay_works(tmp_path):
    """Condition: bwrap with overlay support. Expected: None, scratch removed."""
    assert await probe_sandbox(tmp_path / "probe") is None
    assert not (tmp_path / "probe").exists()


async def test_probe_sandbox_reports_missing_bwrap(tmp_path, monkeypatch):
    """Condition: bwrap not on PATH. Expected: readable reason."""
    monkeypatch.setattr(shell.shutil, "which", lambda _name: None)
    assert "bubblewrap" in await probe_sandbox(tmp_path / "probe")


async def test_command_env_keeps_only_allowlisted_variables(tmp_path, monkeypatch):
    """Condition: the server's env holds a secret and normal shell variables.
    Expected: the agent command sees PATH and LANG but not the secret."""
    monkeypatch.setenv("TINYCUA_TEST_SECRET", "s3cret")
    monkeypatch.setenv("LANG", "C.UTF-8")
    result = await run_command(Workspace(tmp_path), "env")
    assert "s3cret" not in result["output"]
    assert "LANG=C.UTF-8" in result["output"]
    assert "PATH=" in result["output"]


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bubblewrap")
async def test_sandboxed_command_gets_a_private_writable_home(tmp_path):
    """Condition: a sandboxed command writes to $HOME and its XDG cache dir.
    Expected: both writes succeed inside the sandbox's /tmp, not the real home."""
    root = tmp_path / "w"
    root.mkdir()
    ws = Workspace(root, upper=tmp_path / "sb" / "upper")
    result = await run_command(
        ws, 'touch "$HOME/probe" && mkdir -p "$XDG_CACHE_HOME/x" && echo "$HOME"'
    )
    assert result["exit_code"] == 0, result["output"]
    assert result["output"].strip() == SANDBOX_HOME
