"""Tests for the session conductor: main-agent turns and worker control."""

import asyncio

import pytest

from tinycua.roles import RoleContext
from tinycua.runtime.agents import AgentSpec
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.conductor import Conductor
from tinycua.runtime.control import SessionControl
from tinycua.runtime.gate import LLMGate
from tinycua.runtime.questions import Questions
from tinycua.runtime.work import WorkStore
from tinycua.runtime.worker import Workers

GOAL = "Create hello.txt"
SLOW = {"content": "word " * 60, "chunk_delay": 0.02}


class AllowAll:
    """Approvals stand-in whose guard never blocks."""

    def guard(self, session_id, *, sandboxed):
        async def before_tool(ctx, call):
            return None

        return before_tool


def _call(name, **arguments):
    return {"content": "", "tool_calls": [{"name": name, "arguments": arguments}]}


def _started(*goals):
    lines = "".join(f"{n}. {g}\n" for n, g in enumerate(goals, 1))
    return f"Started {len(goals)} worker(s):\n{lines}I'll report back when they finish."


@pytest.fixture
async def conductor(runtime, tmp_path):
    db, host = runtime["db"], runtime["host"]
    questions = Questions(host)
    ctx = RoleContext(
        db=db,
        session=runtime["session"],
        data_dir=tmp_path / "data",
        approvals=AllowAll(),
        changes=ChangeLog(db, tmp_path / "data" / "blobs"),
        questions=questions,
    )

    async def contexts(_session_id):
        return ctx

    workers = Workers(host, contexts, WorkStore(db))
    return Conductor(host, workers, SessionControl(host), questions=questions)


async def _tool_results(host, aid):
    return [
        m["content"] for m in await host.messages(aid) if m["role"] == "tool_result"
    ]


async def _workers(runtime):
    rows = await runtime["host"].list(runtime["session"]["id"])
    return [r for r in rows if r["role"] == "information_digester"]


async def test_send_greeting_answers_directly(runtime, script, conductor):
    """Condition: the main agent answers a greeting without tools.

    Expected: the reply is returned, one main agent exists, no workers start.
    """
    script.turns["main"] = [{"content": "Hello!"}]
    sid = runtime["session"]["id"]

    reply = await conductor.send(sid, "hi")
    await conductor.drain()

    assert reply == "Hello!"
    rows = await runtime["host"].list(sid)
    assert [r["role"] for r in rows] == ["main"]
    second = await conductor.send(sid, "again")
    assert second == "Hello!"
    assert len(await runtime["host"].list(sid)) == 1


async def test_worker_finish_triggers_main_report_turn(runtime, script, conductor):
    """Condition: main starts a worker whose final message is its summary.

    Expected: start_worker ends main's turn (one LLM call) with the generated
    reply; the worker is a child of main, and a follow-up main turn receives
    the worker report and posts the final reply.
    """
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL]), {"content": "UNREACHED"}],
        [{"content": "hello.txt was created."}],
    ]
    script.turns["information_digester"] = [{"content": "created hello.txt"}]
    sid = runtime["session"]["id"]

    reply = await conductor.send(sid, "make hello.txt")
    await conductor.drain()

    assert reply == _started(GOAL)
    assert script.llm_turns("main")[0] == 1
    [worker] = await _workers(runtime)
    main = await conductor.main_id(sid)
    assert worker["parent_id"] == main
    texts = [m["content"] for m in await runtime["host"].messages(main)]
    report = next(t for t in texts if isinstance(t, str) and "finished" in t)
    assert worker["id"] in report
    assert "created hello.txt" in report
    assert (await runtime["host"].get(main))["result"] == "hello.txt was created."


async def test_needs_input_answer_continues_worker(runtime, script, conductor):
    """Condition: a worker ends by asking a question; the answer is passed back.

    Expected: the report carries the question, and resume_worker on the
    ended worker re-runs its Information Digester with the answer.
    """
    script.queue["information_digester"] = [
        [{"content": "Which name should the file use? Name?"}],
        [{"content": "named it"}],
    ]
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL]), {"content": "started"}],
        [{"content": "Which name?"}],
    ]
    sid = runtime["session"]["id"]
    await conductor.send(sid, "go")
    await conductor.drain()
    [worker] = await _workers(runtime)
    main = await conductor.main_id(sid)
    assert "Name?" in str(await runtime["host"].messages(main))

    script.queue["main"] = [
        [
            _call("resume_worker", worker_id=worker["id"], message="bob"),
            {"content": "ok"},
        ],
        [{"content": "Done: named it."}],
    ]
    await conductor.send(sid, "bob")
    await conductor.drain()

    worker_texts = str(await runtime["host"].messages(worker["id"]))
    assert "bob" in worker_texts
    assert (await runtime["host"].get(main))["result"] == "Done: named it."


async def test_user_message_interrupts_and_auto_resumes_worker(
    runtime, script, conductor
):
    """Condition: a user message arrives while a worker streams.

    Expected: the worker is interrupt-paused for the main turn, auto-resumed
    after it, and then finishes.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goals=[GOAL]), {"content": "s"}]]
    # Long enough to still be streaming when the user message arrives.
    script.turns["information_digester"] = [
        {"content": "word " * 150, "chunk_delay": 0.02}
    ]
    await conductor.send(sid, "go")
    [worker] = await _workers(runtime)
    control, seen = conductor.control, {}
    interrupt = control.interrupt_session

    async def spy(session_id):
        seen["paused"] = await interrupt(session_id)
        return seen["paused"]

    control.interrupt_session = spy
    script.queue["main"] = [[{"content": "noted"}]]

    reply = await conductor.send(sid, "how is it going?")
    await conductor.drain()

    assert reply == "noted"
    assert seen["paused"] == [worker["id"]]
    assert (await runtime["host"].get(worker["id"]))["status"] == "done"


@pytest.mark.parametrize(
    ("tool", "args", "expected"),
    [
        ("pause_worker", {}, "error: no worker"),
        ("steer_worker", {"message": "m"}, "error: no worker"),
        ("cancel_worker", {}, "error: no worker"),
        ("resume_worker", {}, "error: no worker"),
    ],
)
async def test_worker_tools_reject_unknown_ids(
    runtime, script, conductor, tool, args, expected
):
    """Condition: a worker tool is called with an id main does not own.

    Expected: an error text, no exception.
    """
    script.queue["main"] = [[_call(tool, worker_id="nope", **args), {"content": "k"}]]
    sid = runtime["session"]["id"]
    await conductor.send(sid, "x")
    main = await conductor.main_id(sid)
    [result] = await _tool_results(runtime["host"], main)
    assert expected in str(result)


async def test_pause_holds_and_resume_releases_worker(runtime, script, conductor):
    """Condition: main holds a running worker, then a later turn resumes it.

    Expected: the hold survives auto-resume; resume_worker finishes the worker.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goals=[GOAL]), {"content": "s"}]]
    script.turns["information_digester"] = [SLOW]
    await conductor.send(sid, "go")
    [worker] = await _workers(runtime)
    wid = worker["id"]

    script.queue["main"] = [
        [_call("pause_worker", worker_id=wid), {"content": "held"}],
        [_call("list_workers"), {"content": "listed"}],
        [_call("resume_worker", worker_id=wid), {"content": "resumed"}],
    ]
    script.turns["main"] = [{"content": "reported"}]
    await conductor.send(sid, "pause it")
    await runtime["host"].wait_status(wid, "paused")
    row = await runtime["host"].get(wid)
    assert (row["status"], row["hold"]) == ("paused", 1)

    await conductor.send(sid, "status?")
    main = await conductor.main_id(sid)
    listing = (await _tool_results(runtime["host"], main))[-1]
    assert wid in str(listing)
    assert "paused" in str(listing)
    assert (await runtime["host"].get(wid))["status"] == "paused"

    await conductor.send(sid, "resume")
    await conductor.drain()
    assert (await runtime["host"].get(wid))["status"] == "done"


async def test_steer_and_cancel_worker(runtime, script, conductor):
    """Condition: main steers a running worker, then cancels it.

    Expected: the steer reaches the Information Digester; cancel ends it as cancelled,
    publishes worker.finished cancelled once, and no report turn follows.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goals=[GOAL]), {"content": "s"}]]
    # Long enough that the cancel always lands first.
    script.turns["information_digester"] = [
        {"content": "word " * 300, "chunk_delay": 0.02}
    ]
    await conductor.send(sid, "go")
    [worker] = await _workers(runtime)
    wid = worker["id"]

    script.queue["main"] = [
        [_call("steer_worker", worker_id=wid, message="use utf-8"), {"content": "k"}],
        [_call("cancel_worker", worker_id=wid), {"content": "cancelled"}],
    ]
    await conductor.send(sid, "use utf-8")
    await conductor.send(sid, "stop")
    await conductor.drain()

    row = await runtime["host"].get(wid)
    assert (row["status"], row["error"]) == ("cancelled", None)
    assert (await runtime["host"].get(await conductor.main_id(sid)))[
        "result"
    ] == "cancelled"
    events = await runtime["bus"].replay(sid)
    finished = [e["payload"] for e in events if e["type"] == "worker.finished"]
    assert [(p["worker_id"], p["status"]) for p in finished] == [(wid, "cancelled")]


OPEN = ("pending", "running", "paused", "interrupted")


async def _restarted_worker(runtime, script, conductor):
    """A worker and one subagent left ``interrupted`` (held) as after a restart."""
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL]), {"content": "s"}],
        [{"content": "reported"}],
    ]
    await conductor.send(sid, "go")
    await conductor.drain()
    [worker] = await _workers(runtime)
    wid = worker["id"]
    orphan = await host.create(sid, "task_executor", parent_id=wid, worker_id=wid)
    for aid in (wid, orphan):
        await host.set_status(aid, "interrupted")
        await host.pause(aid, hold=True)
    return sid, wid, orphan


async def _open_agents(host, sid):
    rows = await host.list(sid)
    return [r["id"] for r in rows if r["status"] in OPEN or host.live(r["id"])]


async def _main_text(runtime, conductor, sid):
    main = await conductor.main_id(sid)
    return str(await runtime["host"].messages(main))


async def test_resume_worker_continues_interrupted_worker(runtime, script, conductor):
    """Condition: main resumes a worker a restart left interrupted, no message.

    Expected: the Information Digester runs again with the default message, its orphaned
    subagent is cancelled, and a report turn follows.
    """
    sid, wid, orphan = await _restarted_worker(runtime, script, conductor)
    script.turns["information_digester"] = [{"content": "finished after restart"}]
    script.queue["main"] = [
        [_call("resume_worker", worker_id=wid), {"content": "resuming"}],
        [{"content": "it is done"}],
    ]

    await conductor.send(sid, "continue please")
    await conductor.drain()

    host = runtime["host"]
    assert "Continue where you left off." in str(await host.messages(wid))
    assert (await host.get(wid))["status"] == "done"
    assert (await host.get(orphan))["status"] == "cancelled"
    assert "finished after restart" in await _main_text(runtime, conductor, sid)
    assert await _open_agents(host, sid) == []


async def test_continue_worker_watches_for_the_report_turn(runtime, script, conductor):
    """Condition: an interrupted worker is continued from outside main (API/UI).

    Expected: the Information Digester gets the message and main receives its report.
    """
    sid, wid, _ = await _restarted_worker(runtime, script, conductor)
    script.turns["information_digester"] = [{"content": "picked up again"}]
    script.queue["main"] = [[{"content": "relayed"}]]

    await conductor.continue_worker(sid, wid, "keep going")
    await conductor.drain()

    assert "keep going" in str(await runtime["host"].messages(wid))
    assert "picked up again" in await _main_text(runtime, conductor, sid)


async def test_cancel_worker_tool_cancels_restarted_tree(runtime, script, conductor):
    """Condition: main cancels a worker a restart left interrupted.

    Expected: the worker and its subagent end cancelled, nothing stays open,
    and no report turn follows main's own cancel.
    """
    sid, wid, orphan = await _restarted_worker(runtime, script, conductor)
    script.queue["main"] = [
        [_call("cancel_worker", worker_id=wid), {"content": "cancelled it"}]
    ]

    await conductor.send(sid, "drop it")
    await conductor.drain()

    host = runtime["host"]
    main = await conductor.main_id(sid)
    assert "cancelled" in str((await _tool_results(host, main))[-1])
    for aid in (wid, orphan):
        assert (await host.get(aid))["status"] == "cancelled"
    assert await _open_agents(host, sid) == []
    assert (await host.get(main))["result"] == "cancelled it"


async def _user_cancelled_worker(runtime, script, conductor, report_turn):
    """Start a slow worker, cancel it as the user (API/UI) and run the report.

    ``report_turn(worker_id)`` returns main's scripted report turn.

    Returns:
        ``(session id, worker id)``.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goals=[GOAL]), {"content": "s"}]]
    script.turns["information_digester"] = [
        {"content": "word " * 300, "chunk_delay": 0.02}
    ]
    await conductor.send(sid, "go")
    [worker] = await _workers(runtime)
    script.queue["main"] = [report_turn(worker["id"])]
    assert await conductor.cancel_worker(worker["id"], report=True) is True
    await conductor.drain()
    return sid, worker["id"]


async def test_user_cancel_report_turn_cannot_resume_or_restart(
    runtime, script, conductor
):
    """Condition: the user cancels a running worker; in the report turn main
    calls resume_worker on it and start_worker with the same goal.

    Expected: the report says the user cancelled it and not to resume or
    restart it; both calls are refused, the worker stays cancelled (marked
    durably on its row, shown by list_workers) and no new worker starts.
    """
    sid, wid = await _user_cancelled_worker(
        runtime,
        script,
        conductor,
        lambda wid: [
            _call("resume_worker", worker_id=wid, message="go on"),
            _call("start_worker", goals=[GOAL]),
            _call("list_workers"),
            {"content": "It was stopped."},
        ],
    )

    host = runtime["host"]
    main = await conductor.main_id(sid)
    text = await _main_text(runtime, conductor, sid)
    assert f"[worker {wid} cancelled by the user]" in text
    assert "Do not resume or restart it. Tell the user it was stopped." in text
    refused_resume, refused_start, listed = (await _tool_results(host, main))[-3:]
    assert refused_resume == (
        f"error: worker {wid} was cancelled by the user; do not resume or"
        " restart it unless the user asks"
    )
    assert str(refused_start).startswith("error:")
    assert (await host.get(main))["result"] == "It was stopped."
    row = await host.get(wid)
    assert (row["status"], row["error"]) == ("cancelled", "cancelled by the user")
    assert len(await _workers(runtime)) == 1
    assert await _open_agents(host, sid) == []
    assert f"{wid} [cancelled, by the user]" in listed


async def test_user_message_after_user_cancel_may_resume_the_worker(
    runtime, script, conductor
):
    """Condition: after a user cancel and its report turn, the user asks to
    continue and main calls resume_worker.

    Expected: the resume is allowed: the worker runs again, finishes and its
    report reaches main.
    """
    sid, wid = await _user_cancelled_worker(
        runtime, script, conductor, lambda _: [{"content": "It was stopped."}]
    )
    script.turns["information_digester"] = [{"content": "finished after all"}]
    script.queue["main"] = [
        [_call("resume_worker", worker_id=wid, message="continue"), {"content": "k"}],
        [{"content": "done now"}],
    ]
    await conductor.send(sid, "continue it")
    await conductor.drain()

    host = runtime["host"]
    main = await conductor.main_id(sid)
    assert f"worker {wid} continued" in await _tool_results(host, main)
    assert (await host.get(wid))["status"] == "done"
    assert "finished after all" in await _main_text(runtime, conductor, sid)


async def test_status_marks_stale_workers_until_cleaned_up(runtime, script, conductor):
    """Condition: list workers when one was left interrupted, then cancel it.

    Expected: the interrupted worker is marked stale and a hint line follows;
    after cancel_worker the mark and hint are gone.
    """
    sid, wid, _ = await _restarted_worker(runtime, script, conductor)
    script.queue["main"] = [
        [_call("list_workers"), {"content": "a"}],
        [
            _call("cancel_worker", worker_id=wid),
            _call("list_workers"),
            {"content": "b"},
        ],
    ]

    await conductor.send(sid, "status?")
    main = await conductor.main_id(sid)
    stale = str((await _tool_results(runtime["host"], main))[-1])
    await conductor.send(sid, "cancel it")
    clean = str((await _tool_results(runtime["host"], main))[-1])

    assert f"{wid} [interrupted, held, stale]" in stale
    assert "Stale workers above" in stale
    assert "resume_worker" in stale
    assert "cancel_worker" in stale
    assert f"{wid} [cancelled]" in clean
    assert "stale" not in clean.lower()


async def test_status_marks_ended_worker_with_open_subagents(
    runtime, script, conductor
):
    """Condition: a finished worker still has an interrupted subagent.

    Expected: it is marked as having dangling subagents, with the hint line;
    a clean finished worker has no hint.
    """
    sid, wid, orphan = await _restarted_worker(runtime, script, conductor)
    host = runtime["host"]
    await host.set_status(wid, "done")
    script.queue["main"] = [[_call("list_workers"), {"content": "a"}]]

    await conductor.send(sid, "status?")
    main = await conductor.main_id(sid)
    text = str((await _tool_results(host, main))[-1])
    await host.set_status(orphan, "done")
    script.queue["main"] = [[_call("list_workers"), {"content": "a"}]]
    await conductor.send(sid, "status?")
    clean = str((await _tool_results(host, main))[-1])

    assert "dangling subagents" in text
    assert "Stale workers above" in text
    assert "Stale workers above" not in clean


async def test_start_worker_refuses_duplicate_goal_and_says_to_wait(
    runtime, script, conductor
):
    """Condition: main starts a worker; next turn it starts the same goal again.

    Expected: the second call is refused (naming the running worker) and the
    turn goes on to a normal reply; only one worker exists.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL])],
        [_call("start_worker", goals=f"  {GOAL.upper()} "), {"content": "waiting"}],
    ]
    script.turns["information_digester"] = [SLOW]
    await conductor.send(sid, "go")
    assert await conductor.send(sid, "again") == "waiting"
    [worker] = await _workers(runtime)
    _, second = await _tool_results(runtime["host"], await conductor.main_id(sid))
    assert str(second).startswith("error:")
    assert worker["id"] in str(second)
    await conductor.drain()


async def test_resume_worker_refuses_a_running_worker(
    runtime, script, conductor, monkeypatch
):
    """Condition: worker A's report turn calls resume_worker on running worker B.

    Expected: an error pointing to steer_worker; B keeps running and ends done.
    """
    import tinycua.runtime.worker as worker_module

    runtime["host"].gate = LLMGate(2)  # B streams while main's report turn runs
    ids = iter(["information_digester-a", "information_digester-b"])
    monkeypatch.setattr(worker_module, "new_agent_id", lambda _role: next(ids))
    sid = runtime["session"]["id"]
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL, "Create bye.txt"])],
        [
            _call("resume_worker", worker_id="information_digester-b"),
            {"content": "a reported"},
        ],
    ]
    script.queue["information_digester"] = [
        [{"content": "done"}],
        [{"content": "word " * 300, "chunk_delay": 0.02}],
    ]
    await conductor.send(sid, "go")
    await runtime["host"].wait_status("information_digester-a", "done")
    await conductor.drain()
    main = await conductor.main_id(sid)
    refused = [
        r for r in await _tool_results(runtime["host"], main) if "steer" in str(r)
    ]
    assert len(refused) == 1
    assert str(refused[0]).startswith("error:")
    assert (await runtime["host"].get("information_digester-b"))["status"] == "done"


async def test_main_turn_stops_after_starting_a_worker(runtime, script, conductor):
    """Condition: one main turn calls start_worker and list_workers together.

    Expected: the turn ends right after start_worker (list_workers is not run,
    no further LLM call); the reply is the generated text; the next turn's
    tools work.
    """
    sid = runtime["session"]["id"]
    calls = [
        {"name": "start_worker", "arguments": {"goals": [GOAL]}},
        {"name": "list_workers", "arguments": {}},
    ]
    script.queue["main"] = [
        [{"content": "", "tool_calls": calls}, {"content": "UNREACHED"}],
        [_call("list_workers"), {"content": "listed"}],
    ]
    script.turns["information_digester"] = [SLOW]
    assert await conductor.send(sid, "go") == _started(GOAL)
    main = await conductor.main_id(sid)
    started, skipped = await _tool_results(runtime["host"], main)
    assert str(started).startswith("started worker information_digester-")
    assert "not run" in str(skipped)
    assert script.llm_turns("main") == [1]
    last = (await runtime["host"].messages(main))[-1]
    assert last == {"role": "assistant", "content": _started(GOAL)}

    assert await conductor.send(sid, "status?") == "listed"
    assert str((await _tool_results(runtime["host"], main))[-1]).startswith("Workers:")
    await conductor.drain()


@pytest.mark.parametrize(
    ("limit", "goals", "started"),
    [
        (1, [GOAL, "Create bye.txt"], 0),
        (2, [GOAL, "Create bye.txt"], 2),
        (1, GOAL, 1),
        (2, [GOAL, "  "], 0),
        (2, [GOAL, f" {GOAL.upper()}"], 0),
    ],
)
async def test_start_worker_goals_and_cap(
    runtime, script, conductor, limit, goals, started
):
    """Condition: start_worker with goals under a max_parallel_llm cap.

    Expected: within the cap all goals start and the turn ends; over the cap,
    a blank goal or a repeated goal is an error, nothing starts and the turn
    goes on; a plain string is one goal.
    """
    runtime["host"].gate.set_limit(limit)
    sid = runtime["session"]["id"]
    script.queue["main"] = [
        [_call("start_worker", goals=goals), {"content": "not started"}]
    ]
    script.turns["information_digester"] = [SLOW]
    reply = await conductor.send(sid, "go")
    assert len(await _workers(runtime)) == started
    if started:
        assert reply == _started(*([goals] if isinstance(goals, str) else goals))
    else:
        assert reply == "not started"
        (error,) = await _tool_results(runtime["host"], await conductor.main_id(sid))
        assert str(error).startswith("error:")
    if limit == 1 and not started:
        assert "at most 1 worker" in str(error)
    await conductor.drain()


async def test_active_worker_counts_toward_the_cap(runtime, script, conductor):
    """Condition: cap 1, a worker is running, main starts another goal.

    Expected: refused naming the limit; still one worker.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL])],
        [_call("start_worker", goals=["Create bye.txt"]), {"content": "later"}],
    ]
    script.turns["information_digester"] = [SLOW]
    await conductor.send(sid, "go")
    assert await conductor.send(sid, "and bye") == "later"
    error = (await _tool_results(runtime["host"], await conductor.main_id(sid)))[-1]
    assert "at most 1 worker" in str(error)
    assert len(await _workers(runtime)) == 1
    await conductor.drain()


async def test_start_worker_description_states_the_cap(runtime, conductor):
    """Condition: the LLM gate allows 3 parallel calls.

    Expected: main's start_worker description says up to 3 workers at once.
    """
    runtime["host"].gate.set_limit(3)
    sid = runtime["session"]["id"]
    spec = await conductor._main_spec(sid, await conductor.main_id(sid))
    tool = next(t for t in spec.tools if t.name == "start_worker")
    assert "up to 3 worker(s) at once" in tool.description


async def test_main_status_block_names_the_working_folder(runtime, script, conductor):
    """Condition: one main turn.

    Expected: main's system prompt names the session's working folder and
    tells it to give workers paths relative to it.
    """
    script.turns["main"] = [{"content": "Hello!"}]
    await conductor.send(runtime["session"]["id"], "hi")

    system = script.clients[-1].calls[0][0]["content"]
    assert f"Working folder: {runtime['session']['workdir']}" in system
    assert "relative to the working folder" in system


async def _worker_with_chain_agent(runtime, script, conductor):
    """A running worker plus a running Task Executor working for it."""
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goals=[GOAL]), {"content": "s"}]]
    script.turns["information_digester"] = [
        {"content": "word " * 300, "chunk_delay": 0.02}
    ]
    script.turns["task_executor"] = [{"content": "word " * 300, "chunk_delay": 0.02}]
    await conductor.send(sid, "go")
    [worker] = await _workers(runtime)
    wid = worker["id"]
    eid = await host.create(sid, "task_executor", parent_id=wid, worker_id=wid)
    await host.start(
        eid, AgentSpec("task_executor", "sys"), [{"role": "user", "content": "do"}]
    )
    return sid, wid, eid


async def test_main_controls_an_agent_working_for_its_worker(
    runtime, script, conductor
):
    """Condition: a worker's Task Executor is running; main steers it, holds it,
    resumes it, tries to cancel it, and steers the worker itself.

    Expected: the steer reaches the executor's transcript and the result names
    it; the hold survives main's turn; resume releases it; cancel is refused and
    names the worker; the worker steer says the worker is waiting for the
    executor and names it.
    """
    host = runtime["host"]
    sid, wid, eid = await _worker_with_chain_agent(runtime, script, conductor)
    script.queue["main"] = [
        [
            _call("steer_worker", worker_id=eid, message="skip the screenshots"),
            _call("pause_worker", worker_id=eid),
            _call("cancel_worker", worker_id=eid),
            _call("steer_worker", worker_id=wid, message="hurry"),
            {"content": "done"},
        ],
        [_call("resume_worker", worker_id=eid), {"content": "resumed"}],
    ]
    await conductor.send(sid, "nudge the executor")
    main = await conductor.main_id(sid)
    steer, pause, cancel, worker_steer = (await _tool_results(host, main))[-4:]
    assert eid in steer
    assert "queued" in steer
    assert pause == f"agent {eid} held"
    assert cancel.startswith("error:")
    assert wid in cancel
    assert eid in worker_steer
    row = await host.get(eid)
    assert (row["status"], row["hold"]) == ("paused", 1)

    await conductor.send(sid, "let it go on")
    assert (await _tool_results(host, main))[-1] == f"agent {eid} resumed"
    await host.wait(eid)
    texts = [str(m["content"]) for m in await host.messages(eid)]
    assert any("skip the screenshots" in t for t in texts)
    script.turns["main"] = [{"content": "reported"}]
    await conductor.cancel_worker(wid)
    await conductor.drain()


async def test_over_cap_goals_are_told_to_combine_without_dropping_parts(
    runtime, script, conductor
):
    """Condition: cap 1, no active worker, main asks for two goals at once.
    Expected: nothing starts; the error tells main to put both into one goal
    keeping every requirement (exp4: a 9B main dropped the frontend instead)."""
    sid = runtime["session"]["id"]
    script.queue["main"] = [
        [_call("start_worker", goals=["backend", "frontend"]), {"content": "k"}]
    ]
    await conductor.send(sid, "go")
    (error,) = await _tool_results(runtime["host"], await conductor.main_id(sid))
    assert not await _workers(runtime)
    assert "one goal" in error
    assert "every requirement" in error


def _ask(call_id, question="Which name?"):
    options = [{"label": "a.txt"}, {"label": "b.txt"}]
    arguments = {"questions": [{"question": question, "options": options}]}
    return {
        "content": "",
        "tool_calls": [{"id": call_id, "name": "ask_user", "arguments": arguments}],
    }


async def _pending_questions(conductor, sid):
    for _ in range(300):
        rows = conductor.questions.list(sid)
        if rows:
            return rows
        await asyncio.sleep(0.01)
    raise AssertionError("no pending ask_user call")


async def test_chat_message_answers_mains_pending_question(runtime, script, conductor):
    """Condition: main waits on its own ask_user call; the user sends a chat
    message.

    Expected: the message is main's tool result, send returns None, and no
    second main turn starts.
    """
    script.queue["main"] = [[_ask("m1"), {"content": "Using c.txt."}]]
    sid = runtime["session"]["id"]
    first = asyncio.create_task(conductor.send(sid, "make a file"))
    [row] = await _pending_questions(conductor, sid)
    main = await conductor.main_id(sid)
    assert row["agent_run_id"] == main

    assert await conductor.send(sid, "call it c.txt") is None
    assert await first == "Using c.txt."
    await conductor.drain()
    assert script.llm_turns("main") == [2]
    messages = await runtime["host"].messages(main)
    results = [m["content"] for m in messages if m["role"] == "tool_result"]
    assert results == [
        "The user answered in chat instead of choosing options:\ncall it c.txt"
    ]
    users = [m["content"] for m in messages if m["role"] == "user"]
    assert users == ["make a file"]


async def test_subagent_answer_reaches_only_the_subagent(runtime, script, conductor):
    """Condition: a worker's Information Digester asks; the user answers it.

    Expected: the answer is only the Digester's tool result; main gets no turn
    for it (its only later turn is the worker report).
    """
    script.queue["main"] = [
        [_call("start_worker", goals=[GOAL]), {"content": "UNREACHED"}],
        [{"content": "reported"}],
    ]
    script.queue["information_digester"] = [
        [_ask("d1", "Which file?"), {"content": "created a.txt"}]
    ]
    sid = runtime["session"]["id"]
    await conductor.send(sid, "make a file")
    [row] = await _pending_questions(conductor, sid)
    [worker] = await _workers(runtime)
    assert row["agent_run_id"] == worker["id"]
    assert script.llm_turns("main") == [1]

    assert await conductor.questions.answer("d1", [{"choices": [0]}]) is True
    await conductor.drain()
    main = await conductor.main_id(sid)
    assert script.llm_turns("main") == [1, 1]
    assert "Which file?" not in str(await runtime["host"].messages(main))
    assert "Which file?" in str(await runtime["host"].messages(worker["id"]))
