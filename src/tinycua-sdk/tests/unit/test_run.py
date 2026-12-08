"""Behavior tests for controllable agent runs (AgentRun)."""

import asyncio
import contextlib
import time

import pytest

from tinycua_sdk import tool
from tinycua_sdk.agent.run import AgentRun, LoopHooks, RunStatus, StopRun
from tinycua_sdk.testing import scripted_agent

USER = [{"role": "user", "content": "go"}]


class Recorder(LoopHooks):
    def __init__(self):
        self.events = []
        self.slots = 0

    async def on_event(self, ctx, event):
        self.events.append((ctx.run_id, event))

    def llm_slot(self, ctx):
        self.slots += 1
        return contextlib.nullcontext()

    def types(self):
        return [e["type"] for _, e in self.events]


@tool
def echo(text: str) -> str:
    """Echo text back.

    Args:
        text: Text to echo.
    """
    return f"echo:{text}"


async def test_run_text_answer_completes_with_exported_messages():
    """Condition: model answers with text. Expected: done, result, exported history."""
    agent = scripted_agent([{"content": "hello there"}], instructions="sys")
    run = AgentRun(agent, USER)
    result = await run.start().wait()
    assert result == "hello there"
    assert run.status is RunStatus.DONE
    assert run.messages == [*USER, {"role": "assistant", "content": "hello there"}]
    assert agent._llm_client.calls[0][0] == {"role": "system", "content": "sys"}


async def test_run_executes_tool_then_answers_with_events():
    """Condition: tool call turn then text. Expected: tool result in history, events tagged."""
    agent = scripted_agent(
        [
            {"tool_calls": [{"name": "echo", "arguments": {"text": "x"}}]},
            {"content": "ok"},
        ],
        tools=[echo],
    )
    hooks = Recorder()
    run = AgentRun(agent, USER, hooks=hooks, agent_id="a1")
    assert await run.start().wait() == "ok"
    roles = [m["role"] for m in run.messages]
    assert roles == ["user", "assistant", "tool_result", "assistant"]
    assert run.messages[2]["content"] == "echo:x"
    assert {"tool.started", "tool.finished", "run.completed"} <= set(hooks.types())
    assert all(rid == run.run_id for rid, _ in hooks.events)
    assert hooks.slots == 2


async def test_run_resumes_from_exported_messages():
    """Condition: new run seeded with exported history. Expected: LLM sees same prior input."""
    first = scripted_agent([{"content": "one"}])
    run1 = AgentRun(first, USER)
    await run1.start().wait()
    second = scripted_agent([{"content": "two"}])
    follow = [*run1.messages, {"role": "user", "content": "more"}]
    await AgentRun(second, follow).start().wait()
    assert second._llm_client.calls[0][1:] == follow


async def test_pause_mid_stream_discards_partial_and_resume_finishes():
    """Condition: pause during a slow stream. Expected: paused, no partial, resumes to done."""
    agent = scripted_agent([{"content": "a b c d e f", "chunk_delay": 0.05}])
    hooks = Recorder()
    run = AgentRun(agent, USER, hooks=hooks)
    run.start()
    await asyncio.sleep(0.08)
    run.pause()
    await run.wait_status(RunStatus.PAUSED)
    assert run.messages == USER
    run.resume()
    assert await run.wait() == "a b c d e f"
    assert "run.paused" in hooks.types()
    assert "run.resumed" in hooks.types()


async def test_steer_is_delivered_before_next_llm_call():
    """Condition: steer while a tool turn runs. Expected: steer appears as user message."""
    agent = scripted_agent(
        [
            {
                "tool_calls": [{"name": "echo", "arguments": {"text": "x"}}],
                "chunk_delay": 0.05,
                "content": "thinking about it",
            },
            {"content": "done"},
        ],
        tools=[echo],
    )
    run = AgentRun(agent, USER)
    run.start()
    await asyncio.sleep(0.02)
    run.steer("also do y")
    await run.wait()
    second_call = agent._llm_client.calls[1]
    assert second_call[-1] == {"role": "user", "content": "also do y"}


async def test_steer_after_final_answer_continues_run():
    """Condition: steer arrives during a text-only final turn. Expected: another LLM turn."""
    agent = scripted_agent(
        [{"content": "slow final answer", "chunk_delay": 0.05}, {"content": "adjusted"}]
    )
    run = AgentRun(agent, USER)
    run.start()
    await asyncio.sleep(0.02)
    run.steer("change it")
    assert await run.wait() == "adjusted"


async def test_cancel_ends_run_as_cancelled():
    """Condition: cancel during stream. Expected: status cancelled, wait returns None."""
    agent = scripted_agent([{"content": "a b c d e f", "chunk_delay": 0.05}])
    run = AgentRun(agent, USER)
    run.start()
    await asyncio.sleep(0.06)
    run.cancel()
    assert await run.wait() is None
    assert run.status is RunStatus.CANCELLED


async def test_cancel_while_paused_ends_run():
    """Condition: cancel a paused run. Expected: cancelled without resuming."""
    agent = scripted_agent([{"content": "a b c d", "chunk_delay": 0.05}])
    run = AgentRun(agent, USER)
    run.start()
    run.pause()
    await run.wait_status(RunStatus.PAUSED)
    run.cancel()
    await run.wait()
    assert run.status is RunStatus.CANCELLED


async def test_parallel_tools_run_concurrently_and_keep_call_order():
    """Condition: two slow async tool calls in one batch. Expected: overlap, ordered results."""

    @tool
    async def slow(tag: str) -> str:
        """Sleep then return the tag.

        Args:
            tag: Tag to return.
        """
        await asyncio.sleep(0.2)
        return tag

    calls = [{"name": "slow", "arguments": {"tag": t}, "id": t} for t in ("a", "b")]
    agent = scripted_agent([{"tool_calls": calls}, {"content": "fin"}], tools=[slow])
    run = AgentRun(agent, USER)
    started = time.monotonic()
    await run.start().wait()
    assert time.monotonic() - started < 0.35
    assert [m["content"] for m in run.messages if m["role"] == "tool_result"] == [
        "a",
        "b",
    ]


async def test_sync_tool_runs_in_worker_thread():
    """Condition: blocking sync tool. Expected: event loop stays responsive."""

    @tool
    def block() -> str:
        """Block the calling thread briefly."""
        time.sleep(0.2)
        return "done"

    agent = scripted_agent(
        [{"tool_calls": [{"name": "block", "arguments": {}}]}, {"content": "fin"}],
        tools=[block],
    )
    run = AgentRun(agent, USER)
    run.start()
    ticks = 0
    while run.status is not RunStatus.DONE:
        await asyncio.sleep(0.02)
        ticks += 1
    assert ticks >= 5


async def test_before_tool_hook_can_deny_call():
    """Condition: hook denies tool. Expected: error result returned to the model."""

    class Deny(LoopHooks):
        async def before_tool(self, ctx, call):
            return {"error": f"denied {call['name']}"}

    agent = scripted_agent(
        [
            {"tool_calls": [{"name": "echo", "arguments": {"text": "x"}}]},
            {"content": "ok"},
        ],
        tools=[echo],
    )
    run = AgentRun(agent, USER, hooks=Deny())
    await run.start().wait()
    assert "denied echo" in run.messages[2]["content"]


async def test_identical_tool_batches_stop_as_no_progress():
    """Condition: model repeats the same tool call forever. Expected: run stops, done."""
    agent = scripted_agent(
        [
            {
                "content": "trying",
                "tool_calls": [{"name": "echo", "arguments": {"text": "x"}}],
            }
        ],
        tools=[echo],
    )
    run = AgentRun(agent, USER, max_iterations=10)
    await run.start().wait()
    assert run.status is RunStatus.DONE
    assert run.finish_reason == "no_progress"
    assert len(agent._llm_client.calls) == 2


@pytest.mark.parametrize(
    ("turns", "reason"),
    [
        ([{"fail": "boom"}], "boom"),
        (
            [
                {"tool_calls": [{"name": "echo", "arguments": {"text": str(i)}}]}
                for i in range(5)
            ],
            "max_iterations",
        ),
    ],
)
async def test_run_failure_modes(turns, reason):
    """Condition: provider failure or iteration cap. Expected: matching end state."""
    agent = scripted_agent(turns, tools=[echo])
    run = AgentRun(agent, USER, max_iterations=3)
    await run.start().wait()
    if reason == "boom":
        assert run.status is RunStatus.FAILED
        assert "boom" in run.error
    else:
        assert run.status is RunStatus.DONE
        assert run.finish_reason == "max_iterations"


async def test_cancel_during_tool_batch_stops_running_tool():
    """Condition: cancel while an async tool sleeps. Expected: cancelled promptly."""

    @tool
    async def nap() -> str:
        """Sleep for a long time."""
        await asyncio.sleep(5)
        return "woke"

    agent = scripted_agent(
        [{"tool_calls": [{"name": "nap", "arguments": {}}]}], tools=[nap]
    )
    run = AgentRun(agent, USER)
    run.start()
    await asyncio.sleep(0.05)
    started = time.monotonic()
    run.cancel()
    await run.wait()
    assert run.status is RunStatus.CANCELLED
    assert time.monotonic() - started < 1


def _ending_tools(ran):
    """A ``finish`` tool that ends the run unless its text is blank, plus ``note``."""

    @tool(can_end_run=True)
    async def finish(text: str) -> object:
        """End the run with text.

        Args:
            text: Final text.
        """
        ran.append(f"finish:{text}")
        if not text.strip():
            return "error: give a text"
        return StopRun(f"reply {text}", result=f"recorded {text}")

    @tool
    async def note(text: str) -> str:
        """Record a note.

        Args:
            text: Note text.
        """
        ran.append(f"note:{text}")
        return "noted"

    return [finish, note]


async def test_tool_returning_stop_run_ends_run_without_another_llm_turn():
    """Condition: a tool returns StopRun after an invalid first call.

    Expected: the invalid call keeps the run going; the valid one ends it right
    after the tool: no further LLM call, result is the reply, the tool result
    is ``result`` and the history ends with the reply as assistant message.
    """
    ran = []
    agent = scripted_agent(
        [
            {"tool_calls": [{"name": "finish", "arguments": {"text": " "}}]},
            {"tool_calls": [{"name": "finish", "arguments": {"text": "x"}}]},
            {"content": "never"},
        ],
        tools=_ending_tools(ran),
    )
    hooks = Recorder()
    run = AgentRun(agent, USER, hooks=hooks)
    assert await run.start().wait() == "reply x"
    assert (run.status, run.finish_reason) == (RunStatus.DONE, "stop")
    assert len(agent._llm_client.calls) == 2
    results = [m["content"] for m in run.messages if m["role"] == "tool_result"]
    assert results == ["error: give a text", "recorded x"]
    assert run.messages[-1] == {"role": "assistant", "content": "reply x"}
    finished = [e for _, e in hooks.events if e["type"] == "tool.finished"]
    assert finished[-1]["result"] == "recorded x"


async def test_calls_after_a_stop_run_in_the_same_turn_are_not_run():
    """Condition: one turn calls note, finish, note (parallel policy).

    Expected: the batch runs in order; the note after finish is not run and
    gets a "not run" error; the run ends with finish's reply.
    """
    ran = []
    calls = [
        {"name": "note", "arguments": {"text": "a"}, "id": "1"},
        {"name": "finish", "arguments": {"text": "x"}, "id": "2"},
        {"name": "note", "arguments": {"text": "b"}, "id": "3"},
    ]
    agent = scripted_agent([{"tool_calls": calls}], tools=_ending_tools(ran))
    run = AgentRun(agent, USER)
    assert await run.start().wait() == "reply x"
    assert ran == ["note:a", "finish:x"]
    skipped = [m["content"] for m in run.messages if m["role"] == "tool_result"][-1]
    assert "not run" in str(skipped)


async def test_stop_run_without_append_ends_on_the_tool_result():
    """Condition: a can_end_run tool returns ``StopRun(reply, append=False)``.

    Expected: the run result is still the reply, but no assistant message is
    appended: the history ends with the tool result.
    """

    @tool(can_end_run=True)
    async def verdict(text: str) -> object:
        """Record a verdict.

        Args:
            text: Verdict text.
        """
        return StopRun(text, result="recorded", append=False)

    agent = scripted_agent(
        [{"tool_calls": [{"name": "verdict", "arguments": {"text": "long review"}}]}],
        tools=[verdict],
    )
    run = AgentRun(agent, USER)
    assert await run.start().wait() == "long review"
    assert run.result == "long review"
    assert run.messages[-1]["role"] == "tool_result"
    assert run.messages[-1]["content"] == "recorded"
    assert not any(
        m["role"] == "assistant" and m.get("content") == "long review"
        for m in run.messages
    )
