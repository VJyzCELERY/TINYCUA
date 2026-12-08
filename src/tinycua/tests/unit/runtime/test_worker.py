"""Tests for the Digester worker loop and its delegation tools (runtime/worker.py)."""

import asyncio

import pytest

from tinycua.roles import RoleContext, RoleError
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.work import WorkStore
from tinycua.runtime.worker import Workers

GOAL = "Add TOML support to the config loader"


class AllowAll:
    """Approvals stand-in whose guard never blocks."""

    def guard(self, session_id, *, sandboxed):
        async def before_tool(ctx, call):
            return None

        return before_tool


@pytest.fixture
async def workers(runtime, tmp_path):
    db = runtime["db"]
    ctx = RoleContext(
        db=db,
        session=runtime["session"],
        data_dir=tmp_path / "data",
        approvals=AllowAll(),
        changes=ChangeLog(db, tmp_path / "data" / "blobs"),
    )

    async def contexts(_session_id):
        return ctx

    return Workers(runtime["host"], contexts, WorkStore(db))


def _call(name, **arguments):
    return {"content": "", "tool_calls": [{"name": name, "arguments": arguments}]}


async def _start(runtime, workers, script, *turns):
    script.turns["digester"] = [*turns, {"content": "all done"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    outcome = await workers.wait(wid)
    return main, wid, outcome


async def _tool_results(host, aid):
    return [
        m["content"] for m in await host.messages(aid) if m["role"] == "tool_result"
    ]


async def _children(host, sid, wid, role):
    rows = await host.list(sid)
    return [r for r in rows if r["role"] == role and r["parent_id"] == wid]


async def _finished_events(runtime):
    events = await runtime["bus"].replay(runtime["session"]["id"])
    return [e for e in events if e["type"] == "worker.finished"]


async def test_start_worker_stores_goal_and_digester_row(runtime, workers, script):
    """Condition: start a worker under a main agent.

    Expected: digester row is its own worker, child of main; goal v1 stored and
    sent as the first user message.
    """
    main, wid, _ = await _start(runtime, workers, script)
    host = runtime["host"]
    row = await host.get(wid)
    assert (row["role"], row["worker_id"], row["parent_id"]) == ("digester", wid, main)
    assert await WorkStore(runtime["db"]).current_goal(wid) == GOAL
    assert (await host.messages(wid))[0] == {"role": "user", "content": GOAL}


async def test_find_facts_runs_one_fact_finder_per_question(runtime, workers, script):
    """Condition: digester asks two questions.

    Expected: two fact finders under the worker, briefs hold goal + question,
    the tool result lists both ids and answers.
    """
    script.turns["fact_finder"] = [{"content": "uses tomllib"}]
    _, wid, _ = await _start(
        runtime, workers, script, _call("find_facts", questions=["Q one?", "Q two?"])
    )
    host = runtime["host"]
    finders = await _children(host, runtime["session"]["id"], wid, "fact_finder")
    assert len(finders) == 2
    firsts = [(await host.messages(f["id"]))[0]["content"] for f in finders]
    assert all(GOAL in text for text in firsts)
    assert sorted(t.rsplit("\n", 1)[-1] for t in firsts) == ["Q one?", "Q two?"]
    assert all(f["worker_id"] == wid for f in finders)
    (result,) = await _tool_results(host, wid)
    assert all(f["id"] in result for f in finders)
    assert result.count("uses tomllib") == 2


async def test_draft_tasks_chains_drafter_then_assessor(runtime, workers, script):
    """Condition: digester asks for a draft.

    Expected: assessor brief holds the goal and the draft; result has both
    answers and both ids.
    """
    script.turns["drafter"] = [{"content": "1. parse toml 2. test it"}]
    script.turns["assessor"] = [{"content": "READY looks complete"}]
    _, wid, _ = await _start(
        runtime, workers, script, _call("draft_tasks", brief="plan the loader")
    )
    host, sid = runtime["host"], runtime["session"]["id"]
    (drafter,) = await _children(host, sid, wid, "drafter")
    (assessor,) = await _children(host, sid, wid, "assessor")
    review_brief = (await host.messages(assessor["id"]))[0]["content"]
    assert GOAL in review_brief
    assert "1. parse toml 2. test it" in review_brief
    (result,) = await _tool_results(host, wid)
    for text in (drafter["id"], assessor["id"], "parse toml", "READY looks complete"):
        assert text in result


async def test_execute_task_chains_executor_then_reviewer(
    runtime, workers, script, tmp_path
):
    """Condition: digester executes an existing task; executor writes a file.

    Expected: task in_progress, reviewer brief holds goal, task, executor report
    and the automatically listed changed file; result has both answers and ids.
    """
    store = WorkStore(runtime["db"])
    script.turns["executor"] = [
        _call("write", path="loader.py", content="import tomllib\n"),
        {"content": "wrote loader.py"},
    ]
    script.turns["reviewer"] = [{"content": "APPROVED"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    script.turns["digester"] = [{"content": "wait"}]
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(wid)
    (task_id,) = await store.create_tasks(wid, [{"title": "Write loader"}])
    script.turns["digester"] = [
        _call("execute_task", task_id=task_id, instructions="use tomllib"),
        {"content": "ok"},
    ]
    await workers.continue_worker(wid, "go on")
    await workers.wait(wid)
    host, sid = runtime["host"], runtime["session"]["id"]
    (executor,) = await _children(host, sid, wid, "executor")
    (reviewer,) = await _children(host, sid, wid, "reviewer")
    assert (tmp_path / "loader.py").read_text() == "import tomllib\n"
    brief = (await host.messages(reviewer["id"]))[0]["content"]
    for text in (GOAL, "Write loader", "wrote loader.py", "loader.py"):
        assert text in brief
    (task,) = await store.list_tasks(wid)
    assert task["status"] == "in_progress"
    (result,) = await _tool_results(host, wid)
    for text in (executor["id"], reviewer["id"], "wrote loader.py", "APPROVED"):
        assert text in result
    assert "files changed: loader.py" in brief
    assert "files changed: loader.py" in result


async def test_sandboxed_subagent_result_lists_sandbox_files(
    runtime, workers, script, tmp_path
):
    """Condition: a fact finder writes a scratch file in its sandbox.

    Expected: its delegated result lists that file as sandbox-only, and the
    real workdir is unchanged.
    """
    script.turns["fact_finder"] = [
        _call("write", path="notes.md", content="n\n"),
        {"content": "found it"},
    ]
    _, wid, _ = await _start(
        runtime, workers, script, _call("find_facts", questions=["Q?"])
    )
    (result,) = await _tool_results(runtime["host"], wid)
    assert "files changed (sandbox only): notes.md" in result
    assert not (tmp_path / "notes.md").exists()


async def test_execute_task_unknown_task_returns_error(runtime, workers, script):
    """Condition: task id not owned by the worker.

    Expected: error text and no executor started.
    """
    _, wid, _ = await _start(
        runtime, workers, script, _call("execute_task", task_id=99, instructions="x")
    )
    host = runtime["host"]
    (result,) = await _tool_results(host, wid)
    assert result.startswith("error:")
    assert await _children(host, runtime["session"]["id"], wid, "executor") == []


async def test_final_message_is_the_worker_report(runtime, workers, script):
    """Condition: the digester's loop ends with a plain answer (no report tool).

    Expected: worker.finished done with its final message as summary.
    """
    _, wid, outcome = await _start(runtime, workers, script)
    (event,) = await _finished_events(runtime)
    assert event["payload"] == {
        "worker_id": wid,
        "status": "done",
        "summary": "all done",
    }
    assert outcome == event["payload"]


async def test_digester_failure_publishes_failed(runtime, workers, script):
    """Condition: the digester's LLM call fails.

    Expected: worker.finished failed with the error as summary.
    """
    script.turns["digester"] = [{"fail": "model down"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    outcome = await workers.wait(wid)
    assert outcome["status"] == "failed"
    assert "model down" in outcome["summary"]


ROLE_TOOLS = {
    "digester": {
        "set_goal",
        "update_goal",
        "record_fact",
        "list_facts",
        "create_tasks",
        "list_tasks",
        "update_task",
        "list_agents",
        "read_transcript",
        "search_transcripts",
        "ask_agent",
        "find_facts",
        "draft_tasks",
        "execute_task",
    },
    "fact_finder": {"record_fact", "list_facts"},
    "executor": {"record_fact", "list_facts"},
    "drafter": {"record_fact", "list_facts"},
    "assessor": {"record_fact", "list_facts"},
    "reviewer": {"record_fact", "list_facts"},
}
EXTRA = set().union(*ROLE_TOOLS.values())


@pytest.mark.parametrize("role", sorted(ROLE_TOOLS))
async def test_spec_for_rebuilds_role_spec_with_worker_tools(runtime, workers, role):
    """Condition: an existing agent row of each worker role.

    Expected: spec of that role with exactly its worker tools beyond role tools,
    and no report tool.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await host.create(sid, role, worker_id="digester-w1")
    spec = await workers.spec_for(aid)
    assert spec.role == role
    assert {t.name for t in spec.tools} & EXTRA == ROLE_TOOLS[role]
    assert "finish" not in {t.name for t in spec.tools}


async def test_start_worker_rejects_blank_goal_and_unbuildable_digester(
    runtime, workers
):
    """Condition: blank goal; then the sandbox is unavailable.

    Expected: ValueError without a row; RoleError with the digester row failed.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    with pytest.raises(ValueError, match="goal is empty"):
        await workers.start_worker(sid, "  ", None)
    assert await host.list(sid) == []
    (await workers.contexts(sid)).sandbox_unavailable = "bwrap is not installed"
    with pytest.raises(RoleError, match="bwrap"):
        await workers.start_worker(sid, GOAL, None)
    (row,) = await host.list(sid)
    assert row["status"] == "failed"
    assert "bwrap is not installed" in row["error"]


async def test_failed_subagent_comes_back_as_error_text(runtime, workers, script):
    """Condition: the fact finder's model call fails.

    Expected: the find_facts result carries an error line for it.
    """
    script.turns["fact_finder"] = [{"fail": "model down"}]
    _, wid, _ = await _start(
        runtime, workers, script, _call("find_facts", questions=["Q?"])
    )
    (result,) = await _tool_results(runtime["host"], wid)
    assert "error: fact_finder failed" in result
    assert "model down" in result


async def test_continue_worker_cancels_orphaned_subagents(runtime, workers, script):
    """Condition: a restart left a subagent interrupted under an ended worker.

    Expected: continuing the worker marks that orphan cancelled (its delegating
    tool call is gone); finished subagents keep their status.
    """
    _, wid, _ = await _start(runtime, workers, script)
    host, sid = runtime["host"], runtime["session"]["id"]
    orphan = await host.create(sid, "reviewer", parent_id=wid, worker_id=wid)
    await host.set_status(orphan, "interrupted")
    done = await host.create(sid, "executor", parent_id=wid, worker_id=wid)
    await host.set_status(done, "done")

    await workers.continue_worker(wid, "go on")
    await workers.wait(wid)

    assert (await host.get(orphan))["status"] == "cancelled"
    assert (await host.get(done))["status"] == "done"


async def test_agent_rows_record_their_sandbox_dir(runtime, workers, script, tmp_path):
    """Condition: a worker delegates to a sandboxed and a real-workdir agent.

    Expected: sandboxed rows (digester, fact finder) store their sandbox upper
    directory, also in their agent.created event; the executor stores none.
    """
    store = WorkStore(runtime["db"])
    script.turns["digester"] = [{"content": "wait"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(wid)
    (task_id,) = await store.create_tasks(wid, [{"title": "t"}])
    script.turns["digester"] = [
        _call("find_facts", questions=["Q?"]),
        _call("execute_task", task_id=task_id, instructions="x"),
        {"content": "ok"},
    ]
    await workers.continue_worker(wid, "go")
    await workers.wait(wid)

    host, sid = runtime["host"], runtime["session"]["id"]
    sandboxes = tmp_path / "data" / "sandboxes"
    (finder,) = await _children(host, sid, wid, "fact_finder")
    (executor,) = await _children(host, sid, wid, "executor")
    assert (await host.get(wid))["sandbox_dir"] == str(sandboxes / wid / "upper")
    assert finder["sandbox_dir"] == str(sandboxes / finder["id"] / "upper")
    assert executor["sandbox_dir"] is None
    events = await runtime["bus"].replay(sid)
    created = next(
        e
        for e in events
        if e["type"] == "agent.created" and e["agent_run_id"] == finder["id"]
    )
    assert created["payload"]["sandbox_dir"] == finder["sandbox_dir"]


async def _open_agents(host, sid):
    """Agents left running, paused or interrupted, or still live."""
    return [
        r["id"]
        for r in await host.list(sid)
        if r["status"] in ("pending", "running", "paused", "interrupted")
        or host.live(r["id"])
    ]


async def test_cancel_worker_cancels_live_subagent_and_digester(
    runtime, workers, script
):
    """Condition: the worker is waiting on a slow FactFinder when it is cancelled.

    Expected: the FactFinder and the Digester both end ``cancelled``, nothing
    of the session stays live or open, and one ``worker.finished`` event says
    ``cancelled``.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["fact_finder"] = [{"content": "word " * 300, "chunk_delay": 0.02}]
    script.turns["digester"] = [_call("find_facts", questions=["q?"])]
    main = await host.create(sid, "main")
    wid = await workers.start_worker(sid, GOAL, main)
    while not await _children(host, sid, wid, "fact_finder"):
        await asyncio.sleep(0.01)

    assert await workers.cancel_worker(wid) is True

    (finder,) = await _children(host, sid, wid, "fact_finder")
    assert finder["status"] == "cancelled"
    assert (await host.get(wid))["status"] == "cancelled"
    assert await _open_agents(host, sid) == [main]  # main was only created
    (event,) = await _finished_events(runtime)
    assert event["payload"]["status"] == "cancelled"
    assert event["payload"]["summary"]


async def test_cancel_worker_marks_stopped_tree_cancelled(runtime, workers, script):
    """Condition: after a restart the worker and one subagent are interrupted.

    Expected: both become ``cancelled`` (a finished subagent keeps its status),
    one ``worker.finished`` cancelled event; cancelling again does nothing.
    """
    _, wid, _ = await _start(runtime, workers, script)
    host, sid = runtime["host"], runtime["session"]["id"]
    orphan = await host.create(sid, "executor", parent_id=wid, worker_id=wid)
    done = await host.create(sid, "reviewer", parent_id=wid, worker_id=wid)
    await host.set_status(done, "done")
    for aid in (wid, orphan):
        await host.set_status(aid, "interrupted")
    before = len(await _finished_events(runtime))

    assert await workers.cancel_worker(wid) is True
    assert await workers.cancel_worker(wid) is False

    statuses = [(await host.get(a))["status"] for a in (wid, orphan, done)]
    assert statuses == ["cancelled", "cancelled", "done"]
    events = (await _finished_events(runtime))[before:]
    assert [e["payload"] for e in events] == [
        {"worker_id": wid, "status": "cancelled", "summary": "cancelled"}
    ]
