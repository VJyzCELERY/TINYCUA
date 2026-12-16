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


async def test_agent_messages_include_created_at(client, session, script):
    """Condition: a main agent replied to one message.

    Expected: every stored message carries its numeric ``created_at`` time.
    """
    script.turns["main"] = [{"content": "Hello there!"}]
    body = (
        await client.post(
            f"/api/sessions/{session['id']}/messages", json={"text": "hi"}
        )
    ).json()

    messages = (await client.get(f"/api/agents/{body['main_id']}/messages")).json()

    assert all(isinstance(m["created_at"], float) for m in messages)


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
    """Condition: main starts a worker; its Information Digester just answers.

    Expected: ``wait=true`` returns the report-turn reply, status settled and
    the agent tree (main + Information Digester, both done) with each agent's
    sandbox dir (none for main, which works in the session dir).
    """
    script.queue["main"] = [
        [call("start_worker", goals=["make hello.txt"]), {"content": "Working."}],
        [{"content": "All done."}],
    ]
    script.turns["information_digester"] = [{"content": "created hello.txt"}]

    response = await client.post(
        f"/api/sessions/{session['id']}/messages",
        params={"wait": "true", "timeout": 30},
        json={"text": "go"},
    )

    body = response.json()
    assert (body["status"], body["reply"]) == ("settled", "All done.")
    roles = {a["role"]: a for a in body["agents"]}
    assert set(roles) == {"main", "information_digester"}
    assert roles["information_digester"]["parent_id"] == body["main_id"]
    assert all(a["status"] == "done" for a in body["agents"])
    assert isinstance(roles["main"]["hold"], bool)
    assert roles["main"]["sandbox_dir"] is None
    assert roles["information_digester"]["task_id"] is None
    assert roles["information_digester"]["sandbox_dir"].endswith(
        f"/sandboxes/{roles['information_digester']['id']}/upper"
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
    aid = await app.state.runtime.host.create(session["id"], "information_digester")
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


async def _restarted_worker(client, session, script, app):
    """Run a worker to done, then leave it and a subagent ``interrupted``."""
    script.queue["main"] = [
        [call("start_worker", goals=["make hello.txt"]), {"content": "Working."}],
        [{"content": "All done."}],
    ]
    sid = session["id"]
    await client.post(
        f"/api/sessions/{sid}/messages", params={"wait": "true"}, json={"text": "go"}
    )
    host = app.state.runtime.host
    [wid] = [
        a["id"] for a in await host.list(sid) if a["role"] == "information_digester"
    ]
    sub = await host.create(sid, "task_executor", parent_id=wid, worker_id=wid)
    for aid in (wid, sub):
        await host.set_status(aid, "interrupted")
        await host.pause(aid, hold=True)
    return wid, sub


async def _settled_agents(client, app, sid):
    await app.state.runtime.conductor.drain()
    return {
        a["id"]: a for a in (await client.get(f"/api/sessions/{sid}/agents")).json()
    }


async def test_resume_interrupted_worker_continues_it(client, session, script, app):
    """Condition: API resume of a worker a restart left interrupted.

    Expected: the Information Digester runs again with the default message, its orphaned
    subagent is cancelled, and main gets a report turn.
    """
    wid, sub = await _restarted_worker(client, session, script, app)
    script.turns["information_digester"] = [{"content": "finished again"}]
    script.queue["main"] = [[{"content": "Reported."}]]

    response = await client.post(
        f"/api/agents/{wid}/control", json={"action": "resume"}
    )

    assert response.status_code == 200
    assert response.json()["hold"] is False
    agents = await _settled_agents(client, app, session["id"])
    assert agents[wid]["status"] == "done"
    assert agents[sub]["status"] == "cancelled"
    host = app.state.runtime.host
    assert "Continue where you left off." in str(await host.messages(wid))
    main = next(a for a in agents.values() if a["role"] == "main")
    assert main["result"] == "Reported."


async def test_resume_interrupted_subagent_is_conflict(client, session, script, app):
    """Condition: API resume of a non-live interrupted subagent.

    Expected: 409 ``conflict`` naming its worker; the row is unchanged.
    """
    wid, sub = await _restarted_worker(client, session, script, app)

    response = await client.post(
        f"/api/agents/{sub}/control", json={"action": "resume"}
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "conflict"
    assert wid in error["message"]
    assert (await app.state.runtime.host.get(sub))["status"] == "interrupted"


async def test_resume_worker_without_sandbox_is_conflict(client, session, script, app):
    """Condition: the sandbox became unavailable; resume an interrupted worker.

    Expected: 409 ``conflict``; the worker stays interrupted.
    """
    wid, _ = await _restarted_worker(client, session, script, app)
    app.state.runtime.sandbox_unavailable = "bwrap missing"

    response = await client.post(
        f"/api/agents/{wid}/control", json={"action": "resume"}
    )

    assert response.status_code == 409
    assert "bwrap missing" in response.json()["error"]["message"]
    assert (await app.state.runtime.host.get(wid))["status"] == "interrupted"


async def test_cancel_interrupted_worker_cancels_its_tree(client, session, script, app):
    """Condition: API cancel of a worker a restart left interrupted.

    Expected: the worker and its subagent end cancelled; no agent of the
    session stays open; worker.finished cancelled is published.
    """
    wid, sub = await _restarted_worker(client, session, script, app)

    response = await client.post(
        f"/api/agents/{wid}/control", json={"action": "cancel"}
    )

    assert response.json()["status"] == "cancelled"
    agents = await _settled_agents(client, app, session["id"])
    assert agents[sub]["status"] == "cancelled"
    assert all(a["status"] in ("done", "cancelled") for a in agents.values())
    events = await app.state.runtime.bus.replay(session["id"])
    finished = [e["payload"] for e in events if e["type"] == "worker.finished"]
    assert finished[-1]["status"] == "cancelled"


async def test_cancel_running_worker_cancels_task_executor_and_reports(
    client, session, script, app
):
    """Condition: API cancel of a worker whose task_executor is mid-run.

    Expected: both end cancelled, nothing stays live, and main gets a report
    turn about the cancelled worker.
    """
    sid = session["id"]
    rt = app.state.runtime
    script.queue["main"] = [
        [call("start_worker", goals=["build"]), {"content": "Working."}],
        [{"content": "Worker was cancelled."}],
    ]
    script.turns["fact_finder"] = [{"content": "word " * 300, "chunk_delay": 0.02}]
    script.turns["information_digester"] = [call("find_facts", questions=["q?"])]
    await client.post(f"/api/sessions/{sid}/messages", json={"text": "go"})
    while not any(a["role"] == "fact_finder" for a in await rt.host.list(sid)):
        await asyncio.sleep(0.01)
    [wid] = [
        a["id"] for a in await rt.host.list(sid) if a["role"] == "information_digester"
    ]

    await client.post(f"/api/agents/{wid}/control", json={"action": "cancel"})

    agents = await _settled_agents(client, app, sid)
    by_role = {a["role"]: a for a in agents.values()}
    assert by_role["information_digester"]["status"] == "cancelled"
    assert by_role["fact_finder"]["status"] == "cancelled"
    assert not any(rt.host.live(aid) for aid in agents)
    assert by_role["main"]["result"] == "Worker was cancelled."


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
    aid = await rt.host.create(sid, "task_executor")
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


async def test_delete_session_with_running_worker_ends_cleanly(
    client, session, script, app, caplog
):
    """Condition: delete a session while its worker waits on a slow subagent.

    Expected: 204, no agent stays live, and no report turn or event write
    fails against the deleted session.
    """
    sid = session["id"]
    rt = app.state.runtime
    script.queue["main"] = [[call("start_worker", goals=["build"]), {"content": "W"}]]
    script.turns["fact_finder"] = [{"content": "word " * 300, "chunk_delay": 0.02}]
    script.turns["information_digester"] = [call("find_facts", questions=["q?"])]
    await client.post(f"/api/sessions/{sid}/messages", json={"text": "go"})
    while not any(a["role"] == "fact_finder" for a in await rt.host.list(sid)):
        await asyncio.sleep(0.01)
    ids = [a["id"] for a in await rt.host.list(sid)]

    response = await client.delete(f"/api/sessions/{sid}")
    await rt.conductor.drain()

    assert response.status_code == 204
    assert not any(rt.host.live(aid) for aid in ids)
    assert "failed" not in caplog.text


async def _main_user_seq(client, main_id, text):
    messages = (await client.get(f"/api/agents/{main_id}/messages")).json()
    return next(
        m["seq"] for m in messages if m["role"] == "user" and m["content"] == text
    )


async def test_rewind_resends_an_edited_message(client, session, script):
    """Condition: two turns; the second user message is edited and resent.

    Expected: the reply answers the edit, and main's history no longer holds
    the original second message or its reply.
    """
    script.queue["main"] = [[{"content": "A"}], [{"content": "B"}], [{"content": "C"}]]
    url = f"/api/sessions/{session['id']}"
    await client.post(f"{url}/messages", json={"text": "first"})
    main_id = (await client.post(f"{url}/messages", json={"text": "second"})).json()[
        "main_id"
    ]
    seq = await _main_user_seq(client, main_id, "second")

    response = await client.post(f"{url}/rewind", json={"seq": seq, "text": "edited"})

    body = response.json()
    assert response.status_code == 200
    assert (body["reply"], body["main_id"], body["restored"]) == ("C", main_id, [])
    messages = (await client.get(f"/api/agents/{main_id}/messages")).json()
    assert [m["content"] for m in messages if m["role"] != "system"] == [
        "first",
        "A",
        "edited",
        "C",
    ]


async def test_rewind_refuses_a_bad_message_or_changed_file(
    client, session, script, app, tmp_path
):
    """Condition: rewind to an assistant reply; then to a message whose later
    file change was edited by hand.

    Expected: 409 ``rewind_refused`` each time, naming the file the second time;
    the file keeps the hand edit.
    """
    script.queue["main"] = [[{"content": "A"}]]
    url = f"/api/sessions/{session['id']}"
    main_id = (await client.post(f"{url}/messages", json={"text": "first"})).json()[
        "main_id"
    ]
    seq = await _main_user_seq(client, main_id, "first")
    rt = app.state.runtime
    await rt.changes.record(session["id"], main_id, "notes.txt", b"v1", b"v2")
    (tmp_path / "notes.txt").write_text("by hand")

    reply = await client.post(f"{url}/rewind", json={"seq": seq + 1, "text": "x"})
    changed = await client.post(f"{url}/rewind", json={"seq": seq, "text": "x"})

    assert reply.status_code == changed.status_code == 409
    assert reply.json()["error"]["code"] == "rewind_refused"
    assert "notes.txt" in changed.json()["error"]["message"]
    assert (tmp_path / "notes.txt").read_text() == "by hand"
