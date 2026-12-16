"""Tests for tool approvals (tinycua/runtime/approvals.py)."""

import asyncio
import json

import pytest
from tinycua_sdk import tool

from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.approvals import Approvals

RAN: list[str] = []


@tool(name="bash")
def bash(command: str) -> str:
    """Fake bash.

    Args:
        command: Command.
    """
    RAN.append(command)
    return "ran"


@tool(name="ls")
def ls() -> str:
    """Fake read-only tool."""
    return "files"


@pytest.fixture(autouse=True)
def _clear_ran():
    RAN.clear()


async def _start(runtime, script, approvals, *, sandboxed=False, mode="ask"):
    """Start a Task Executor that calls ls, then bash, then answers."""
    host, sid = runtime["host"], runtime["session"]["id"]
    await runtime["sessions"].update(sid, approval_mode=mode)
    script.turns["task_executor"] = [
        {"tool_calls": [{"name": "ls", "arguments": {}}]},
        {"tool_calls": [{"name": "bash", "arguments": {"command": "make"}}]},
        {"content": "finished"},
    ]
    aid = await host.create(sid, "task_executor")
    guard = approvals.guard(sid, sandboxed=sandboxed)
    spec = AgentSpec("task_executor", "sys", [ls, bash], before_tool=guard)
    await host.start(aid, spec, [{"role": "user", "content": "go"}])
    return aid


async def _pending(approvals, sid):
    """Wait until one approval is pending and return it."""
    for _ in range(200):
        rows = await approvals.list(sid, status="pending")
        if rows:
            return rows[0]
        await asyncio.sleep(0.01)
    raise AssertionError("no pending approval")


def _tool_results(messages):
    return [m["content"] for m in messages if m["role"] == "tool_result"]


async def test_ask_mode_parks_agent_until_approved(runtime, script):
    """Condition: ask mode, gated bash call, then approve.
    Expected: read-only tool runs freely; agent awaits approval; bash runs after."""
    approvals = Approvals(runtime["db"], runtime["host"])
    aid = await _start(runtime, script, approvals)
    pending = await _pending(approvals, runtime["session"]["id"])
    assert (pending["tool_name"], json.loads(pending["args_json"])) == (
        "bash",
        {"command": "make"},
    )
    assert (await runtime["host"].get(aid))["status"] == "awaiting_approval"
    assert RAN == []
    assert await approvals.decide(pending["id"], approve=True) is True
    assert await runtime["host"].wait(aid) == "finished"
    assert RAN == ["make"]
    types = [
        r["type"]
        for r in await runtime["db"].fetch_all("SELECT type FROM events ORDER BY seq")
    ]
    assert "approval.requested" in types
    assert "approval.decided" in types


async def test_denied_call_returns_error_to_model(runtime, script):
    """Condition: ask mode, deny. Expected: bash not run; model sees an error."""
    approvals = Approvals(runtime["db"], runtime["host"])
    aid = await _start(runtime, script, approvals)
    pending = await _pending(approvals, runtime["session"]["id"])
    await approvals.decide(pending["id"], approve=False)
    assert await runtime["host"].wait(aid) == "finished"
    assert RAN == []
    results = _tool_results(await runtime["host"].messages(aid))
    assert "denied by the user" in str(results[-1])


@pytest.mark.parametrize(
    ("mode", "sandboxed"), [("yolo", False), ("ask", True)], ids=["yolo", "sandbox"]
)
async def test_yolo_and_sandboxed_agents_skip_approval(
    runtime, script, mode, sandboxed
):
    """Condition: yolo session, or sandboxed agent in ask mode.
    Expected: bash runs with no approval row."""
    approvals = Approvals(runtime["db"], runtime["host"])
    aid = await _start(runtime, script, approvals, sandboxed=sandboxed, mode=mode)
    assert await runtime["host"].wait(aid) == "finished"
    assert RAN == ["make"]
    assert await approvals.list(runtime["session"]["id"]) == []


async def test_decide_unknown_or_already_decided_returns_false(runtime, script):
    """Condition: unknown id; deciding twice. Expected: False both times."""
    approvals = Approvals(runtime["db"], runtime["host"])
    assert await approvals.decide("nope", approve=True) is False
    aid = await _start(runtime, script, approvals)
    pending = await _pending(approvals, runtime["session"]["id"])
    assert await approvals.decide(pending["id"], approve=True) is True
    assert await approvals.decide(pending["id"], approve=False) is False
    await runtime["host"].wait(aid)


async def test_cancel_while_waiting_denies_and_recover_clears_orphans(runtime, script):
    """Condition: agent cancelled while awaiting; a pending row left by a crash.
    Expected: cancelled request denied; recover() denies leftovers."""
    approvals = Approvals(runtime["db"], runtime["host"])
    sid = runtime["session"]["id"]
    aid = await _start(runtime, script, approvals)
    pending = await _pending(approvals, sid)
    await runtime["host"].cancel(aid)
    await runtime["host"].wait(aid)
    assert (await approvals.get(pending["id"]))["status"] == "denied"
    await runtime["db"].execute(
        "INSERT INTO approvals(id, session_id, agent_run_id, tool_name, args_json,"
        " status, created_at) VALUES ('old', ?, ?, 'bash', '{}', 'pending', 0)",
        (sid, aid),
    )
    assert await approvals.recover() == 1
    assert (await approvals.get("old"))["status"] == "denied"


@tool(name="screen_click")
def screen_click(x: int, y: int) -> str:
    """Fake CUA input tool.

    Args:
        x: X.
        y: Y.
    """
    RAN.append(f"click {x} {y}")
    return "clicked"


@pytest.mark.parametrize("sandboxed", [False, True])
async def test_ask_mode_gates_screen_input_tools(runtime, script, sandboxed):
    """Condition: ask mode, an agent (real or sandboxed) calls screen_click,
    user denies.
    Expected: a pending approval for screen_click; the click never runs.
    Sandboxed agents are gated too: screen input acts on the shared screen."""
    approvals = Approvals(runtime["db"], runtime["host"])
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = [
        {"tool_calls": [{"name": "screen_click", "arguments": {"x": 1, "y": 2}}]},
        {"content": "finished"},
    ]
    aid = await host.create(sid, "task_executor")
    guard = approvals.guard(sid, sandboxed=sandboxed)
    spec = AgentSpec("task_executor", "sys", [screen_click], before_tool=guard)
    await host.start(aid, spec, [{"role": "user", "content": "go"}])

    pending = await _pending(approvals, sid)
    assert pending["tool_name"] == "screen_click"
    await approvals.decide(pending["id"], approve=False)
    assert await host.wait(aid) == "finished"
    assert RAN == []
