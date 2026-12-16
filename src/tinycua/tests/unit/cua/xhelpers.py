"""Helpers shared by the CUA tests."""

import asyncio
import shlex
import shutil
import sys
from pathlib import Path

import pytest

from tinycua.cua.tools import screen_tools

CLIENT = Path(__file__).with_name("x_client.py")

needs_xvfb = pytest.mark.skipif(shutil.which("Xvfb") is None, reason="needs Xvfb")
needs_bwrap = pytest.mark.skipif(
    shutil.which("bwrap") is None, reason="needs bubblewrap"
)


class RecordingBus:
    """EventBus stand-in that records published events."""

    def __init__(self):
        self.events = []

    async def publish(self, session_id, type_, payload, agent_run_id=None):
        self.events.append((session_id, type_, payload, agent_run_id))


def make_tools(
    manager,
    frames,
    workdir,
    *,
    can_act=True,
    session_id="s1",
    agent_id="a1",
    sandbox=None,
):
    tools = screen_tools(
        manager,
        session_id,
        workdir,
        frames,
        agent_id=agent_id,
        can_act=can_act,
        sandbox=sandbox,
    )
    return {t.name: t for t in tools}


async def call(tools, name, **kwargs):
    return await tools[name].invoke(**kwargs)


async def wait_for(predicate, timeout=10.0):
    """Poll an async predicate until it returns a truthy value."""
    for _ in range(int(timeout / 0.05)):
        value = await predicate()
        if value:
            return value
        await asyncio.sleep(0.05)
    raise AssertionError("condition not reached")


def client_command(title="Test App", log="app.log"):
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(CLIENT))} {log} {title!r}"


async def launch_client(tools, workdir, title="Test App"):
    """Launch the test client and return (launch result, log path, window)."""
    result = await call(tools, "screen_launch", command=client_command(title))

    async def window():
        listed = await call(tools, "screen_windows")
        return next((w for w in listed["windows"] if w["name"] == title), None)

    win = await wait_for(window)
    log = workdir / "app.log"
    await wait_for(_async(lambda: log.exists() and log.read_text()))
    return result, log, win


def _async(fn):
    async def run():
        return fn()

    return run


def log_lines(log, prefix):
    return [
        line.split()[1:]
        for line in log.read_text().splitlines()
        if line.startswith(prefix)
    ]


def typed(log):
    """Decode key lines of the client log into text (printable keysyms only)."""
    out = []
    for sym, _state in log_lines(log, "key "):
        code = int(sym)
        code = code & 0xFFFFFF if code >= 0x01000000 else code
        if 0x20 <= code < 0xFF00:
            out.append(chr(code))
    return "".join(out)
