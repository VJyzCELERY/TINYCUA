"""TinyCUA's own Python interpreter for agent commands.

At startup ``uv`` installs CPython :data:`PYTHON_VERSION` under
``<data_dir>/python/install`` and links ``python``, ``python3``, ``pip``,
``pip3`` and ``uv`` into ``<data_dir>/python/bin``. Agent commands get that
directory first on ``PATH``, so ``python3 -m venv`` and ``uv venv`` build on
TinyCUA's interpreter instead of the system one. Without ``uv`` or after a
failed install, commands keep the inherited environment.

Example:
    >>> python = ManagedPython(data_dir)
    >>> python.start()
    >>> await python.wait()
    >>> env = python.env(os.environ, sandboxed=True)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
from collections.abc import Mapping
from pathlib import Path

log = logging.getLogger(__name__)

# 3.12: wide binary-wheel coverage for the packages agents usually install.
PYTHON_VERSION = "3.12"
INSTALL_TIMEOUT = 600.0
WAIT_TIMEOUT = 60.0
PYTHON_HINT = (
    "Python: `python3` is TinyCUA's own interpreter. Install packages in a venv "
    "(`uv venv` + `uv pip install`, or `python3 -m venv .venv`), never system-wide."
)
# The sandbox's private tmpfs; $HOME and the data dir are read-only there.
_SANDBOX_CACHE = "/tmp/tinycua-cache/uv"  # noqa: S108
_SHIMS = {"python": "python3", "python3": "python3", "pip": "pip3", "pip3": "pip3"}


class ManagedPython:
    """The uv-installed interpreter of one data directory.

    Attributes:
        root: ``<data_dir>/python``.
        bin_dir: Shim directory put first on agents' ``PATH``.
        status: ``pending``, ``ready`` or ``unavailable: <reason>``.
    """

    def __init__(self, data_dir: Path) -> None:
        """Create the (not yet installed) interpreter of ``data_dir``."""
        self.root = data_dir / "python"
        self.bin_dir = self.root / "bin"
        self.status = "pending"
        self._task: asyncio.Task[bool] | None = None

    def start(self) -> None:
        """Run :meth:`install` in the background (once)."""
        if self._task is None:
            self._task = asyncio.create_task(self.install())

    async def wait(self, timeout: float = WAIT_TIMEOUT) -> None:
        """Wait up to ``timeout`` seconds for a started install to finish."""
        if self._task is not None and not self._task.done():
            await asyncio.wait({self._task}, timeout=timeout)

    async def close(self) -> None:
        """Cancel a running install (its ``uv`` process is killed)."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def install(self) -> bool:
        """Install (or reuse) the interpreter and link the shims.

        Returns:
            ``True`` when ready; ``False`` (with a WARNING) when agents fall
            back to the inherited ``PATH``.
        """
        uv = shutil.which("uv")
        if uv is None:
            return self._fail("uv is not on PATH")
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        env["UV_PYTHON_INSTALL_DIR"] = str(self.root / "install")
        try:
            await run_uv(uv, env, "python", "install", PYTHON_VERSION, "--no-bin")
            found = await run_uv(
                uv,
                env,
                "python",
                "find",
                PYTHON_VERSION,
                "--python-preference",
                "only-managed",
                "--no-project",
                "--system",
            )
            self._link(Path(found.strip()).parent, Path(uv))
        except (OSError, RuntimeError, TimeoutError) as exc:
            return self._fail(str(exc) or type(exc).__name__)
        self.status = "ready"
        log.info("managed python ready version=%s bin=%s", PYTHON_VERSION, self.bin_dir)
        return True

    def env(self, base: Mapping[str, str], *, sandboxed: bool) -> dict[str, str]:
        """Return ``base`` adjusted to run agent commands on the managed Python.

        Puts :attr:`bin_dir` first on ``PATH`` and drops the server's own
        virtualenv; points uv at the interpreter (no downloads) with a writable
        cache; makes pip refuse to install outside a virtualenv. Unchanged
        until the install is ready.

        Args:
            base: Inherited environment.
            sandboxed: The command runs under bubblewrap (cache in its ``/tmp``).
        """
        env = dict(base)
        if self.status != "ready":
            return env
        venv = env.pop("VIRTUAL_ENV", None)
        env.pop("PYTHONHOME", None)
        path = [p for p in env.get("PATH", "").split(os.pathsep) if p]
        path = [p for p in path if venv is None or p != f"{venv}/bin"]
        env.update(
            PATH=os.pathsep.join([str(self.bin_dir), *path]),
            UV_PYTHON=str(self.bin_dir / "python3"),
            UV_PYTHON_DOWNLOADS="never",
            UV_CACHE_DIR=_SANDBOX_CACHE if sandboxed else str(self.root / "cache"),
            UV_LINK_MODE="copy",
            PIP_REQUIRE_VIRTUALENV="1",
            PYTHONNOUSERSITE="1",
        )
        return env

    def _link(self, python_bin: Path, uv: Path) -> None:
        """Point each shim at ``python_bin`` (or uv), replacing old links."""
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        targets = {name: python_bin / t for name, t in _SHIMS.items()}
        for name, target in {**targets, "uv": uv}.items():
            tmp = self.bin_dir / f".{name}.tmp"
            tmp.unlink(missing_ok=True)
            tmp.symlink_to(target)
            tmp.replace(self.bin_dir / name)

    def _fail(self, reason: str) -> bool:
        self.status = f"unavailable: {reason}"
        log.warning("managed python unavailable, agents use PATH reason=%s", reason)
        return False


async def run_uv(uv: str, env: dict[str, str], *args: str) -> str:
    """Run ``uv *args``; return stdout or raise ``RuntimeError`` with its error."""
    proc = await asyncio.create_subprocess_exec(
        uv,
        *args,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), INSTALL_TIMEOUT)
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        lines = err.decode(errors="replace").strip().splitlines()
        detail = lines[-1] if lines else f"exit {proc.returncode}"
        raise RuntimeError(f"uv {' '.join(args[:2])} failed: {detail}")
    return out.decode()
