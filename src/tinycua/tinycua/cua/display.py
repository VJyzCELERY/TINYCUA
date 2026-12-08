"""Per-session virtual X displays (Xvfb) and the apps launched on them.

Each session lazily gets its own ``Xvfb :N`` on a free display number. Apps
run with an explicit ``DISPLAY=:N`` and no Wayland or X auth variables, so
nothing ever reaches the user's real screen. Every process runs in its own
process group and is killed when the session's display stops.

Example:
    >>> displays = DisplayManager(data_dir)
    >>> disp = await displays.ensure(session_id)
    >>> disp.launch("gedit", workdir)
    >>> displays.stop_all()
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from Xlib import display as xdisplay
from Xlib import error as xerror

from tinycua.tools.python import ManagedPython
from tinycua.tools.shell import sandbox_argv
from tinycua.tools.workspace import Workspace

log = logging.getLogger(__name__)

_SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")
_X11_DIR = Path("/tmp/.X11-unix")  # noqa: S108 - the X server's fixed socket dir
_FIRST_DISPLAY = 100
_LAST_DISPLAY = 999
_ATTEMPTS = 5
_START_TIMEOUT = 10.0
_STOP_TIMEOUT = 3.0
_UNSAFE_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")


class DisplayError(RuntimeError):
    """A display could not be started or used (message is safe to show)."""


@dataclass
class Display:
    """One running virtual display.

    Attributes:
        number: X display number ``N``.
        process: The ``Xvfb`` process.
        conn: Xlib connection used by the screen tools.
        python: TinyCUA's interpreter put first on launched apps' ``PATH``.
        log_file: Shared log of the server and launched apps.
        apps: Launched app processes (each leads its own process group).
    """

    number: int
    process: subprocess.Popen
    conn: xdisplay.Display
    log_file: IO[bytes]
    apps: list[subprocess.Popen] = field(default_factory=list)
    python: ManagedPython | None = None

    @property
    def name(self) -> str:
        """Return the display name, e.g. ``:100``."""
        return f":{self.number}"

    def env(self, *, sandboxed: bool = False) -> dict[str, str]:
        """Return the environment for apps: ours minus user display variables.

        With :attr:`python` ready, its interpreter comes first on ``PATH``.
        """
        env = {k: v for k, v in os.environ.items() if k not in _UNSAFE_ENV}
        if self.python is not None:
            env = self.python.env(env, sandboxed=sandboxed)
        env["DISPLAY"] = self.name
        return env

    def launch(self, command: str, cwd: Path, sandbox: Workspace | None = None) -> int:
        """Start ``command`` detached on this display.

        Without ``sandbox`` it runs on the host via ``/bin/sh``. With one it
        runs inside that agent's bwrap sandbox (same overlay view as its file
        and ``bash`` tools); only this display's X socket is bound in,
        read-only, so the app can still draw on the virtual screen.

        Args:
            command: Shell command line.
            cwd: Working directory.
            sandbox: The launching agent's sandboxed workspace, if any.

        Returns:
            The app's pid (also its process group id).
        """
        argv = ["/bin/sh", "-c", command]
        if sandbox is not None:
            sock = str(_X11_DIR / f"X{self.number}")
            argv = sandbox_argv(sandbox, command, ("--ro-bind", sock, sock))
        proc = subprocess.Popen(  # noqa: S603 - approval-gated agent command
            argv,
            cwd=cwd,
            env=self.env(sandboxed=sandbox is not None),
            stdin=subprocess.DEVNULL,
            stdout=self.log_file,
            stderr=self.log_file,
            start_new_session=True,
        )
        self.apps = [p for p in self.apps if p.poll() is None]
        self.apps.append(proc)
        log.info("screen app launched display=%s pid=%d", self.name, proc.pid)
        return proc.pid

    def close(self) -> None:
        """Kill every app and the server, then release the connection and log."""
        with contextlib.suppress(Exception):
            self.conn.close()
        for proc in [*self.apps, self.process]:
            _kill_group(proc)
        self.log_file.close()


class DisplayManager:
    """Start, look up and stop the virtual display of each session."""

    def __init__(
        self,
        data_dir: Path,
        *,
        xvfb: str = "Xvfb",
        size: tuple[int, int] = (1280, 800),
        python: ManagedPython | None = None,
    ) -> None:
        """Create a manager.

        Args:
            data_dir: Data directory; server/app logs go to ``displays/``.
            xvfb: Xvfb executable.
            size: Screen width and height in pixels.
            python: TinyCUA's interpreter for launched apps.
        """
        self.log_dir = data_dir / "displays"
        self.xvfb, self.size, self.python = xvfb, size, python
        self._displays: dict[str, Display] = {}
        self._lock = asyncio.Lock()

    def get(self, session_id: str) -> Display | None:
        """Return the session's running display, or ``None``."""
        return self._displays.get(session_id)

    async def ensure(self, session_id: str) -> Display:
        """Return the session's display, starting a fresh one if needed.

        Raises:
            DisplayError: Unsafe session id, or Xvfb did not start.
        """
        if not _SAFE_ID.fullmatch(session_id):
            raise DisplayError(f"invalid session id: {session_id!r}")
        async with self._lock:
            current = self._displays.get(session_id)
            if current is not None and current.process.poll() is None:
                return current
            self.stop(session_id)
            self._displays[session_id] = await self._start(session_id)
            return self._displays[session_id]

    def stop(self, session_id: str) -> None:
        """Kill the session's apps and display (no-op when none runs)."""
        disp = self._displays.pop(session_id, None)
        if disp is not None:
            disp.close()
            log.info("display stopped session=%s display=%s", session_id, disp.name)

    def stop_all(self) -> None:
        """Stop every session's display."""
        for session_id in list(self._displays):
            self.stop(session_id)

    async def _start(self, session_id: str) -> Display:
        """Launch Xvfb on a free display number, retrying on collisions."""
        self.log_dir.mkdir(parents=True, exist_ok=True)
        log_file = (self.log_dir / f"{session_id}.log").open("ab")
        tried: set[int] = set()
        for _ in range(_ATTEMPTS):
            number = self._free_number(tried)
            tried.add(number)
            disp = await self._try_start(number, log_file)
            if disp is not None:
                log.info("display started session=%s display=:%d", session_id, number)
                return disp
        log_file.close()
        raise DisplayError(f"could not start {self.xvfb} after {_ATTEMPTS} attempts")

    def _free_number(self, tried: set[int]) -> int:
        """Return the lowest display number with no socket, lock or owner."""
        ours = {d.number for d in self._displays.values()}
        for n in range(_FIRST_DISPLAY, _LAST_DISPLAY + 1):
            taken = (_X11_DIR / f"X{n}").exists() or Path(f"/tmp/.X{n}-lock").exists()  # noqa: S108
            if n not in tried and n not in ours and not taken:
                return n
        raise DisplayError("no free X display number")

    async def _try_start(self, number: int, log_file: IO[bytes]) -> Display | None:
        """Start Xvfb ``:number`` and wait for it; ``None`` if it failed."""
        width, height = self.size
        try:
            proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
                [
                    *(self.xvfb, f":{number}", "-screen", "0"),
                    *(f"{width}x{height}x24", "-nolisten", "tcp"),
                ],
                env={k: v for k, v in os.environ.items() if k not in _UNSAFE_ENV},
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=log_file,
                start_new_session=True,
            )
        except OSError as exc:
            raise DisplayError(f"could not start {self.xvfb}: {exc.strerror}") from exc
        deadline = time.monotonic() + _START_TIMEOUT
        while proc.poll() is None and time.monotonic() < deadline:
            with contextlib.suppress(xerror.DisplayError, OSError):
                # "unix:" never falls back to TCP (which can hang on connect).
                conn = xdisplay.Display(f"unix:{number}")
                return Display(number, proc, conn, log_file, python=self.python)
            await asyncio.sleep(0.05)
        _kill_group(proc)
        return None


def _kill_group(proc: subprocess.Popen) -> None:
    """Terminate a process group, escalating to SIGKILL, and reap the leader."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, sig)
        try:
            proc.wait(timeout=_STOP_TIMEOUT)
            return
        except subprocess.TimeoutExpired:
            continue
