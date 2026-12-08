"""Tests for the Information Digester worker loop and its delegation tools."""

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
    script.turns["information_digester"] = [*turns, {"content": "all done"}]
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


async def test_start_worker_stores_goal_and_information_digester_row(
    runtime, workers, script
):
    """Condition: start a worker under a main agent.

    Expected: Information Digester row is its own worker, child of main; goal v1
    stored and sent as the first user message.
    """
    main, wid, _ = await _start(runtime, workers, script)
    host = runtime["host"]
    row = await host.get(wid)
    assert (row["role"], row["worker_id"], row["parent_id"]) == (
        "information_digester",
        wid,
        main,
    )
    assert await WorkStore(runtime["db"]).current_goal(wid) == GOAL
    assert (await host.messages(wid))[0] == {"role": "user", "content": GOAL}


async def test_find_facts_runs_one_fact_finder_per_question(runtime, workers, script):
    """Condition: information_digester asks two questions.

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


async def test_draft_tasks_chains_task_analyzer_then_task_assessor(
    runtime, workers, script
):
    """Condition: information_digester asks for a draft.

    Expected: the task_assessor is a child of the task_analyzer; its brief holds
    the goal and the draft; result has both answers and both ids.
    """
    script.turns["task_analyzer"] = [{"content": "1. parse toml 2. test it"}]
    script.turns["task_assessor"] = [{"content": "READY looks complete"}]
    _, wid, _ = await _start(
        runtime, workers, script, _call("draft_tasks", brief="plan the loader")
    )
    host, sid = runtime["host"], runtime["session"]["id"]
    (task_analyzer,) = await _children(host, sid, wid, "task_analyzer")
    (task_assessor,) = await _children(host, sid, task_analyzer["id"], "task_assessor")
    review_brief = (await host.messages(task_assessor["id"]))[0]["content"]
    assert GOAL in review_brief
    assert "1. parse toml 2. test it" in review_brief
    (result,) = await _tool_results(host, wid)
    for text in (
        task_analyzer["id"],
        task_assessor["id"],
        "parse toml",
        "READY looks complete",
    ):
        assert text in result


async def test_execute_task_chains_task_executor_then_result_reviewer(
    runtime, workers, script, tmp_path
):
    """Condition: Information Digester executes a task; Task Executor writes a file.

    Expected: the Result Reviewer is a child of the Task Executor; its brief
    holds goal, task, Task Executor report and the automatically listed changed
    file; the reviewer approves by finishing, so the task is done and the
    result says APPROVED with both answers and ids.
    """
    store = WorkStore(runtime["db"])
    script.turns["task_executor"] = [
        _call("write", path="loader.py", content="import tomllib\n"),
        {"content": "wrote loader.py"},
    ]
    script.turns["result_reviewer"] = [{"content": "APPROVED"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    script.turns["information_digester"] = [{"content": "wait"}]
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(wid)
    (task_id,) = await store.create_tasks(wid, [{"title": "Write loader"}])
    script.turns["information_digester"] = [
        _call("execute_task", task_id=task_id, instructions="use tomllib"),
        {"content": "ok"},
    ]
    await workers.continue_worker(wid, "go on")
    await workers.wait(wid)
    host, sid = runtime["host"], runtime["session"]["id"]
    (task_executor,) = await _children(host, sid, wid, "task_executor")
    (result_reviewer,) = await _children(
        host, sid, task_executor["id"], "result_reviewer"
    )
    assert (tmp_path / "loader.py").read_text() == "import tomllib\n"
    brief = (await host.messages(result_reviewer["id"]))[0]["content"]
    for text in (GOAL, "Write loader", "wrote loader.py", "loader.py"):
        assert text in brief
    (task,) = await store.list_tasks(wid)
    assert task["status"] == "done"
    (result,) = await _tool_results(host, wid)
    assert result.startswith("APPROVED")
    for text in (
        task_executor["id"],
        result_reviewer["id"],
        "wrote loader.py",
        "fix rounds: 0",
    ):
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

    Expected: error text and no task_executor started.
    """
    _, wid, _ = await _start(
        runtime, workers, script, _call("execute_task", task_id=99, instructions="x")
    )
    host = runtime["host"]
    (result,) = await _tool_results(host, wid)
    assert result.startswith("error:")
    assert await _children(host, runtime["session"]["id"], wid, "task_executor") == []


async def test_final_message_is_the_worker_report(runtime, workers, script):
    """Condition: the Information Digester's loop ends with a plain answer.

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


async def test_information_digester_failure_publishes_failed(runtime, workers, script):
    """Condition: the Information Digester's LLM call fails.

    Expected: worker.finished failed with the error as summary.
    """
    script.turns["information_digester"] = [{"fail": "model down"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    outcome = await workers.wait(wid)
    assert outcome["status"] == "failed"
    assert "model down" in outcome["summary"]


ROLE_TOOLS = {
    "information_digester": {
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
        "task_trace",
    },
    "fact_finder": {"record_fact", "list_facts"},
    "task_executor": {"record_fact", "list_facts"},
    "task_analyzer": {"record_fact", "list_facts"},
    "task_assessor": {"record_fact", "list_facts"},
    "result_reviewer": {"record_fact", "list_facts"},
}
HANDOFF = {"revise_plan", "request_fix", "request_replan", "declare_blocker"}
EXTRA = set().union(*ROLE_TOOLS.values(), HANDOFF)


@pytest.mark.parametrize("role", sorted(ROLE_TOOLS))
async def test_spec_for_rebuilds_role_spec_with_worker_tools(runtime, workers, role):
    """Condition: an existing agent row of each worker role.

    Expected: spec of that role with exactly its worker tools beyond role tools,
    no report tool and no handoff tool (the agent is not inside a chain).
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    aid = await host.create(sid, role, worker_id="information_digester-w1")
    spec = await workers.spec_for(aid)
    assert spec.role == role
    assert {t.name for t in spec.tools} & EXTRA == ROLE_TOOLS[role]
    assert "finish" not in {t.name for t in spec.tools}


async def test_start_worker_rejects_blank_goal_and_unbuildable_information_digester(
    runtime, workers
):
    """Condition: blank goal; then the sandbox is unavailable.

    Expected: ValueError without a row; RoleError with the Information Digester
    row failed.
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
    orphan = await host.create(sid, "result_reviewer", parent_id=wid, worker_id=wid)
    await host.set_status(orphan, "interrupted")
    done = await host.create(sid, "task_executor", parent_id=wid, worker_id=wid)
    await host.set_status(done, "done")

    await workers.continue_worker(wid, "go on")
    await workers.wait(wid)

    assert (await host.get(orphan))["status"] == "cancelled"
    assert (await host.get(done))["status"] == "done"


async def test_agent_rows_record_their_sandbox_dir(runtime, workers, script, tmp_path):
    """Condition: a worker delegates to a sandboxed and a real-workdir agent.

    Expected: sandboxed rows (Information Digester, fact finder) store their
    sandbox upper directory, also in their agent.created event; the Task
    Executor stores none.
    """
    store = WorkStore(runtime["db"])
    script.turns["information_digester"] = [{"content": "wait"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(wid)
    (task_id,) = await store.create_tasks(wid, [{"title": "t"}])
    script.turns["information_digester"] = [
        _call("find_facts", questions=["Q?"]),
        _call("execute_task", task_id=task_id, instructions="x"),
        {"content": "ok"},
    ]
    await workers.continue_worker(wid, "go")
    await workers.wait(wid)

    host, sid = runtime["host"], runtime["session"]["id"]
    sandboxes = tmp_path / "data" / "sandboxes"
    (finder,) = await _children(host, sid, wid, "fact_finder")
    (task_executor,) = await _children(host, sid, wid, "task_executor")
    assert (await host.get(wid))["sandbox_dir"] == str(sandboxes / wid / "upper")
    assert finder["sandbox_dir"] == str(sandboxes / finder["id"] / "upper")
    assert task_executor["sandbox_dir"] is None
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


async def test_cancel_worker_cancels_live_subagent_and_information_digester(
    runtime, workers, script
):
    """Condition: the worker is waiting on a slow FactFinder when it is cancelled.

    Expected: the FactFinder and the Information Digester both end
    ``cancelled``, nothing of the session stays live or open, and one
    ``worker.finished`` event says ``cancelled``.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["fact_finder"] = [{"content": "word " * 300, "chunk_delay": 0.02}]
    script.turns["information_digester"] = [_call("find_facts", questions=["q?"])]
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
    orphan = await host.create(sid, "task_executor", parent_id=wid, worker_id=wid)
    done = await host.create(sid, "result_reviewer", parent_id=wid, worker_id=wid)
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


HANDED_OFF = "Handed off. Stop now"


def _handoff(name, **arguments):
    """One start's turns: call a handoff tool, then reply with one short line."""
    return [_call(name, **arguments), {"content": "handed off"}]


async def _draft(runtime, workers, script):
    """Run one draft_tasks call; return the worker id and its tool result."""
    _, wid, _ = await _start(
        runtime, workers, script, _call("draft_tasks", brief="plan it")
    )
    (result,) = await _tool_results(runtime["host"], wid)
    return wid, result


async def _execute(runtime, workers, script, *more_turns):
    """Create task #1 under a worker and run execute_task on it.

    Returns:
        ``(worker id, task id, execute_task result, tool results of the turns)``.
    """
    store = WorkStore(runtime["db"])
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    script.turns["information_digester"] = [{"content": "wait"}]
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(wid)
    (task_id,) = await store.create_tasks(
        wid, [{"title": "Write loader", "description": "use tomllib"}]
    )
    script.turns["information_digester"] = [
        _call("execute_task", task_id=task_id, instructions="keep it small"),
        *more_turns,
        {"content": "ok"},
    ]
    await workers.continue_worker(wid, "go")
    await workers.wait(wid)
    results = await _tool_results(runtime["host"], wid)
    return wid, task_id, results[0], results[1:]


async def _chain(host, sid, wid):
    """Return ``{agent id: row}`` of the worker's subagents in creation order."""
    return {
        r["id"]: r
        for r in await host.list(sid)
        if r["worker_id"] == wid and r["id"] != wid
    }


def _roles_with_parents(rows):
    """Describe a chain as ``(role, parent role)`` pairs in creation order."""
    return [
        (r["role"], rows[r["parent_id"]]["role"] if r["parent_id"] in rows else "-")
        for r in rows.values()
    ]


async def _first_user(host, aid):
    return (await host.messages(aid))[0]["content"]


async def test_plan_chain_approved_first_time(runtime, workers, script):
    """Condition: the Task Assessor finishes without a handoff tool.

    Expected: one analyzer, one assessor (child of the analyzer), the Digester
    gets an approved plan with 0 rounds, both ids and the final review.
    """
    script.turns["task_analyzer"] = [{"content": "plan v1"}]
    script.turns["task_assessor"] = [{"content": "READY looks complete"}]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    assert _roles_with_parents(rows) == [
        ("task_analyzer", "-"),
        ("task_assessor", "task_analyzer"),
    ]
    assert result.startswith("PLAN approved (rounds: 0)")
    for text in ("plan v1", "READY looks complete", *rows):
        assert text in result
    brief = await _first_user(runtime["host"], next(iter(rows)))
    assert brief.index("Goal:") < brief.index("Request:\nplan it")
    assert "Your task:\nDraft a task plan" in brief
    assessor_brief = await _first_user(runtime["host"], list(rows)[1])
    assert "Request: plan it" in assessor_brief


async def test_plan_chain_revise_runs_fresh_agents(runtime, workers, script):
    """Condition: the first Task Assessor calls revise_plan once.

    Expected: a fresh analyzer child of that assessor gets the previous plan
    and feedback; a fresh assessor child of it approves; the Digester gets
    plan v2 with 1 round; the first assessor's handoff call was acknowledged.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["task_analyzer"] = [[{"content": "plan v1"}], [{"content": "plan v2"}]]
    script.queue["task_assessor"] = [
        _handoff("revise_plan", feedback="add tests"),
        [{"content": "READY"}],
    ]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert _roles_with_parents(rows) == [
        ("task_analyzer", "-"),
        ("task_assessor", "task_analyzer"),
        ("task_analyzer", "task_assessor"),
        ("task_assessor", "task_analyzer"),
    ]
    first_assessor, second_analyzer = list(rows)[1:3]
    brief = await _first_user(host, second_analyzer)
    for text in (GOAL, "plan it", "plan v1", "add tests"):
        assert text in brief
    assert (await _tool_results(host, first_assessor))[0].startswith(HANDED_OFF)
    assert result.startswith("PLAN approved (rounds: 1)")
    assert "plan v2" in result
    assert "plan v1" not in result


async def test_plan_chain_revise_cap_refuses_and_reports_not_approved(
    runtime, workers, script
):
    """Condition: every Task Assessor calls revise_plan.

    Expected: 3 rounds (4 analyzers, 4 assessors); the last assessor's
    revise_plan is refused, and the Digester gets "not approved after 3 rounds".
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_assessor"] = _handoff("revise_plan", feedback="more")
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    roles = [r["role"] for r in rows.values()]
    assert roles == ["task_analyzer", "task_assessor"] * 4
    refused = (await _tool_results(host, list(rows)[-1]))[0]
    assert refused.startswith("error:")
    assert "final review" in refused
    assert result.startswith("PLAN not approved after 3 rounds")


async def test_exec_chain_fix_runs_fresh_executor_and_reviewer(
    runtime, workers, script
):
    """Condition: the first Result Reviewer calls request_fix, the second approves.

    Expected: executor > reviewer > executor > reviewer parentage; the second
    executor's brief holds task, instructions, findings and the previous
    report; the task is done and the result says 1 fix round.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["task_executor"] = [[{"content": "did v1"}], [{"content": "did v2"}]]
    script.queue["result_reviewer"] = [
        _handoff("request_fix", findings="wrong text"),
        [{"content": "APPROVED"}],
    ]
    wid, task_id, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert _roles_with_parents(rows) == [
        ("task_executor", "-"),
        ("result_reviewer", "task_executor"),
        ("task_executor", "result_reviewer"),
        ("result_reviewer", "task_executor"),
    ]
    brief = await _first_user(host, list(rows)[2])
    for text in ("Write loader", "keep it small", "wrong text", "did v1"):
        assert text in brief
    assert result.startswith("APPROVED task #")
    assert "fix rounds: 1" in result
    assert "did v2" in result
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert (task["id"], task["status"]) == (task_id, "done")


async def test_exec_chain_fix_cap_refuses_request_fix(runtime, workers, script):
    """Condition: every Result Reviewer calls request_fix.

    Expected: 4 executions and 4 reviews (3 fix rounds); the last request_fix
    is refused and points to approving or request_replan; finishing then is
    the approval.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["result_reviewer"] = _handoff("request_fix", findings="again")
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    roles = [r["role"] for r in rows.values()]
    assert roles == ["task_executor", "result_reviewer"] * 4
    refused = (await _tool_results(host, list(rows)[-1]))[0]
    assert refused.startswith("error:")
    assert "request_replan" in refused
    assert result.startswith("APPROVED")
    assert "fix rounds: 3" in result


async def test_exec_chain_request_replan_runs_plan_chain(runtime, workers, script):
    """Condition: the Result Reviewer calls request_replan.

    Expected: a fresh analyzer child of the reviewer gets the task, failure and
    reason; an assessor checks its plan; the task is failed with the reason as
    result; the Digester gets REPLAN with the proposal and assessor's word.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = [{"content": "half done"}]
    script.turns["result_reviewer"] = _handoff("request_replan", reason="too big")
    script.turns["task_analyzer"] = [{"content": "split into A and B"}]
    script.turns["task_assessor"] = [{"content": "READY"}]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert _roles_with_parents(rows) == [
        ("task_executor", "-"),
        ("result_reviewer", "task_executor"),
        ("task_analyzer", "result_reviewer"),
        ("task_assessor", "task_analyzer"),
    ]
    brief = await _first_user(host, list(rows)[2])
    for text in ("Write loader", "keep it small", "half done", "too big"):
        assert text in brief
    reviewer = list(rows)[1]
    assert result.startswith("REPLAN task #")
    for text in (reviewer, "too big", "split into A and B", "READY", "approved"):
        assert text in result
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert (task["status"], task["result"]) == ("failed", "too big")


async def test_exec_chain_declare_blocker_skips_reviewer(runtime, workers, script):
    """Condition: the Task Executor calls declare_blocker.

    Expected: no reviewer; an analyzer child of the executor, then an
    assessor; task failed; REPLAN result names the executor as failure point.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = _handoff("declare_blocker", reason="no access")
    script.turns["task_analyzer"] = [{"content": "ask for access first"}]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert _roles_with_parents(rows) == [
        ("task_executor", "-"),
        ("task_analyzer", "task_executor"),
        ("task_assessor", "task_analyzer"),
    ]
    executor = next(iter(rows))
    assert result.startswith("REPLAN task #")
    assert f"{executor}: no access" in result
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert task["status"] == "failed"


async def test_stop_guard_refuses_tool_calls_after_handoff(runtime, workers, script):
    """Condition: a Task Assessor keeps calling tools after revise_plan.

    Expected: the later call is refused with a stop message and its file is
    not read; the handoff still counts (a second analyzer runs).
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["task_assessor"] = [
        [
            _call("revise_plan", feedback="add tests"),
            _call("ls", path="."),
            {"content": "handed off"},
        ],
        [{"content": "READY"}],
    ]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    handed, refused = await _tool_results(host, list(rows)[1])
    assert handed.startswith(HANDED_OFF)
    assert "you already handed off; stop" in refused
    assert result.startswith("PLAN approved (rounds: 1)")


async def test_chain_agents_record_task_id(runtime, workers, script):
    """Condition: an execute_task chain with a fix round and a draft_tasks chain.

    Expected: every execute_task chain agent has the task id; the draft_tasks
    agents have none.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["result_reviewer"] = [_handoff("request_fix", findings="x")]
    wid, task_id, _, _ = await _execute(
        runtime, workers, script, _call("draft_tasks", brief="more")
    )
    rows = (await _chain(host, sid, wid)).values()
    by_role = {(r["role"], r["task_id"]) for r in rows}
    assert by_role == {
        ("task_executor", task_id),
        ("result_reviewer", task_id),
        ("task_analyzer", None),
        ("task_assessor", None),
    }


async def test_task_trace_lists_chain_by_depth(runtime, workers, script):
    """Condition: a fix round, then the Digester calls task_trace.

    Expected: one line per chain agent, indented by depth, with role, status,
    round, first result line and id, plus a read_transcript hint; an unknown
    task returns an error.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["result_reviewer"] = [
        _handoff("request_fix", findings="x"),
        [{"content": "APPROVED\nsecond line"}],
    ]
    wid, task_id, _, (trace, unknown) = await _execute(
        runtime,
        workers,
        script,
        _call("task_trace", task_id=1),
        _call("task_trace", task_id=99),
    )
    ids = list(await _chain(host, sid, wid))
    lines = trace.splitlines()
    assert lines[:4] == [
        f"task_executor [done] round 0: ok ({ids[0]})",
        f"  result_reviewer [done] round 0: handed off ({ids[1]})",
        f"    task_executor [done] round 1: ok ({ids[2]})",
        f"      result_reviewer [done] round 1: APPROVED ({ids[3]})",
    ]
    assert "read_transcript" in lines[-1]
    assert task_id == 1
    assert unknown.startswith("error:")


async def test_task_trace_is_scoped_to_own_worker(runtime, workers, script):
    """Condition: a second worker asks for the first worker's task.

    Expected: error, no lines of the other worker's agents.
    """
    first, task_id, _, _ = await _execute(runtime, workers, script)
    script.turns["information_digester"] = [
        _call("task_trace", task_id=task_id),
        {"content": "done"},
    ]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    second = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(second)
    (result,) = await _tool_results(runtime["host"], second)
    assert result.startswith("error:")
    assert first not in result


async def test_chain_agent_failure_stops_chain(runtime, workers, script):
    """Condition: the Result Reviewer's model call fails.

    Expected: no approval: the task stays in_progress and the result is an
    error naming the reviewer.
    """
    script.turns["result_reviewer"] = [{"fail": "model down"}]
    wid, _, result, _ = await _execute(runtime, workers, script)
    assert result.startswith("error: result_reviewer")
    assert "model down" in result
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert task["status"] == "in_progress"


async def test_ask_agent_on_finished_chain_agent_has_no_handoff_tools(
    runtime, workers, script
):
    """Condition: rebuild the spec of a chain agent after its chain ended.

    Expected: no handoff tools (the chain context lives only while it runs).
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    wid, _, _, _ = await _execute(runtime, workers, script)
    for aid in await _chain(host, sid, wid):
        spec = await workers.spec_for(aid)
        assert not {t.name for t in spec.tools} & HANDOFF


class DenyWrites:
    """Approvals stand-in that denies every ``write`` call."""

    def guard(self, session_id, *, sandboxed):
        async def before_tool(ctx, call):
            return {"error": "denied"} if call["name"] == "write" else None

        return before_tool


async def test_chain_agent_keeps_the_approval_guard(runtime, workers, script, tmp_path):
    """Condition: approvals deny writes; a chain Task Executor writes a file.

    Expected: the write is denied (the stop guard composes with the approval
    guard) and no file appears.
    """
    (await workers.contexts(runtime["session"]["id"])).approvals = DenyWrites()
    script.turns["task_executor"] = [
        _call("write", path="loader.py", content="x\n"),
        {"content": "could not write"},
    ]
    wid, _, _, _ = await _execute(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    (denied,) = await _tool_results(runtime["host"], next(iter(rows)))
    assert "denied" in denied
    assert not (tmp_path / "loader.py").exists()


async def test_handoff_with_blank_text_is_refused(runtime, workers, script):
    """Condition: the Result Reviewer calls request_fix with blank findings.

    Expected: an error result, no handoff recorded; finishing then approves.
    """
    script.turns["result_reviewer"] = [
        _call("request_fix", findings="  "),
        {"content": "APPROVED"},
    ]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    (refused,) = await _tool_results(runtime["host"], list(rows)[1])
    assert refused.startswith("error: request_fix needs")
    assert result.startswith("APPROVED")
