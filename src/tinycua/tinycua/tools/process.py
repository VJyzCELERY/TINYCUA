"""Background processes owned by one agent (servers, watchers, browsers).

``process_start`` runs a command detached (sandboxed agents: in its own
long-lived bwrap over the agent's overlay), logs its output to a file and
returns at once; ``process_output``, ``process_stop`` and ``process_list``
follow it. :meth:`AgentProcesses.close` runs when the agent's run ends: it
stops every started process and kills any process still carrying the agent's
``TINYCUA_AGENT`` tag, such as a server a ``bash`` call detached with
``nohup`` or ``setsid``.

Example:
    >>> procs = AgentProcesses(ws, data_dir / "outputs" / aid, agent_id=aid)
    >>> tools = process_tools(procs)
    >>> spec = AgentSpec(..., on_end=procs.close)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from tinycua_sdk import Tool, tool

from tinycua.tools.python import ManagedPython
from tinycua.tools.shell import agent_env, sandbox_argv
from tinycua.tools.workspace import Workspace

log = logging.getLogger(__name__)

MAX_PROCESSES = 4
PORT_TIMEOUT = 30.0
TAG = "TINYCUA_AGENT"


@dataclass
class _Proc:
    id: str
    command: str
    popen: subprocess.Popen
    log_path: Path
    log_file: IO[bytes]


class AgentProcesses:
    """The background processes of one agent run.

    Attributes:
        ws: The agent's workspace (sandboxed ones run under bwrap).
        log_dir: Directory for ``proc-<n>.log`` files.
        agent_id: Tag put in every agent command's environment.
        python: TinyCUA's interpreter for the command environment.
    """

    def __init__(
        self,
        ws: Workspace,
        log_dir: Path,
        *,
        agent_id: str,
        python: ManagedPython | None = None,
    ) -> None:
        """Create an empty process table for ``agent_id``."""
        self.ws, self.log_dir, self.agent_id, self.python = (
            ws,
            log_dir,
            agent_id,
            python,
        )
        self._procs: dict[str, _Proc] = {}
        self._count = 0

    async def env(self) -> dict[str, str]:
        """Return the environment for this agent's commands (tagged).

        Waits for the managed Python install, like ``bash`` does.
        """
        env = {**agent_env(sandboxed=self.ws.sandboxed), "TERM": "dumb"}
        if self.python is not None:
            await self.python.wait()
            env = self.python.env(env, sandboxed=self.ws.sandboxed)
        env[TAG] = self.agent_id
        return env

    async def start(self, command: str, wait_port: int = 0) -> dict:
        """Start ``command`` detached; optionally wait until a port listens.

        Args:
            command: Shell command.
            wait_port: Local TCP port to wait for (up to 30 s); ``0`` = none.

        Returns:
            ``{"id", "pid"}`` plus ``listening`` when ``wait_port`` was given,
            or ``{"error"}`` when the agent already runs the maximum.
        """
        running = [p for p in self._procs.values() if p.popen.poll() is None]
        if len(running) >= MAX_PROCESSES:
            return {"error": f"at most {MAX_PROCESSES} processes; stop one first"}
        self._count += 1
        pid_name = f"p{self._count}"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        log_path = self.log_dir / f"proc-{pid_name}.log"
        log_file = log_path.open("ab")
        sandboxed = self.ws.sandboxed
        argv = (
            sandbox_argv(self.ws, command)
            if sandboxed
            else ["/bin/bash", "-c", command]
        )
        popen = subprocess.Popen(  # noqa: S603 - approval-gated agent command
            argv,
            cwd=self.ws.root,
            env=await self.env(),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self._procs[pid_name] = _Proc(pid_name, command, popen, log_path, log_file)
        log.info(
            "process started agent=%s id=%s pid=%d", self.agent_id, pid_name, popen.pid
        )
        result: dict = {"id": pid_name, "pid": popen.pid}
        if wait_port:
            result["listening"] = await _wait_port(wait_port, popen)
        return self.ws.mark(result) if sandboxed else result

    def output(self, process_id: str, tail: int = 100) -> dict:
        """Return the last ``tail`` log lines and whether it still runs."""
        proc = self._procs.get(process_id)
        if proc is None:
            return {"error": f"no process {process_id!r}; see process_list"}
        lines = proc.log_path.read_text(errors="replace").splitlines()
        return {
            "running": proc.popen.poll() is None,
            "exit_code": proc.popen.poll(),
            "output": "\n".join(lines[-max(1, tail) :]),
        }

    async def stop(self, process_id: str) -> dict:
        """Kill a started process's group and return its final state."""
        proc = self._procs.get(process_id)
        if proc is None:
            return {"error": f"no process {process_id!r}; see process_list"}
        await _kill(proc.popen)
        proc.log_file.close()
        return self.output(process_id, tail=20)

    def list(self) -> dict:
        """Return this agent's processes with id, command and state."""
        return {
            "processes": [
                {"id": p.id, "command": p.command, "running": p.popen.poll() is None}
                for p in self._procs.values()
            ]
        }

    async def close(self) -> None:
        """Stop every process and kill tagged leftovers (the agent's run ended)."""
        for proc in self._procs.values():
            await _kill(proc.popen)
            proc.log_file.close()
        killed = kill_tagged(self.agent_id)
        if killed:
            log.info(
                "killed detached processes agent=%s count=%d", self.agent_id, killed
            )


def kill_tagged(agent_id: str) -> int:
    """Kill every process whose environment carries ``agent_id``'s tag.

    Returns:
        Number of processes signalled.
    """
    needle = f"{TAG}={agent_id}".encode()
    killed = 0
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            environ = (entry / "environ").read_bytes()
        except OSError:
            continue
        if needle in environ.split(b"\0"):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(int(entry.name), signal.SIGKILL)
                killed += 1
    return killed


async def _kill(popen: subprocess.Popen) -> None:
    """SIGKILL ``popen``'s process group and reap it."""
    if popen.poll() is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(popen.pid, signal.SIGKILL)
    deadline = time.monotonic() + 5
    while popen.poll() is None and time.monotonic() < deadline:
        await asyncio.sleep(0.05)


async def _wait_port(port: int, popen: subprocess.Popen) -> bool:
    """Wait up to :data:`PORT_TIMEOUT` for ``127.0.0.1:port`` to accept."""
    deadline = time.monotonic() + PORT_TIMEOUT
    while time.monotonic() < deadline and popen.poll() is None:
        with contextlib.suppress(OSError):
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            return True
        await asyncio.sleep(0.2)
    return False


def process_tools(procs: AgentProcesses) -> list[Tool]:
    """Return the ``process_start``/``_output``/``_stop``/``_list`` tools."""

    @tool(name="process_start")
    async def process_start(command: str, wait_port: int = 0) -> dict:
        """Start a long-running command (server, watcher) in the background.

        It keeps running between tool calls and is stopped when you finish.

        Args:
            command: Shell command, e.g. ``python app.py``.
            wait_port: Local TCP port to wait for before returning (0 = none).
        """
        return await procs.start(command, wait_port)

    @tool(name="process_output")
    def process_output(id: str, tail: int = 100) -> dict:
        """Show the last lines a background process printed.

        Args:
            id: Process id from process_start.
            tail: Number of lines.
        """
        return procs.output(id, tail)

    @tool(name="process_stop")
    async def process_stop(id: str) -> dict:
        """Stop a background process.

        Args:
            id: Process id from process_start.
        """
        return await procs.stop(id)

    @tool(name="process_list")
    def process_list() -> dict:
        """List your background processes."""
        return procs.list()

    return [process_start, process_output, process_stop, process_list]
