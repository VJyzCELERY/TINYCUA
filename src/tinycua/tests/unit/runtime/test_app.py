"""Tests for the assembled runtime (tinycua/runtime/app.py)."""

import shutil

import pytest
from tinycua_sdk import tool

from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.app import Runtime
from tinycua.tools.browser import ManagedBrowser
from tinycua.tools.python import ManagedPython


@tool
def step(n: int) -> str:
    """Return the step number.

    Args:
        n: Step number.
    """
    return str(n)


def _steps(count):
    """``count`` tool turns with distinct arguments, then a final answer."""
    calls = [
        {"content": "", "tool_calls": [{"name": "step", "arguments": {"n": i}}]}
        for i in range(count)
    ]
    return [*calls, {"content": "finished"}]


@pytest.mark.parametrize(
    ("limit", "turns", "status", "error"),
    [(2, 5, "failed", "max_iterations"), (0, 60, "done", None)],
)
async def test_max_iterations_setting_caps_new_runs(
    tmp_path, script, limit, turns, status, error
):
    """Condition: the max_iterations setting is 2, or 0 (no limit) with more
    tool turns than the default cap of 50, then an agent starts.

    Expected: 2 stops the run at the cap; 0 lets it run to its answer.
    """
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        await rt.sessions.save_profile(name="p", base_url="http://x/v1", model="m")
        session = await rt.sessions.create(title="s", workdir=str(tmp_path))
        await rt.db.set_setting("max_iterations", limit)
        await rt.apply_settings()
        script.turns["task_executor"] = _steps(turns)
        aid = await rt.host.create(session["id"], "task_executor")

        await rt.host.start(aid, AgentSpec("task_executor", "sys", [step]), [])
        await rt.host.wait(aid)

        row = await rt.host.get(aid)
        assert (row["status"], row["error"]) == (status, error)
    finally:
        await rt.close()


async def test_runtime_runs_a_main_turn_from_a_data_dir(tmp_path, script):
    """Condition: open a runtime on an empty data dir with a profile and session.

    Expected: a user message gets the main agent's reply, persisted in the db.
    """
    script.turns["main"] = [{"content": "Hello there!"}]
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        await rt.sessions.save_profile(name="p", base_url="http://x/v1", model="m")
        session = await rt.sessions.create(title="s", workdir=str(tmp_path))

        reply = await rt.conductor.send(session["id"], "hi")

        assert reply == "Hello there!"
        main = await rt.conductor.main_id(session["id"])
        assert (await rt.host.get(main))["status"] == "done"
    finally:
        await rt.close()


async def test_context_and_gate_follow_settings(tmp_path, script):
    """Condition: settings for web search, private fetch and parallelism.

    Expected: role contexts carry the web settings; the gate limit follows
    ``max_parallel_llm`` after ``apply_settings``.
    """
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        session = await rt.sessions.create(title="s", workdir=str(tmp_path))
        assert rt.gate.limit == 1
        await rt.db.set_setting("searxng_url", "http://127.0.0.1:18080")
        await rt.db.set_setting("allow_private_fetch", True)
        await rt.db.set_setting("max_parallel_llm", 3)

        await rt.apply_settings()
        ctx = await rt.context(session["id"])

        assert (ctx.searxng_url, ctx.allow_private) == ("http://127.0.0.1:18080", True)
        assert ctx.session["id"] == session["id"]
        assert rt.gate.limit == 3
    finally:
        await rt.close()


async def test_reopen_marks_running_agents_interrupted(tmp_path, script):
    """Condition: an agent row left running by a previous process.

    Expected: reopening the runtime marks it interrupted and held.
    """
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    session = await rt.sessions.create(title="s", workdir=str(tmp_path))
    aid = await rt.host.create(session["id"], "main")
    await rt.host.set_status(aid, "running")
    await rt.close()

    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        row = await rt.host.get(aid)
        assert (row["status"], row["hold"]) == ("interrupted", 1)
    finally:
        await rt.close()


@pytest.mark.skipif(shutil.which("Xvfb") is None, reason="needs Xvfb")
async def test_runtime_wires_screen_and_stops_displays_on_close(tmp_path, script):
    """Condition: a session with a running display and a saved frame, then close.
    Expected: context carries the runtime's displays and frames; the frame
    event is persisted on the bus; close stops the display."""
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        session = await rt.sessions.create(title="s", workdir=str(tmp_path))
        ctx = await rt.context(session["id"])
        aid = await rt.host.create(session["id"], "task_executor")
        disp = await rt.displays.ensure(aid, session_id=session["id"])
        frame_id = await rt.frames.save(session["id"], aid, b"png", 1, 1)

        assert (ctx.displays, ctx.frames) == (rt.displays, rt.frames)
        rows = await rt.db.fetch_all("SELECT type, agent_run_id FROM events")
        assert ("screen.frame", aid) in [(r["type"], r["agent_run_id"]) for r in rows]
        assert rt.frames.latest(session["id"]) == rt.frames.path(frame_id)
    finally:
        await rt.close()
    assert disp.process.poll() is not None
    assert rt.displays.get(aid) is None


async def test_runtime_starts_managed_python_and_browser(tmp_path, script, monkeypatch):
    """Condition: open a runtime.
    Expected: its managed Python install starts in the background, under the
    data dir, and is shared by role contexts and the display manager."""
    started = []
    monkeypatch.setattr(ManagedPython, "start", lambda self: started.append(self))
    monkeypatch.setattr(ManagedBrowser, "start", lambda self: started.append(self))
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        session = await rt.sessions.create(title="s", workdir=str(tmp_path))
        ctx = await rt.context(session["id"])
        assert started == [rt.python, rt.browser]
        assert rt.python.root == tmp_path / "data" / "python"
        assert rt.browser.root == tmp_path / "data" / "browser"
        assert rt.browser.bin_dir == rt.python.bin_dir
        assert ctx.python is rt.python is rt.displays.python
    finally:
        await rt.close()


async def test_apply_settings_sets_the_fix_round_limit(tmp_path, script):
    """Condition: max_fix_rounds stored as 0, then settings applied.
    Expected: the workers' fix-round limit is 0 (default before was 3)."""
    rt = await Runtime.open(tmp_path / "data", agent_factory=script.factory)
    try:
        assert rt.workers.max_fix_rounds == 3
        await rt.db.set_setting("max_fix_rounds", 0)
        await rt.apply_settings()
        assert rt.workers.max_fix_rounds == 0
    finally:
        await rt.close()
