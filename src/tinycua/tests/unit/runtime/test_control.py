import asyncio

from tinycua_sdk import tool
from tinycua_sdk.testing import ScriptedLLMClient

from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.control import SessionControl

_WAIT = {"tool_calls": [{"name": "wait_go", "arguments": {}}]}


def _blocking_tool(event):
    @tool
    async def wait_go() -> str:
        """Wait until the test releases the event."""
        await event.wait()
        return "go"

    return wait_go


async def _start(runtime, script, role, event):
    host = runtime["host"]
    script.turns.setdefault(role, [_WAIT, {"content": "done"}])
    aid = await host.create(runtime["session"]["id"], role)
    await host.start(
        aid,
        AgentSpec(role, "sys", [_blocking_tool(event)]),
        [{"role": "user", "content": "go"}],
    )
    return aid, script.clients[-1]


async def _paused_workers(runtime, script, *roles):
    """Start blocked workers, interrupt them, and let them reach the pause."""
    host, sid = runtime["host"], runtime["session"]["id"]
    control = SessionControl(host)
    event = asyncio.Event()
    started = [await _start(runtime, script, role, event) for role in roles]
    await asyncio.sleep(0.02)
    interrupted = await control.interrupt_session(sid)
    event.set()
    for aid, _client in started:
        await host.wait_status(aid, "paused")
    return control, started, interrupted


async def test_interrupt_pauses_running_workers_but_not_main(runtime, script):
    """Condition: a main agent and a worker are running when the user speaks.

    Expected: only the worker is interrupt-paused; main runs to completion.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    event = asyncio.Event()
    main, _ = await _start(runtime, script, "main", event)
    worker, _ = await _start(runtime, script, "worker", event)
    await asyncio.sleep(0.02)
    assert await SessionControl(host).interrupt_session(sid) == [worker]
    event.set()
    await host.wait_status(worker, "paused")
    assert await asyncio.wait_for(host.wait(main), 2) == "done"
    assert (await host.get(worker))["status"] == "paused"


async def test_auto_resume_resumes_interrupted_and_applies_steers(runtime, script):
    """Condition: a paused worker is steered during the main turn and on resume.

    Expected: it resumes and its next LLM input contains both steer messages.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    control, [(aid, client)], _ = await _paused_workers(runtime, script, "worker")
    assert await host.steer(aid, "during main turn")
    assert await control.auto_resume(sid, {aid: "on resume"}) == [aid]
    assert await asyncio.wait_for(host.wait(aid), 2) == "done"
    texts = [m.get("content") for m in client.calls[-1]]
    assert "during main turn" in texts
    assert "on resume" in texts


async def test_hold_during_main_turn_survives_auto_resume(runtime, script):
    """Condition: an interrupt-paused worker is held during the main turn.

    Expected: auto_resume skips it; release resumes it.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    control, [(aid, _)], _ = await _paused_workers(runtime, script, "worker")
    assert await control.hold(aid)
    assert await control.auto_resume(sid) == []
    await asyncio.sleep(0.02)
    row = await host.get(aid)
    assert (row["status"], row["hold"]) == ("paused", 1)
    assert await control.release(aid, "carry on")
    assert await asyncio.wait_for(host.wait(aid), 2) == "done"


async def test_held_agent_is_not_interrupted_or_auto_resumed(runtime, script):
    """Condition: a worker was held by the user before the user's message.

    Expected: interrupt does not record it; auto_resume is a no-op.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    control = SessionControl(host)
    aid, _ = await _start(runtime, script, "worker", asyncio.Event())
    await asyncio.sleep(0.02)
    assert await control.hold(aid)
    assert await control.interrupt_session(sid) == []
    assert await control.auto_resume(sid) == []
    assert host.live(aid).status == "running"
    await host.cancel(aid)
    await host.wait(aid)


async def test_auto_resume_without_interrupt_is_noop(runtime, script):
    """Condition: auto_resume runs again after bookkeeping was cleared.

    Expected: nothing is resumed the second time; unknown sessions are no-ops.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    control, [(aid, _)], _ = await _paused_workers(runtime, script, "worker")
    assert await control.auto_resume(sid) == [aid]
    assert await control.auto_resume(sid) == []
    assert await control.auto_resume("missing") == []
    await asyncio.wait_for(host.wait(aid), 2)
    assert await control.release(aid) is False


async def test_resumed_agents_never_overlap_llm_calls(runtime, script, monkeypatch):
    """Condition: two interrupt-paused workers resume together with LLMGate(1).

    Expected: their LLM calls run strictly one at a time and both finish.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    state = {"active": 0, "max": 0}
    original = ScriptedLLMClient._stream

    async def counted(self, turn):
        state["active"] += 1
        state["max"] = max(state["max"], state["active"])
        try:
            async for event in original(self, turn):
                yield event
        finally:
            state["active"] -= 1

    monkeypatch.setattr(ScriptedLLMClient, "_stream", counted)
    slow = {"content": "a b c d e", "chunk_delay": 0.01}
    script.turns["a"] = script.turns["b"] = [_WAIT, slow]
    control, started, interrupted = await _paused_workers(runtime, script, "a", "b")
    assert sorted(interrupted) == sorted(aid for aid, _ in started)
    state["max"] = 0
    assert len(await control.auto_resume(sid)) == 2
    for aid, _ in started:
        assert await asyncio.wait_for(host.wait(aid), 2) == "a b c d e"
    assert state["max"] == 1
