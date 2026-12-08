"""Chat, agent control, trace, export, changes and approvals routes."""

import asyncio
import json
from types import SimpleNamespace

from conftest import call


async def test_send_message_returns_main_reply(client, session, script):
    """Condition: a plain user message.

    Expected: the main agent's reply and id; its transcript has seq numbers.
    """
    script.turns["main"] = [{"content": "Hello there!"}]

    response = await client.post(
        f"/api/sessions/{session['id']}/messages", json={"text": "hi"}
    )

    body = response.json()
    assert body["reply"] == "Hello there!"
    assert body["main_id"].startswith("main-")
    messages = (await client.get(f"/api/agents/{body['main_id']}/messages")).json()
    assert [m["seq"] for m in messages] == list(range(len(messages)))
    assert messages[-1]["role"] == "assistant"


async def test_send_message_moves_session_to_top_of_list(client, session, tmp_path):
    """Condition: a newer session exists; a message goes to the older one.

    Expected: the older session's ``updated_at`` advances and it lists first.
    """
    newer = (await client.post("/api/sessions", json={"workdir": str(tmp_path)})).json()
    assert (await client.get("/api/sessions")).json()[0]["id"] == newer["id"]

    await client.post(f"/api/sessions/{session['id']}/messages", json={"text": "hi"})

    listed = (await client.get("/api/sessions")).json()
    assert listed[0]["id"] == session["id"]
    assert listed[0]["updated_at"] > session["updated_at"]


async def test_send_wait_returns_settled_tree_after_worker(client, session, script):
    """Condition: main starts a worker; its digester just answers.

    Expected: ``wait=true`` returns the report-turn reply, status settled and
    the agent tree (main + digester, both done) with each agent's sandbox dir
    (none for main, which works in the session dir).
    """
    script.queue["main"] = [
        [call("start_worker", goal="make hello.txt"), {"content": "Working."}],
        [{"content": "All done."}],
    ]
    script.turns["digester"] = [{"content": "created hello.txt"}]

    response = await client.post(
        f"/api/sessions/{session['id']}/messages",
        params={"wait": "true", "timeout": 30},
        json={"text": "go"},
    )

    body = response.json()
    assert (body["status"], body["reply"]) == ("settled", "All done.")
    roles = {a["role"]: a for a in body["agents"]}
    assert set(roles) == {"main", "digester"}
    assert roles["digester"]["parent_id"] == body["main_id"]
    assert all(a["status"] == "done" for a in body["agents"])
    assert isinstance(roles["main"]["hold"], bool)
    assert roles["main"]["sandbox_dir"] is None
    assert roles["digester"]["sandbox_dir"].endswith(
        f"/sandboxes/{roles['digester']['id']}/upper"
    )
    listed = (await client.get(f"/api/sessions/{session['id']}/agents")).json()
    assert [a["id"] for a in listed] == [a["id"] for a in body["agents"]]


async def test_send_without_profile_is_conflict(client, tmp_path):
    """Condition: no model profile exists.

    Expected: 409 ``no_model_profile``; unknown session is 404.
    """
    sid = (await client.post("/api/sessions", json={})).json()["id"]

    response = await client.post(f"/api/sessions/{sid}/messages", json={"text": "x"})
    missing = await client.post("/api/sessions/zz/messages", json={"text": "x"})
    empty = await client.post(f"/api/sessions/{sid}/messages", json={"text": ""})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "no_model_profile"
    assert missing.status_code == 404
    assert empty.status_code == 422


async def test_interrupt_stops_live_main_turn(client, session, script, app):
    """Condition: interrupt while the main agent streams slowly; then again idle.

    Expected: first ``stopped`` true and the turn ends cancelled; then false.
    """
    script.turns["main"] = [{"content": "a b c d e f g h", "chunk_delay": 0.2}]
    sid = session["id"]
    send = asyncio.create_task(
        client.post(f"/api/sessions/{sid}/messages", json={"text": "slow"})
    )
    host = app.state.runtime.host
    while not any(host.live(a["id"]) for a in await host.list(sid)):
        await asyncio.sleep(0.01)

    stopped = await client.post(f"/api/sessions/{sid}/interrupt")
    reply = await send

    assert stopped.json() == {"stopped": True}
    main = (await client.get(f"/api/sessions/{sid}/agents")).json()[0]
    assert main["id"] == reply.json()["main_id"]
    assert main["status"] == "cancelled"
    again = await client.post(f"/api/sessions/{sid}/interrupt")
    assert again.json() == {"stopped": False}


async def test_agent_control_pause_resume_cancel(client, session, app):
    """Condition: control a stored (not live) agent through each action.

    Expected: pause holds, resume releases, cancel ends it; a second cancel
    of the ended agent is 409 ``conflict``; bad action is 422.
    """
    aid = await app.state.runtime.host.create(session["id"], "digester")
    url = f"/api/agents/{aid}/control"

    paused = (await client.post(url, json={"action": "pause"})).json()
    resumed = (
        await client.post(url, json={"action": "resume", "message": "go"})
    ).json()
    cancelled = (await client.post(url, json={"action": "cancel"})).json()
    again = await client.post(url, json={"action": "cancel"})
    bad = await client.post(url, json={"action": "explode"})

    assert (paused["hold"], resumed["hold"]) == (True, False)
    assert cancelled["status"] == "cancelled"
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "conflict"
    assert bad.status_code == 422
    missing = await client.post("/api/agents/nope/control", json={"action": "pause"})
    assert missing.status_code == 404


async def test_export_json_and_jsonl(client, session, script):
    """Condition: one main turn, then export in both formats.

    Expected: JSON has the session and agent tree; JSONL is one message per line
    as a download; unknown format is 422 and unknown session 404.
    """
    script.turns["main"] = [{"content": "exported"}]
    sid = session["id"]
    await client.post(f"/api/sessions/{sid}/messages", json={"text": "hi"})

    as_json = await client.get(f"/api/sessions/{sid}/export")
    as_jsonl = await client.get(
        f"/api/sessions/{sid}/export", params={"format": "jsonl"}
    )

    tree = as_json.json()
    assert tree["session"]["id"] == sid
    assert tree["agents"][0]["role"] == "main"
    lines = [json.loads(line) for line in as_jsonl.text.splitlines()]
    assert lines[-1]["content"] == "exported"
    assert "attachment" in as_jsonl.headers["content-disposition"]
    bad = await client.get(f"/api/sessions/{sid}/export", params={"format": "xml"})
    assert bad.status_code == 422
    assert (await client.get("/api/sessions/nope/export")).status_code == 404


async def test_changes_list_and_revert(client, session, app, tmp_path):
    """Condition: a recorded file creation, reverted twice.

    Expected: listed with its diff; first revert deletes the file and returns
    the row; the second is 409 ``conflict``; unknown change is 404.
    """
    rt = app.state.runtime
    (tmp_path / "a.txt").write_bytes(b"hi\n")
    cid = await rt.changes.record(session["id"], None, "a.txt", None, b"hi\n")

    listed = (await client.get(f"/api/sessions/{session['id']}/changes")).json()
    reverted = await client.post(f"/api/changes/{cid}/revert")
    again = await client.post(f"/api/changes/{cid}/revert")

    assert [c["path"] for c in listed] == ["a.txt"]
    assert "+hi" in listed[0]["diff"]
    assert set(listed[0]) == {
        "id",
        "agent_run_id",
        "path",
        "diff",
        "created_at",
        "reverted_at",
    }
    assert reverted.json()["id"] == cid
    assert reverted.json()["reverted_at"] is not None
    assert not (tmp_path / "a.txt").exists()
    assert again.status_code == 409
    assert (await client.post("/api/changes/999/revert")).status_code == 404


async def test_approvals_list_and_decide(client, session, app):
    """Condition: a gated tool call waits for approval in an ask session.

    Expected: listed as pending with parsed args; deciding approves it and
    unblocks the call; deciding again is 409; unknown id 404.
    """
    rt = app.state.runtime
    sid = session["id"]
    aid = await rt.host.create(sid, "executor")
    guard = rt.approvals.guard(sid, sandboxed=False)
    call_ = {"name": "bash", "arguments": {"command": "ls"}}
    waiting = asyncio.create_task(guard(SimpleNamespace(agent_id=aid), call_))
    url = f"/api/sessions/{sid}/approvals"
    while not (await client.get(url, params={"status": "pending"})).json():
        await asyncio.sleep(0.01)

    [pending] = (await client.get(url, params={"status": "pending"})).json()
    decided = await client.post(
        f"/api/approvals/{pending['id']}/decide", json={"approve": True}
    )
    again = await client.post(
        f"/api/approvals/{pending['id']}/decide", json={"approve": False}
    )

    assert pending["args"] == {"command": "ls"}
    assert pending["tool_name"] == "bash"
    assert decided.json()["status"] == "approved"
    assert await waiting is None
    assert again.status_code == 409
    unknown = await client.post("/api/approvals/x/decide", json={"approve": True})
    assert unknown.status_code == 404
