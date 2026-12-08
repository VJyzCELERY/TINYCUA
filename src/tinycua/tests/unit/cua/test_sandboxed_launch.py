"""Tests for ``screen_launch`` inside an agent's bwrap sandbox (cua/tools.py)."""

import uuid
from pathlib import Path

from xhelpers import (
    call,
    client_command,
    make_tools,
    needs_bwrap,
    needs_xvfb,
    wait_for,
)

from tinycua.tools.workspace import Workspace

pytestmark = [needs_xvfb, needs_bwrap]


def _sandboxed(manager, frames, workdir, tmp_path):
    ws = Workspace(workdir, upper=tmp_path / "sb" / "upper")
    return ws, make_tools(manager, frames, workdir, sandbox=ws)


async def _exists(path):
    return path.exists()


async def test_sandboxed_launch_writes_only_to_the_sandbox(
    manager, frames, workdir, tmp_path
):
    """Condition: a sandboxed agent launches a command writing a workdir file,
    a file elsewhere on the host filesystem and a file under /tmp.
    Expected: none exists on the host; the workdir file is in the sandbox
    upper dir; the result says the app sees the agent's sandbox view."""
    ws, tools = _sandboxed(manager, frames, workdir, tmp_path)
    outside = tmp_path / "outside-marker"
    in_tmp = Path("/tmp") / f"tinycua-launch-{uuid.uuid4().hex}"  # noqa: S108
    command = f"sh -c 'echo hi > {outside}; echo hi > {in_tmp}; echo hi > marker'"

    try:
        result = await call(tools, "screen_launch", command=command)
        await wait_for(lambda: _exists(ws.upper / "marker"))
        assert not in_tmp.exists()
    finally:
        in_tmp.unlink(missing_ok=True)
    assert (ws.upper / "marker").read_text() == "hi\n"
    assert not (workdir / "marker").exists()
    assert not outside.exists()
    assert result["display"] == manager.get("s1").name
    assert "sandbox" in result["sandbox"]


async def test_sandboxed_gui_app_appears_on_the_session_screen(
    manager, frames, workdir, tmp_path
):
    """Condition: a sandboxed agent launches the X test client.
    Expected: its window is listed by screen_windows (X socket reachable
    inside the sandbox) and its log lands in the sandbox, not the workdir."""
    ws, tools = _sandboxed(manager, frames, workdir, tmp_path)

    await call(tools, "screen_launch", command=client_command("Boxed App"))

    async def listed():
        names = [w["name"] for w in (await call(tools, "screen_windows"))["windows"]]
        return "Boxed App" in names

    await wait_for(listed)
    await wait_for(lambda: _exists(ws.upper / "app.log"))
    assert not (workdir / "app.log").exists()


async def test_unsandboxed_launch_writes_the_real_workdir(manager, frames, workdir):
    """Condition: no sandbox (Task Executor, main) launches a writing command.
    Expected: the file is created in the real workdir; no sandbox note."""
    tools = make_tools(manager, frames, workdir)

    result = await call(tools, "screen_launch", command="sh -c 'echo hi > marker'")
    await wait_for(lambda: _exists(workdir / "marker"))

    assert "sandbox" not in result
