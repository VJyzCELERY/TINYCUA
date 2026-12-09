"""Tests for the background process tools (tools/process.py)."""

import asyncio
import os
import shutil
import socket

import pytest

from tinycua.tools.process import MAX_PROCESSES, AgentProcesses
from tinycua.tools.shell import run_command
from tinycua.tools.workspace import Workspace

needs_bwrap = pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bwrap")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    with open(f"/proc/{pid}/stat") as f:  # noqa: PTH123
        return f.read().split()[2] != "Z"


@pytest.fixture
def procs(tmp_path):
    root = tmp_path / "w"
    root.mkdir()
    return AgentProcesses(Workspace(root), tmp_path / "logs", agent_id="agent-t1")


async def test_start_output_stop_lifecycle(procs):
    """Condition: start a command that prints then sleeps; read; stop.
    Expected: output has the line, list shows it running, stop ends it."""
    started = await procs.start("echo ready; sleep 30")
    await asyncio.sleep(0.3)
    out = procs.output(started["id"])
    assert "ready" in out["output"]
    assert out["running"] is True
    assert [p["id"] for p in procs.list()["processes"]] == [started["id"]]
    assert (await procs.stop(started["id"]))["running"] is False
    assert not _alive(started["pid"])


async def test_start_waits_for_port(procs):
    """Condition: start a server with wait_port. Expected: it listens on return."""
    port = _free_port()
    result = await procs.start(f"python3 -m http.server {port}", wait_port=port)
    assert result["listening"] is True
    with socket.create_connection(("127.0.0.1", port), timeout=2):
        pass
    await procs.close()


async def test_start_refuses_more_than_the_cap(procs):
    """Condition: start one more process than allowed. Expected: an error."""
    for _ in range(MAX_PROCESSES):
        await procs.start("sleep 30")
    assert "at most" in (await procs.start("sleep 30"))["error"]
    await procs.close()


async def test_close_kills_processes_that_escaped_with_setsid(procs):
    """Condition: a tagged bash command detaches a process with setsid.
    Expected: close() kills it, although it left the command's process group."""
    result = await run_command(
        procs.ws,
        "setsid sleep 300 > /dev/null 2>&1 & echo $!",
        env=await procs.env(),
    )
    pid = int(result["output"].strip())
    assert _alive(pid)
    await procs.close()
    await asyncio.sleep(0.2)
    assert not _alive(pid)


@needs_bwrap
async def test_sandboxed_process_outlives_the_call_and_serves(tmp_path):
    """Condition: a sandboxed agent starts a server over its overlay.
    Expected: it keeps running after start returns and serves the sandbox view."""
    root = tmp_path / "w"
    root.mkdir()
    ws = Workspace(root, upper=tmp_path / "sb" / "upper")
    await ws.write_bytes("page.txt", b"from sandbox")
    procs = AgentProcesses(ws, tmp_path / "logs", agent_id="agent-t2")
    port = _free_port()
    result = await procs.start(f"python3 -m http.server {port}", wait_port=port)
    assert result["listening"] is True, procs.output(result["id"])
    check = await run_command(Workspace(root), f"curl -s localhost:{port}/page.txt")
    assert check["output"] == "from sandbox"
    await procs.close()
