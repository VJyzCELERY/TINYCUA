"""Tests for the per-session virtual display manager (tinycua/cua/display.py)."""

import asyncio
import os

import pytest
from xhelpers import needs_xvfb
from Xlib import display as xdisplay

from tinycua.cua.display import DisplayError, DisplayManager


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


@needs_xvfb
async def test_ensure_starts_one_display_per_session(manager):
    """Condition: ensure twice for one session and once for another.
    Expected: same display reused; distinct numbers; each accepts connections."""
    first = await manager.ensure("s1")
    again = await manager.ensure("s1")
    other = await manager.ensure("s2")

    assert again is first
    assert first.name != other.name
    assert manager.get("s1") is first
    conn = xdisplay.Display(first.name)
    assert (conn.screen().width_in_pixels, conn.screen().height_in_pixels) == (
        1280,
        800,
    )
    conn.close()


@needs_xvfb
async def test_display_env_never_inherits_user_display(manager):
    """Condition: user DISPLAY/WAYLAND_DISPLAY set (autouse fixture).
    Expected: app env has only the virtual DISPLAY and no Wayland/auth vars."""
    env = (await manager.ensure("s1")).env()

    assert env["DISPLAY"] == manager.get("s1").name != ":4242"
    assert "WAYLAND_DISPLAY" not in env
    assert "XAUTHORITY" not in env


@needs_xvfb
async def test_launched_apps_use_managed_python(tmp_path, ready_python, workdir):
    """Condition: a manager with TinyCUA's Python launches a host app.
    Expected: the app finds the managed python3 first on PATH."""
    manager = DisplayManager(tmp_path / "data", python=ready_python)
    try:
        (await manager.ensure("s1")).launch("command -v python3 > py.txt", workdir)
        out = workdir / "py.txt"
        for _ in range(200):
            if out.exists() and out.read_text():
                break
            await asyncio.sleep(0.05)
        assert out.read_text().strip() == str(ready_python.bin_dir / "python3")
    finally:
        manager.stop_all()


@needs_xvfb
async def test_stop_kills_apps_and_xvfb(manager, workdir):
    """Condition: a launched app, then stop. Expected: both process groups gone,
    the session forgotten, and stopping again is a no-op."""
    disp = await manager.ensure("s1")
    app = disp.launch("sleep 60", workdir)
    server = disp.process.pid

    manager.stop("s1")
    manager.stop("s1")

    assert not _group_alive(app)
    assert not _group_alive(server)
    assert manager.get("s1") is None


@needs_xvfb
async def test_ensure_restarts_a_dead_display(manager):
    """Condition: Xvfb dies. Expected: next ensure starts a fresh display."""
    first = await manager.ensure("s1")
    first.process.kill()
    first.process.wait()

    second = await manager.ensure("s1")

    assert second is not first
    assert second.process.poll() is None


async def test_ensure_fails_when_xvfb_cannot_start(tmp_path):
    """Condition: the server command exits immediately. Expected: DisplayError."""
    manager = DisplayManager(tmp_path / "data", xvfb="false")
    with pytest.raises(DisplayError, match="could not start"):
        await manager.ensure("s1")
    assert manager.get("s1") is None


async def test_ensure_rejects_unsafe_session_id(manager):
    """Condition: a path-like session id. Expected: DisplayError, nothing started."""
    with pytest.raises(DisplayError, match="invalid session id"):
        await manager.ensure("../x")
