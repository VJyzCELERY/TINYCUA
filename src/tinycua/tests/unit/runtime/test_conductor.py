"""Tests for the session conductor: main-agent turns and worker control."""

import pytest

from tinycua.roles import RoleContext
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.conductor import Conductor
from tinycua.runtime.control import SessionControl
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


@pytest.fixture
async def conductor(runtime, tmp_path):
    db, host = runtime["db"], runtime["host"]
    ctx = RoleContext(
        db=db,
        session=runtime["session"],
        data_dir=tmp_path / "data",
        approvals=AllowAll(),
        changes=ChangeLog(db, tmp_path / "data" / "blobs"),
    )

    async def contexts(_session_id):
        return ctx

    workers = Workers(host, contexts, WorkStore(db))
    return Conductor(host, workers, SessionControl(host))


async def _tool_results(host, aid):
    return [
        m["content"] for m in await host.messages(aid) if m["role"] == "tool_result"
    ]


async def _workers(runtime):
    rows = await runtime["host"].list(runtime["session"]["id"])
    return [r for r in rows if r["role"] == "digester"]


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

    Expected: the worker is a child of main, and a follow-up main turn receives
    the worker report and posts the final reply.
    """
    script.queue["main"] = [
        [_call("start_worker", goal=GOAL), {"content": "Working on it."}],
        [{"content": "hello.txt was created."}],
    ]
    script.turns["digester"] = [{"content": "created hello.txt"}]
    sid = runtime["session"]["id"]

    reply = await conductor.send(sid, "make hello.txt")
    await conductor.drain()

    assert reply == "Working on it."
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
    ended worker re-runs its digester with the answer.
    """
    script.queue["digester"] = [
        [{"content": "Which name should the file use? Name?"}],
        [{"content": "named it"}],
    ]
    script.queue["main"] = [
        [_call("start_worker", goal=GOAL), {"content": "started"}],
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

    digester_texts = str(await runtime["host"].messages(worker["id"]))
    assert "bob" in digester_texts
    assert (await runtime["host"].get(main))["result"] == "Done: named it."


async def test_user_message_interrupts_and_auto_resumes_worker(
    runtime, script, conductor
):
    """Condition: a user message arrives while a worker streams.

    Expected: the worker is interrupt-paused for the main turn, auto-resumed
    after it, and then finishes.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goal=GOAL), {"content": "s"}]]
    # Long enough to still be streaming when the user message arrives.
    script.turns["digester"] = [{"content": "word " * 150, "chunk_delay": 0.02}]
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
    script.queue["main"] = [[_call("start_worker", goal=GOAL), {"content": "s"}]]
    script.turns["digester"] = [SLOW]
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

    Expected: the steer reaches the digester; cancel ends it as cancelled and
    no report turn follows.
    """
    sid = runtime["session"]["id"]
    script.queue["main"] = [[_call("start_worker", goal=GOAL), {"content": "s"}]]
    # Long enough that the cancel always lands first.
    script.turns["digester"] = [{"content": "word " * 300, "chunk_delay": 0.02}]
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

    assert (await runtime["host"].get(wid))["status"] == "cancelled"
    assert (await runtime["host"].get(await conductor.main_id(sid)))[
        "result"
    ] == "cancelled"
