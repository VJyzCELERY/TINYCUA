"""Tests for TinyCUA's managed Chromium (tinycua/tools/browser.py)."""

import os
import shutil
import subprocess

import pytest

from tinycua.tools.browser import ManagedBrowser
from tinycua.tools.shell import agent_env, run_command
from tinycua.tools.workspace import Workspace

needs_bwrap = pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bwrap")


@pytest.fixture
def fake_playwright(tmp_path, monkeypatch):
    """Put a fake ``uv`` first on PATH whose playwright install makes a fake chrome.

    The fake chrome prints its arguments. Returns a factory taking ``rc``.
    """
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    log = tmp_path / "uv.log"

    def make(rc=0):
        (bin_dir / "uv").write_text(
            "#!/bin/sh\n"
            f'echo "$*" >> {log}\n'
            f"[ {rc} -ne 0 ] && {{ echo boom >&2; exit {rc}; }}\n"
            'd="$PLAYWRIGHT_BROWSERS_PATH/chromium-1/chrome-linux64"\n'
            'mkdir -p "$d"\n'
            'printf \'#!/bin/sh\\necho "$@"\\n\' > "$d/chrome"\n'
            'chmod +x "$d/chrome"\n'
        )
        (bin_dir / "uv").chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        return log

    return make


def _run_shim(browser, *, sandboxed):
    env = {"PATH": os.environ["PATH"]}
    if sandboxed:
        env["TINYCUA_SANDBOXED"] = "1"
    out = subprocess.run(  # noqa: S603 - test runs its own shim
        [str(browser.bin_dir / "chromium"), "--headless=new", "URL"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout


async def test_install_links_chromium_shims(tmp_path, fake_playwright):
    """Condition: playwright install succeeds. Expected: ready; the chromium shim
    passes the agent's args through and adds --no-sandbox only in the sandbox."""
    fake_playwright()
    browser = ManagedBrowser(tmp_path / "data", tmp_path / "bin")
    assert await browser.install()
    assert browser.status == "ready"
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        assert (browser.bin_dir / name).exists()
    host = _run_shim(browser, sandboxed=False)
    assert "--headless=new URL" in host
    assert "--no-sandbox" not in host
    assert "--no-sandbox" in _run_shim(browser, sandboxed=True)


async def test_install_reuses_an_installed_browser(tmp_path, fake_playwright):
    """Condition: install runs twice. Expected: playwright is called only once."""
    log = fake_playwright()
    browser = ManagedBrowser(tmp_path / "data", tmp_path / "bin")
    assert await browser.install()
    assert await browser.install()
    assert len(log.read_text().splitlines()) == 1


async def test_install_failure_is_reported_without_shims(
    tmp_path, fake_playwright, caplog
):
    """Condition: playwright install fails. Expected: unavailable status with the
    error, a WARNING, and no chromium shim."""
    fake_playwright(rc=3)
    browser = ManagedBrowser(tmp_path / "data", tmp_path / "bin")
    assert not await browser.install()
    assert browser.status.startswith("unavailable: ")
    assert "boom" in browser.status
    assert "browser unavailable" in caplog.text
    assert not (browser.bin_dir / "chromium").exists()


@needs_bwrap
async def test_sandboxed_command_runs_the_shim_without_chrome_sandbox(
    tmp_path, fake_playwright
):
    """Condition: a sandboxed bash command calls chromium with the shim dir on
    PATH. Expected: the managed browser runs with --no-sandbox added."""
    fake_playwright()
    browser = ManagedBrowser(tmp_path / "data", tmp_path / "bin")
    assert await browser.install()
    root = tmp_path / "w"
    root.mkdir()
    ws = Workspace(root, upper=tmp_path / "sb" / "upper")

    env = agent_env(sandboxed=True)
    env["PATH"] = f"{browser.bin_dir}{os.pathsep}{env['PATH']}"
    result = await run_command(ws, "chromium --dump-dom x", env=env)
    assert "--no-sandbox" in result["output"], result
