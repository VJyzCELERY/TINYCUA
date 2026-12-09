"""TinyCUA's own Chromium for agent commands.

At startup ``uv tool run playwright install chromium --no-shell`` downloads
Playwright's Chromium build under ``<data_dir>/browser`` (once; later starts
reuse it) and writes ``chromium``, ``chromium-browser``, ``google-chrome`` and
``chrome`` shims into the managed Python's shim directory, which agent
commands already have first on ``PATH``. Unlike a snap browser it runs inside
the bubblewrap sandbox: the shim adds ``--no-sandbox`` there (Chrome's own
sandbox cannot nest in bwrap; bwrap is the sandbox).

Example:
    >>> browser = ManagedBrowser(data_dir, python.bin_dir)
    >>> browser.start()
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shlex
import shutil
from pathlib import Path

from tinycua.tools.python import run_uv

log = logging.getLogger(__name__)

SHIM_NAMES = ("chromium", "chromium-browser", "google-chrome", "chrome")
BROWSER_HINT = (
    "Browser: `chromium` is available (headless check: `chromium --headless=new "
    "--screenshot=out.png --window-size=1280,800 URL`, then read out.png; "
    "for an interactive look use screen_launch)."
)
_CHROME_GLOB = "chromium-*/chrome-linux64/chrome"
_SHIM = """#!/bin/sh
# TinyCUA-managed Chromium. bubblewrap is the sandbox inside an agent sandbox.
if [ -n "$TINYCUA_SANDBOXED" ]; then set -- --no-sandbox "$@"; fi
exec {chrome} --no-first-run --no-default-browser-check "$@"
"""


class ManagedBrowser:
    """The Playwright Chromium of one data directory.

    Attributes:
        root: ``<data_dir>/browser`` (the Playwright browsers path).
        bin_dir: Directory the shims are written to (on agents' ``PATH``).
        status: ``pending``, ``ready`` or ``unavailable: <reason>``.
    """

    def __init__(self, data_dir: Path, bin_dir: Path) -> None:
        """Create the (not yet installed) browser of ``data_dir``."""
        self.root = data_dir / "browser"
        self.bin_dir = bin_dir
        self.status = "pending"
        self._task: asyncio.Task[bool] | None = None

    def start(self) -> None:
        """Run :meth:`install` in the background (once)."""
        if self._task is None:
            self._task = asyncio.create_task(self.install())

    async def close(self) -> None:
        """Cancel a running install."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def install(self) -> bool:
        """Install (or reuse) Chromium and write the shims.

        Returns:
            ``True`` when ready; ``False`` (with a WARNING) when agents only
            have the system's browsers.
        """
        chrome = self._find()
        if chrome is None:
            uv = shutil.which("uv")
            if uv is None:
                return self._fail("uv is not on PATH")
            env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(self.root)
            args = ("tool", "run", "playwright", "install", "chromium", "--no-shell")
            try:
                await run_uv(uv, env, *args)
            except (OSError, RuntimeError, TimeoutError) as exc:
                return self._fail(str(exc) or type(exc).__name__)
            chrome = self._find()
            if chrome is None:
                return self._fail("playwright installed no chromium")
        self._link(chrome)
        self.status = "ready"
        log.info("managed browser ready chrome=%s", chrome)
        return True

    def _find(self) -> Path | None:
        """Return the newest installed ``chrome`` binary, if any."""
        found = sorted(self.root.glob(_CHROME_GLOB))
        return found[-1] if found else None

    def _link(self, chrome: Path) -> None:
        """Write each shim (atomically replacing old ones)."""
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        text = _SHIM.format(chrome=shlex.quote(str(chrome)))
        for name in SHIM_NAMES:
            tmp = self.bin_dir / f".{name}.tmp"
            tmp.write_text(text)
            tmp.chmod(0o755)
            tmp.replace(self.bin_dir / name)

    def _fail(self, reason: str) -> bool:
        self.status = f"unavailable: {reason}"
        log.warning("managed browser unavailable reason=%s", reason)
        return False
