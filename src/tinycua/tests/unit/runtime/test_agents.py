import asyncio
import json

from tinycua_sdk import tool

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
