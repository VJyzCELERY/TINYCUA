"""Tests for the Digester worker loop and its delegation tools (runtime/worker.py)."""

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
    and changed file; result has both answers and ids.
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


async def test_finish_needs_input_publishes_question(runtime, workers, script):
    """Condition: digester calls finish(needs_input) then stops.

    Expected: one worker.finished event with status and question; row done with
    the summary as result.
    """
    _, wid, outcome = await _start(
        runtime,
        workers,
        script,
        _call(
            "finish", status="needs_input", summary="blocked", question="Which file?"
        ),
    )
    (event,) = await _finished_events(runtime)
    expected = {
        "worker_id": wid,
        "status": "needs_input",
        "summary": "blocked",
        "question": "Which file?",
    }
    assert event["payload"] == expected
    assert outcome == expected
    row = await runtime["host"].get(wid)
    assert (row["status"], row["result"]) == ("done", "blocked")


async def test_finish_failed_marks_row_failed(runtime, workers, script):
    """Condition: digester calls finish(failed).

    Expected: row failed with the summary; event status failed.
    """
    _, wid, _ = await _start(
        runtime, workers, script, _call("finish", status="failed", summary="no access")
    )
    (event,) = await _finished_events(runtime)
    assert (event["payload"]["status"], event["payload"]["summary"]) == (
        "failed",
        "no access",
    )
    row = await runtime["host"].get(wid)
    assert (row["status"], row["result"]) == ("failed", "no access")


@pytest.mark.parametrize(
    "arguments",
    [
        {"status": "maybe", "summary": "x"},
        {"status": "done", "summary": " "},
        {"status": "needs_input", "summary": "x"},
    ],
)
async def test_finish_rejects_invalid_arguments(runtime, workers, script, arguments):
    """Condition: unknown status, blank summary, needs_input without question.

    Expected: error text; the loop end is then treated as done.
    """
    _, wid, _ = await _start(runtime, workers, script, _call("finish", **arguments))
    (result,) = await _tool_results(runtime["host"], wid)
    assert result.startswith("error:")
    (event,) = await _finished_events(runtime)
    assert event["payload"]["status"] == "done"


async def test_loop_end_without_finish_publishes_done(runtime, workers, script):
    """Condition: digester just answers.

    Expected: worker.finished done with its final message as summary.
    """
    _, wid, outcome = await _start(runtime, workers, script)
    (event,) = await _finished_events(runtime)
    assert event["payload"] == {
        "worker_id": wid,
        "status": "done",
        "summary": "all done",
        "question": None,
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
        "finish",
    },
    "fact_finder": {"record_fact", "list_facts"},
    "executor": {"record_fact", "list_facts"},
    "drafter": set(),
    "assessor": set(),
    "reviewer": set(),
}
EXTRA = set().union(*ROLE_TOOLS.values())


@pytest.mark.parametrize("role", sorted(ROLE_TOOLS))
async def test_spec_for_rebuilds_role_spec_with_worker_tools(runtime, workers, role):
    """Condition: an existing agent row of each worker role.

    Expected: spec of that role with exactly its worker tools beyond role tools.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await host.create(sid, role, worker_id="digester-w1")
    spec = await workers.spec_for(aid)
    assert spec.role == role
    assert {t.name for t in spec.tools} & EXTRA == ROLE_TOOLS[role]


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
