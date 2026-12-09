import asyncio
import json

from tinycua_sdk import tool
from tinycua_sdk.testing import ScriptedLLMClient

from tinycua.runtime.agents import AgentSpec


@tool
def echo(text: str) -> str:
    """Echo.

    Args:
        text: Text.
    """
    return text


async def _events(db):
    return [
        r["type"] for r in await db.fetch_all("SELECT type FROM events ORDER BY seq")
    ]


async def test_agent_run_persists_transcript_status_and_events(runtime, script):
    """Condition: agent with one tool turn.

    Expected: messages, done status, events stored.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["main"] = [
        {"tool_calls": [{"name": "echo", "arguments": {"text": "hi"}}]},
        {"content": "final"},
    ]
    aid = await host.create(sid, "main", title="Main")
    await host.start(
        aid, AgentSpec("main", "sys", [echo]), [{"role": "user", "content": "go"}]
    )
    assert await host.wait(aid) == "final"
    msgs = await host.messages(aid)
    assert [m["role"] for m in msgs] == [
        "user",
        "assistant",
        "tool_result",
        "assistant",
    ]
    row = await runtime["db"].fetch_one(
        "SELECT status, result FROM agent_runs WHERE id=?", (aid,)
    )
    assert tuple(row) == ("done", "final")
    types = await _events(runtime["db"])
    assert {"agent.created", "agent.status", "tool.started", "tool.finished"} <= set(
        types
    )
    assert "llm.delta" not in types


class _ToolStreamingClient(ScriptedLLMClient):
    """Scripted client that streams each tool call's arguments in 10-char chunks."""

    async def _stream(self, turn):
        async for event in super()._stream(turn):
            if event["type"] == "tool_call.ready":
                item, args = {"id": f"item-{event['id']}"}, event["arguments"]
                yield {
                    "type": "response.output_item.added",
                    **item,
                    "call_id": event["id"],
                    "name": event["name"],
                }
                for i in range(0, len(args), 10):
                    yield {
                        "type": "response.function_call_arguments.delta",
                        **item,
                        "arguments": args[i : i + 10],
                    }
                yield {**event, "type": "response.function_call_arguments.done"}
            yield event


async def test_tool_call_arguments_stream_as_coalesced_ephemeral_deltas(
    runtime, script
):
    """Condition: two tool calls whose arguments stream in many small chunks.

    Expected: per call, one ``llm.tool_delta`` start (name, call id, empty delta)
    then fewer, coalesced deltas that rebuild the arguments; none persisted.
    """
    host, bus, sid = runtime["host"], runtime["bus"], runtime["session"]["id"]
    script.client_type = _ToolStreamingClient
    calls = [
        {"id": "c1", "name": "echo", "arguments": {"text": "x" * 500}},
        {"id": "c2", "name": "echo", "arguments": {"text": "y"}},
    ]
    script.turns["main"] = [{"tool_calls": calls}, {"content": "final"}]
    seen = []

    async def collect():
        async for event in bus.subscribe(sid):
            seen.append(event)

    task = asyncio.create_task(collect())
    await asyncio.sleep(0)
    aid = await host.create(sid, "main")
    await host.start(aid, AgentSpec("main", "sys", [echo]), [])
    await host.wait(aid)
    await asyncio.sleep(0.05)
    task.cancel()
    deltas = [e for e in seen if e["type"] == "llm.tool_delta"]
    assert {(e["seq"], e["agent_run_id"]) for e in deltas} == {(None, aid)}
    for index, call in enumerate(calls):
        mine = [e["payload"] for e in deltas if e["payload"]["index"] == index]
        assert mine[0] == {
            "index": index,
            "id": call["id"],
            "name": "echo",
            "delta": "",
        }
        assert "".join(p["delta"] for p in mine) == json.dumps(call["arguments"])
    assert len(deltas) < 10  # 54 chunks in, coalesced out
    assert "llm.tool_delta" not in await _events(runtime["db"])


async def test_restart_continues_conversation_from_store(runtime, script):
    """Condition: finished agent restarted with a new message.

    Expected: history kept.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["main"] = [{"content": "first"}]
    aid = await host.create(sid, "main")
    spec = AgentSpec("main", "sys", [])
    await host.start(aid, spec, [{"role": "user", "content": "a"}])
    await host.wait(aid)
    await host.start(aid, spec, [{"role": "user", "content": "b"}])
    await host.wait(aid)
    assert [m["content"] for m in await host.messages(aid)] == [
        "a",
        "first",
        "b",
        "first",
    ]


async def test_pause_resume_and_cancel_update_status(runtime, script):
    """Condition: pause then cancel a slow agent.

    Expected: paused then cancelled rows.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["w"] = [{"content": "a b c d e f g", "chunk_delay": 0.05}]
    aid = await host.create(sid, "w")
    await host.start(
        aid, AgentSpec("w", "sys", []), [{"role": "user", "content": "go"}]
    )
    await asyncio.sleep(0.02)
    await host.pause(aid)
    await host.wait_status(aid, "paused")
    await host.cancel(aid)
    await host.wait(aid)
    row = await runtime["db"].fetch_one(
        "SELECT status FROM agent_runs WHERE id=?", (aid,)
    )
    assert row["status"] == "cancelled"


async def test_recover_marks_unfinished_agents_interrupted(runtime):
    """Condition: rows left running by a crash.

    Expected: interrupted and held; the ``agent.status`` event's ``hold`` is
    the bool ``True``.
    """
    host, sid, db = runtime["host"], runtime["session"]["id"], runtime["db"]
    aid = await host.create(sid, "w")
    await db.execute("UPDATE agent_runs SET status='running' WHERE id=?", (aid,))
    assert await host.recover() == 1
    row = await db.fetch_one("SELECT status, hold FROM agent_runs WHERE id=?", (aid,))
    assert tuple(row) == ("interrupted", 1)
    event = await db.fetch_one(
        "SELECT payload_json FROM events WHERE type = 'agent.status'"
        " ORDER BY seq DESC LIMIT 1"
    )
    payload = json.loads(event["payload_json"])
    assert payload["status"] == "interrupted"
    assert payload["hold"] is True


async def test_image_tool_results_roundtrip_through_store(runtime, script):
    """Condition: tool returns an image part.

    Expected: reloaded part is a ContentPart.
    """
    from tinycua_sdk import ContentPart, FileAttachment

    @tool
    def shot() -> dict:
        """Screenshot."""
        image = FileAttachment.from_bytes(b"\x89PNG", "image/png", "s.png")
        return {"content": [ContentPart(type="file", file=image)]}

    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["main"] = [
        {"tool_calls": [{"name": "shot", "arguments": {}}]},
        {"content": "seen"},
    ]
    aid = await host.create(sid, "main")
    await host.start(
        aid, AgentSpec("main", "sys", [shot]), [{"role": "user", "content": "x"}]
    )
    await host.wait(aid)
    part = (await host.messages(aid))[2]["content"][0]
    assert isinstance(part, ContentPart)
    assert part.file.mime_type == "image/png"


async def test_on_end_runs_once_when_the_agent_finishes(runtime, script):
    """Condition: a spec with an on_end hook; the agent finishes its run.
    Expected: the hook ran exactly once (agent processes are cleaned up)."""
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["main"] = [{"content": "done"}]
    calls = []

    async def on_end():
        calls.append(1)

    aid = await host.create(sid, "main")
    spec = AgentSpec("main", "sys", [], on_end=on_end)
    await host.start(aid, spec, [{"role": "user", "content": "go"}])
    await host.wait(aid)
    assert calls == [1]


async def test_end_all_runs_pending_on_end_hooks(runtime, script):
    """Condition: an agent is still running when the server shuts down.
    Expected: end_all runs its on_end hook once (its processes are stopped)."""
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["main"] = [{"tool_calls": [{"name": "block", "arguments": {}}]}]
    calls, entered = [], asyncio.Event()

    @tool
    async def block() -> str:
        """Block until cancelled."""
        entered.set()
        await asyncio.Event().wait()
        return ""

    async def on_end():
        calls.append(1)

    aid = await host.create(sid, "main")
    await host.start(aid, AgentSpec("main", "sys", [block], on_end=on_end), [])
    await asyncio.wait_for(entered.wait(), 5)
    await host.end_all()
    await host.cancel(aid)
    await host.wait(aid)
    assert calls == [1]


async def test_turn_budget_nudges_at_n_and_2n_turns(runtime, script):
    """Condition: a spec with turn_budget 2 runs five tool turns, then answers.
    Expected: a nudge naming the turn count arrives after turn 2 and after
    turn 4, and the run still finishes normally (no hard stop)."""
    host, sid = runtime["host"], runtime["session"]["id"]
    turns = [
        {"tool_calls": [{"name": "echo", "arguments": {"text": f"step {i}"}}]}
        for i in range(5)
    ]
    script.turns["main"] = [*turns, {"content": "final"}]
    aid = await host.create(sid, "main")
    spec = AgentSpec("main", "sys", [echo], turn_budget=2, budget_note="Wrap up now.")
    await host.start(aid, spec, [{"role": "user", "content": "go"}])
    assert await host.wait(aid) == "final"
    nudges = [
        m["content"]
        for m in await host.messages(aid)
        if m["role"] == "user" and "Wrap up now." in str(m["content"])
    ]
    assert nudges == [
        "You have used 2 turns. Wrap up now.",
        "You have used 4 turns. Wrap up now.",
    ]
