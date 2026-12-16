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
async def workers(runtime, tmp_path, script):
    db = runtime["db"]
    script.turns["task_assessor"] = [_call("approve_plan", review="READY")]
    script.turns["result_reviewer"] = [_call("approve_result", review="APPROVED")]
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


UNREACHED = {"content": "UNREACHED"}
"""Scripted turn after a terminating tool; the run must never reach it."""


def _items(*titles):
    """Structured tasks whose description is ``do <title>; check <title>``."""
    return [{"title": t, "description": f"do {t}; check {t}"} for t in titles]


def _propose(*titles):
    """One Task Analyzer start's turn: propose the tasks (ends its run)."""
    return [_call("propose_tasks", tasks=_items(*titles)), UNREACHED]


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
    script.turns["task_analyzer"] = _propose("parse toml", "test it")
    script.turns["task_assessor"] = _handoff(
        "approve_plan", review="READY looks complete"
    )
    _, wid, _ = await _start(
        runtime, workers, script, _call("draft_tasks", brief="plan the loader")
    )
    host, sid = runtime["host"], runtime["session"]["id"]
    (task_analyzer,) = await _children(host, sid, wid, "task_analyzer")
    (task_assessor,) = await _children(host, sid, task_analyzer["id"], "task_assessor")
    review_brief = (await host.messages(task_assessor["id"]))[0]["content"]
    assert GOAL in review_brief
    assert "1. parse toml\ndo parse toml; check parse toml" in review_brief
    assert "2. test it\ndo test it; check test it" in review_brief
    assert "Analyzer summary:\nProposed 2 tasks: parse toml; test it" in review_brief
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
    file; the reviewer calls approve_result, so the task is done and the
    result says APPROVED with both answers and ids.
    """
    store = WorkStore(runtime["db"])
    script.turns["task_executor"] = [
        _call("write", path="loader.py", content="import tomllib\n"),
        {"content": "wrote loader.py"},
    ]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    script.turns["information_digester"] = [{"content": "wait"}]
    wid = await workers.start_worker(runtime["session"]["id"], GOAL, main)
    await workers.wait(wid)
    (task_id,) = await store.create_tasks(wid, [{"title": "Write loader"}])
    script.turns["information_digester"] = [
        _call("execute_task", task_id=task_id),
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
        runtime, workers, script, _call("execute_task", task_id=99)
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
HANDOFF = {
    "approve_plan",
    "revise_plan",
    "approve_result",
    "request_fix",
    "request_replan",
    "declare_blocker",
    "propose_tasks",
}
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
        _call("execute_task", task_id=task_id),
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


def _handoff(name, **arguments):
    """One start's turn: call a verdict or handoff tool (ends its run)."""
    return [_call(name, **arguments), UNREACHED]


SILENT = [{"content": "looks fine"}]
"""A checker start that ends without a verdict tool."""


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
        _call("execute_task", task_id=task_id, notes="keep it small"),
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
    """Condition: the Task Analyzer calls propose_tasks, the Task Assessor
    approve_plan.

    Expected: each run ends right after its tool (one LLM turn each; the run
    result is the plan summary / the review); the assessor is a child of the
    analyzer; the Digester gets an approved plan with 0 rounds, both ids and
    the final review.
    """
    script.turns["task_analyzer"] = _propose("Parse", "Test")
    script.turns["task_assessor"] = _handoff(
        "approve_plan", review="READY looks complete"
    )
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    assert script.llm_turns("task_analyzer") == [1]
    assert script.llm_turns("task_assessor") == [1]
    analyzer, assessor = rows.values()
    assert analyzer["result"] == "Proposed 2 tasks: Parse; Test"
    assert assessor["result"] == "READY looks complete"
    assert _roles_with_parents(rows) == [
        ("task_analyzer", "-"),
        ("task_assessor", "task_analyzer"),
    ]
    assert result.startswith("PLAN approved (rounds: 0); created tasks #1, #2\n")
    for text in ("#1 Parse\n#2 Test", "READY looks complete", *rows):
        assert text in result
    assert "do Parse" not in result
    assert "Run them with execute_task(task_id)" in result
    tasks = await WorkStore(runtime["db"]).list_tasks(wid)
    assert [
        (t["title"], t["description"], t["parent_id"], t["status"]) for t in tasks
    ] == [
        ("Parse", "do Parse; check Parse", None, "pending"),
        ("Test", "do Test; check Test", None, "pending"),
    ]
    brief = await _first_user(runtime["host"], next(iter(rows)))
    assert brief.index("Goal:") < brief.index("Request:\nplan it")
    assert "Your task:\nDraft a task plan" in brief
    assessor_brief = await _first_user(runtime["host"], list(rows)[1])
    assert "Request: plan it" in assessor_brief


async def test_plan_chain_revise_runs_fresh_agents(runtime, workers, script):
    """Condition: the first Task Assessor calls revise_plan once.

    Expected: a fresh analyzer child of that assessor gets the previous plan
    and feedback; a fresh assessor child of it approves; the Digester gets
    plan v2 with 1 round; the first assessor's run ended right after
    revise_plan with the feedback as its result.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["task_analyzer"] = [_propose("Old"), _propose("New")]
    script.queue["task_assessor"] = [
        _handoff("revise_plan", feedback="add tests"),
        _handoff("approve_plan", review="READY"),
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
    for text in (GOAL, "plan it", "1. Old\ndo Old; check Old", "add tests"):
        assert text in brief
    assert "propose_tasks" in brief
    assert await _tool_results(host, first_assessor) == [
        "Verdict recorded: revision requested."
    ]
    assert rows[first_assessor]["result"] == "add tests"
    assert script.llm_turns("task_assessor") == [1, 1]
    assert result.startswith("PLAN approved (rounds: 1); created tasks #1\n")
    assert "#1 New" in result
    assert "Old" not in result
    tasks = await WorkStore(runtime["db"]).list_tasks(wid)
    assert [(t["title"], t["description"]) for t in tasks] == [
        ("New", "do New; check New")
    ]


async def test_plan_chain_revise_cap_refuses_then_approve_works(
    runtime, workers, script
):
    """Condition: three Task Assessors call revise_plan; the fourth calls it
    too, then approve_plan.

    Expected: 3 rounds (4 analyzers, 4 assessors); the fourth revise_plan is
    refused with an error naming approve_plan and the run goes on; its
    approve_plan approves the plan.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_analyzer"] = _propose("A")
    revise = _call("revise_plan", feedback="more")
    script.queue["task_assessor"] = [
        *[_handoff("revise_plan", feedback="more")] * 3,
        [revise, _call("approve_plan", review="good enough"), UNREACHED],
    ]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    roles = [r["role"] for r in rows.values()]
    assert roles == ["task_analyzer", "task_assessor"] * 4
    refused, approved = await _tool_results(host, list(rows)[-1])
    assert refused.startswith("error:")
    assert "approve_plan" in refused
    assert approved == "Verdict recorded: plan approved."
    assert result.startswith("PLAN approved (rounds: 3); created tasks #1")
    assert "good enough" in result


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
        _handoff("approve_result", review="APPROVED"),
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
    for text in (
        "Write loader",
        "use tomllib",
        "keep it small",
        "wrong text",
        "did v1",
        "Fix these findings only",
    ):
        assert text in brief
    assert result.startswith("APPROVED task #")
    assert "fix rounds: 1" in result
    assert "did v2" in result
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert (task["id"], task["status"]) == (task_id, "done")


async def test_exec_chain_fix_cap_refuses_request_fix(runtime, workers, script):
    """Condition: three Result Reviewers call request_fix; the fourth calls it
    too, then approve_result.

    Expected: 4 executions and 4 reviews (3 fix rounds); the fourth
    request_fix is refused, names approve_result and request_replan, and the
    run goes on; its approve_result approves the task.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    fix = _call("request_fix", findings="again")
    script.queue["result_reviewer"] = [
        *[_handoff("request_fix", findings="again")] * 3,
        [fix, _call("approve_result", review="ok at last"), UNREACHED],
    ]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    roles = [r["role"] for r in rows.values()]
    assert roles == ["task_executor", "result_reviewer"] * 4
    refused, approved = await _tool_results(host, list(rows)[-1])
    assert refused.startswith("error:")
    assert "approve_result" in refused
    assert "request_replan" in refused
    assert approved == "Verdict recorded: result approved."
    assert result.startswith("APPROVED")
    assert "fix rounds: 3" in result
    assert "Final review:\nok at last" in result


async def test_exec_chain_request_replan_runs_plan_chain(runtime, workers, script):
    """Condition: the Result Reviewer calls request_replan.

    Expected: a fresh analyzer child of the reviewer gets the task, failure and
    reason; an assessor checks its plan; the task is failed with the reason as
    result; the Digester gets REPLAN with the proposal and assessor's word.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = [{"content": "half done"}]
    script.turns["result_reviewer"] = _handoff("request_replan", reason="too big")
    script.turns["task_analyzer"] = _propose("A", "B")
    wid, task_id, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert _roles_with_parents(rows) == [
        ("task_executor", "-"),
        ("result_reviewer", "task_executor"),
        ("task_analyzer", "result_reviewer"),
        ("task_assessor", "task_analyzer"),
    ]
    brief = await _first_user(host, list(rows)[2])
    for text in ("Write loader", "use tomllib", "keep it small", "half done"):
        assert text in brief
    assert "too big" in brief
    reviewer = list(rows)[1]
    assert result.startswith("REPLAN task #")
    for text in (
        reviewer,
        "too big",
        f"approved (rounds: 0); created tasks #2, #3 (subtasks of #{task_id})",
        "#2 A\n#3 B",
        "READY",
    ):
        assert text in result
    task, *children = await WorkStore(runtime["db"]).list_tasks(wid)
    assert (task["status"], task["result"]) == ("failed", "too big")
    assert [
        (c["title"], c["description"], c["parent_id"], c["status"]) for c in children
    ] == [
        ("A", "do A; check A", task_id, "pending"),
        ("B", "do B; check B", task_id, "pending"),
    ]


async def test_exec_chain_declare_blocker_skips_reviewer(runtime, workers, script):
    """Condition: the Task Executor calls declare_blocker.

    Expected: no reviewer; an analyzer child of the executor, then an
    assessor; task failed; REPLAN result names the executor as failure point.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_executor"] = _handoff("declare_blocker", reason="no access")
    script.turns["task_analyzer"] = _propose("ask for access first")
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
    task, child = await WorkStore(runtime["db"]).list_tasks(wid)
    assert task["status"] == "failed"
    assert child["parent_id"] == task["id"]


async def test_calls_after_a_verdict_in_the_same_turn_are_not_run(
    runtime, workers, script, tmp_path
):
    """Condition: one Task Assessor turn calls revise_plan, then write.

    Expected: the write is not run (no file; a "not run" error result); the
    run ends after revise_plan, which still counts (a second analyzer runs).
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_analyzer"] = _propose("A")
    calls = [
        {"name": "revise_plan", "arguments": {"feedback": "add tests"}},
        {"name": "write", "arguments": {"path": "x.txt", "content": "x"}},
    ]
    script.queue["task_assessor"] = [[{"content": "", "tool_calls": calls}]]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    handed, skipped = await _tool_results(host, list(rows)[1])
    assert handed == "Verdict recorded: revision requested."
    assert "not run" in str(skipped)
    assert not (tmp_path / "x.txt").exists()
    assert script.llm_turns("task_assessor")[0] == 1
    assert result.startswith("PLAN approved (rounds: 1)")


async def test_chain_agents_record_task_id(runtime, workers, script):
    """Condition: an execute_task chain with a fix round and a draft_tasks chain.

    Expected: every execute_task chain agent has the task id; the draft_tasks
    agents have none.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["result_reviewer"] = [_handoff("request_fix", findings="x")]
    script.turns["task_analyzer"] = _propose("More")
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
        _handoff("approve_result", review="APPROVED\nsecond line"),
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
        f"  result_reviewer [done] round 0: x ({ids[1]})",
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


FAIL = [{"fail": "model down"}]


def _not_reviewed(task_id, role, aid):
    return (
        f"NOT REVIEWED task #{task_id}: {role} {aid} failed twice (failed: model"
        " down); the task stays in progress. Call execute_task again or report"
        " the failure."
    )


@pytest.mark.parametrize("role", ["task_executor", "result_reviewer"])
async def test_exec_chain_agent_failing_twice_is_not_reviewed(
    runtime, workers, script, role
):
    """Condition: every Task Executor or Result Reviewer model call fails.

    Expected: one fresh replacement with the same parent and brief; then a
    NOT REVIEWED result naming the first agent; the task stays in_progress.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns[role] = FAIL
    wid, task_id, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    failed = [r for r in rows.values() if r["role"] == role]
    first, second = failed
    assert result.startswith(_not_reviewed(task_id, role, first["id"]))
    assert "create_tasks" not in result
    assert (first["parent_id"], first["brief"]) == (
        second["parent_id"],
        second["brief"],
    )
    assert second["title"] == f"replaces {first['id']}"
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert task["status"] == "in_progress"


async def test_exec_chain_replacement_reviewer_approves(runtime, workers, script):
    """Condition: the first Result Reviewer fails; its replacement approves.

    Expected: a normal APPROVED result with no fix round, the task done, and
    task_trace shows the failed reviewer and its replacement.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["result_reviewer"] = [
        FAIL,
        _handoff("approve_result", review="APPROVED"),
    ]
    wid, task_id, result, (trace,) = await _execute(
        runtime, workers, script, _call("task_trace", task_id=1)
    )
    ids = list(await _chain(host, sid, wid))
    assert result.startswith(f"APPROVED task #{task_id} Write loader (fix rounds: 0)")
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert task["status"] == "done"
    assert trace.splitlines()[1:3] == [
        f"  result_reviewer [failed] round 0: - ({ids[1]})",
        f"  result_reviewer [done] round 0: APPROVED ({ids[2]}, replaces {ids[1]})",
    ]


async def test_failure_after_handoff_keeps_the_handoff(runtime, workers, script):
    """Condition: the Result Reviewer calls request_fix; a failing model turn
    is scripted after it.

    Expected: the run ended after request_fix (the failing turn never runs),
    the handoff counts (a fix round runs); no replacement reviewer.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["result_reviewer"] = [
        [_call("request_fix", findings="x"), *FAIL],
        _handoff("approve_result", review="APPROVED"),
    ]
    wid, _, result, _ = await _execute(runtime, workers, script)
    roles = [r["role"] for r in (await _chain(host, sid, wid)).values()]
    assert roles.count("result_reviewer") == 2
    assert result.startswith("APPROVED task #1 Write loader (fix rounds: 1)")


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

    Expected: an error result, no handoff recorded, the run goes on; its
    approve_result then approves.
    """
    script.turns["result_reviewer"] = [
        _call("request_fix", findings="  "),
        _call("approve_result", review="APPROVED"),
        UNREACHED,
    ]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    refused, _ = await _tool_results(runtime["host"], list(rows)[1])
    assert refused.startswith("error: request_fix needs")
    assert result.startswith("APPROVED")


NUDGE = "You did not submit the plan. Call propose_tasks with the tasks now"


async def _user_texts(host, aid):
    return [m["content"] for m in await host.messages(aid) if m["role"] == "user"]


async def test_finished_task_analyzer_has_no_propose_tasks(runtime, workers, script):
    """Condition: rebuild the spec of a plan-chain Task Analyzer after its chain.

    Expected: no propose_tasks (it exists only while the chain runs).
    """
    script.turns["task_analyzer"] = _propose("A")
    wid, _ = await _draft(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    spec = await workers.spec_for(next(iter(rows)))
    assert "propose_tasks" not in {t.name for t in spec.tools}


@pytest.mark.parametrize(
    ("tasks", "message"),
    [
        ([], "error: give a non-empty list of tasks"),
        ("A", "error: give a non-empty list of tasks"),
        ([{"title": "A", "description": " "}], "error: task 1 needs"),
        ([*_items("A"), {"title": "", "description": "x"}], "error: task 2 needs"),
        (["A"], "error: task 1 needs"),
        (
            [{"title": "A", "description": "x" * 1501}],
            "error: task 1 description is 1501 characters",
        ),
        (
            [{"title": "A", "description": "do:\n```\n" + "line\n" * 11 + "```"}],
            "error: task 1 has a code block of 11 lines",
        ),
    ],
)
async def test_propose_tasks_rejects_invalid_tasks(
    runtime, workers, script, tasks, message
):
    """Condition: the Task Analyzer proposes an invalid plan, then a valid one.

    Expected: the invalid call returns an error; the valid one is recorded and
    its tasks are the ones created.
    """
    script.turns["task_analyzer"] = [
        _call("propose_tasks", tasks=tasks),
        _call("propose_tasks", tasks=_items("Good")),
        UNREACHED,
    ]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    refused, recorded = await _tool_results(runtime["host"], next(iter(rows)))
    assert refused.startswith(message)
    assert recorded == "Plan recorded (1 task)."
    assert "#1 Good" in result


async def test_plan_chain_nudges_analyzer_once_without_proposal(
    runtime, workers, script
):
    """Condition: the Task Analyzer finishes without propose_tasks, then
    proposes after the nudge.

    Expected: one analyzer run got exactly one nudge message; the chain goes on
    and the tasks are created.
    """
    host = runtime["host"]
    script.queue["task_analyzer"] = [[{"content": "my plan in prose"}], _propose("A")]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, runtime["session"]["id"], wid)
    assert [r["role"] for r in rows.values()] == ["task_analyzer", "task_assessor"]
    users = await _user_texts(host, next(iter(rows)))
    assert sum(text.startswith(NUDGE) for text in users) == 1
    assert result.startswith("PLAN approved (rounds: 0); created tasks #1")


def _plan_error(role, aid, reason):
    return (
        f"PLAN error: {role} {aid} failed twice ({reason}); the plan was NOT"
        " reviewed and no tasks were created. Call draft_tasks again or report"
        " the failure."
    )


async def test_plan_chain_errors_after_two_analyzers_submit_no_plan(
    runtime, workers, script
):
    """Condition: no Task Analyzer ever calls propose_tasks.

    Expected: the analyzer and one fresh replacement are each nudged once; no
    assessor; a PLAN error without a create_tasks hint; no tasks.
    """
    host = runtime["host"]
    script.turns["task_analyzer"] = [{"content": "prose plan"}]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, runtime["session"]["id"], wid)
    first, second = rows
    assert [r["parent_id"] for r in rows.values()] == [wid, wid]
    assert result.startswith(_plan_error("task_analyzer", first, "submitted no plan"))
    assert "create_tasks" not in result
    for aid in (first, second):
        users = await _user_texts(host, aid)
        assert sum(text.startswith(NUDGE) for text in users) == 1
    assert await WorkStore(runtime["db"]).list_tasks(wid) == []


async def test_plan_chain_replacement_analyzer_submits(runtime, workers, script):
    """Condition: the first Task Analyzer submits nothing (even after the
    nudge); its replacement proposes.

    Expected: the plan is assessed and approved as usual; tasks created.
    """
    script.queue["task_analyzer"] = [
        [{"content": "prose"}],
        [{"content": "still prose"}],
        _propose("A"),
    ]
    wid, result = await _draft(runtime, workers, script)
    assert result.startswith("PLAN approved (rounds: 0); created tasks #1")
    assert [t["title"] for t in await WorkStore(runtime["db"]).list_tasks(wid)] == ["A"]


async def test_plan_chain_assessor_failing_twice_is_not_reviewed(
    runtime, workers, script
):
    """Condition: every Task Assessor model call fails.

    Expected: one replacement assessor (child of the analyzer); a PLAN error
    that does not offer the proposal or create_tasks; no tasks.
    """
    host = runtime["host"]
    script.turns["task_analyzer"] = _propose("Secret step")
    script.turns["task_assessor"] = FAIL
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, runtime["session"]["id"], wid)
    analyzer, first, second = rows
    assert rows[second]["parent_id"] == analyzer
    assert result.startswith(_plan_error("task_assessor", first, "failed: model down"))
    assert "create_tasks" not in result
    assert "Secret step" not in result
    assert await WorkStore(runtime["db"]).list_tasks(wid) == []


async def test_plan_chain_replacement_assessor_approves(runtime, workers, script):
    """Condition: the first Task Assessor fails; its replacement approves.

    Expected: PLAN approved and the tasks are created.
    """
    script.turns["task_analyzer"] = _propose("A")
    script.queue["task_assessor"] = [FAIL, _handoff("approve_plan", review="READY")]
    _, result = await _draft(runtime, workers, script)
    assert result.startswith("PLAN approved (rounds: 0); created tasks #1")


async def test_replan_assessor_failing_twice_is_not_reviewed(runtime, workers, script):
    """Condition: the reviewer asks for a replan; every Task Assessor fails.

    Expected: REPLAN says the replacement plan was NOT reviewed, offers no
    create_tasks hint and creates no subtasks.
    """
    script.turns["result_reviewer"] = _handoff("request_replan", reason="too big")
    script.turns["task_analyzer"] = _propose("A")
    script.turns["task_assessor"] = FAIL
    wid, _, result, _ = await _execute(runtime, workers, script)
    assert result.startswith("REPLAN task #")
    assert "failed twice (failed: model down)" in result
    assert "NOT reviewed and no tasks were created" in result
    assert "create_tasks" not in result
    assert len(await WorkStore(runtime["db"]).list_tasks(wid)) == 1


async def test_execute_task_brief_uses_stored_task_and_notes(runtime, workers, script):
    """Condition: execute_task with notes, then a second one without notes.

    Expected: the Executor brief is the stored title and description plus the
    Digester's notes; without notes there is no notes section.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    wid, task_id, _, _ = await _execute(
        runtime, workers, script, _call("execute_task", task_id=1)
    )
    first, _, second, _ = list(await _chain(host, sid, wid))
    assert (await _first_user(host, first)).endswith(
        "Your task:\nTask #1 Write loader\nuse tomllib\n\n"
        "Notes from the Information Digester:\nkeep it small"
    )
    assert (await _first_user(host, second)).endswith(
        "Your task:\nTask #1 Write loader\nuse tomllib"
    )
    assert task_id == 1


async def test_replan_not_approved_creates_no_tasks(runtime, workers, script):
    """Condition: the Result Reviewer asks for a replan and every Task Assessor
    of the replan keeps calling revise_plan, also after the cap refuses it.

    Expected: the capped assessor and its replacement fail (no approval); the
    task is failed, no subtasks are created and the REPLAN result says the
    plan was NOT reviewed, without offering it.
    """
    script.turns["result_reviewer"] = _handoff("request_replan", reason="too big")
    script.turns["task_analyzer"] = _propose("A")
    script.turns["task_assessor"] = _handoff("revise_plan", feedback="more")
    wid, task_id, result, _ = await _execute(runtime, workers, script)
    assert result.startswith("REPLAN task #")
    assert "NOT reviewed and no tasks were created" in result
    assert "do A; check A" not in result
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert (task["id"], task["status"]) == (task_id, "failed")


ASSESSOR_REMINDER = (
    "You did not give a verdict. Call approve_plan(review) or revise_plan(feedback)."
)
REVIEWER_REMINDER = "You did not give a verdict. Call approve_result(review)"


async def test_silent_assessor_gets_one_reminder_then_approves(
    runtime, workers, script
):
    """Condition: the Task Assessor finishes without a verdict, then calls
    approve_plan after the reminder.

    Expected: one assessor, reminded exactly once; the plan is approved.
    """
    host = runtime["host"]
    script.turns["task_analyzer"] = _propose("A")
    script.queue["task_assessor"] = [SILENT, _handoff("approve_plan", review="ok")]
    wid, result = await _draft(runtime, workers, script)
    rows = await _chain(host, runtime["session"]["id"], wid)
    assert [r["role"] for r in rows.values()] == ["task_analyzer", "task_assessor"]
    users = await _user_texts(host, list(rows)[1])
    assert users.count(ASSESSOR_REMINDER) == 1
    assert result.startswith("PLAN approved (rounds: 0); created tasks #1")


async def test_assessor_silent_after_reminder_is_replaced(runtime, workers, script):
    """Condition: the Task Assessor gives no verdict, not even after the
    reminder; its replacement approves.

    Expected: a fresh assessor (same parent, ``replaces`` title), no round
    counted; the plan is approved.
    """
    host = runtime["host"]
    script.turns["task_analyzer"] = _propose("A")
    script.queue["task_assessor"] = [
        SILENT,
        SILENT,
        _handoff("approve_plan", review="ok"),
    ]
    wid, result = await _draft(runtime, workers, script)
    analyzer, first, second = (
        await _chain(host, runtime["session"]["id"], wid)
    ).values()
    assert (first["parent_id"], second["parent_id"]) == (analyzer["id"],) * 2
    assert second["title"] == f"replaces {first['id']}"
    assert result.startswith("PLAN approved (rounds: 0); created tasks #1")


async def test_assessors_without_verdict_end_in_plan_error(runtime, workers, script):
    """Condition: no Task Assessor ever gives a verdict.

    Expected: the assessor and its replacement are each reminded once; a PLAN
    error (never approval); no tasks.
    """
    host = runtime["host"]
    script.turns["task_analyzer"] = _propose("A")
    script.turns["task_assessor"] = SILENT
    wid, result = await _draft(runtime, workers, script)
    _, first, second = await _chain(host, runtime["session"]["id"], wid)
    assert result.startswith(_plan_error("task_assessor", first, "gave no verdict"))
    for aid in (first, second):
        assert (await _user_texts(host, aid)).count(ASSESSOR_REMINDER) == 1
    assert await WorkStore(runtime["db"]).list_tasks(wid) == []


@pytest.mark.parametrize(
    ("verdict", "argument", "head", "status"),
    [
        ("approve_result", "review", "APPROVED task #1", "done"),
        (
            "request_fix",
            "findings",
            "APPROVED task #1 Write loader (fix rounds: 1)",
            "done",
        ),
        ("request_replan", "reason", "REPLAN task #1", "failed"),
    ],
)
async def test_reviewer_verdicts_end_the_run(
    runtime, workers, script, verdict, argument, head, status
):
    """Condition: the first Result Reviewer calls one verdict tool.

    Expected: its run ends right after the tool (one LLM turn), its result is
    the verdict text, and the chain goes on accordingly.
    """
    script.turns["task_analyzer"] = _propose("A")
    script.queue["result_reviewer"] = [_handoff(verdict, **{argument: "the text"})]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(runtime["host"], runtime["session"]["id"], wid)
    reviewer = next(r for r in rows.values() if r["role"] == "result_reviewer")
    assert reviewer["result"] == "the text"
    assert script.llm_turns("result_reviewer")[0] == 1
    assert result.startswith(head)
    task = (await WorkStore(runtime["db"]).list_tasks(wid))[0]
    assert task["status"] == status


async def test_reviewers_without_verdict_leave_the_task_not_reviewed(
    runtime, workers, script
):
    """Condition: no Result Reviewer ever gives a verdict.

    Expected: each of the two reviewers is reminded once; NOT REVIEWED (never
    approval); the task stays in_progress.
    """
    host = runtime["host"]
    script.turns["result_reviewer"] = SILENT
    wid, task_id, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, runtime["session"]["id"], wid)
    first, second = [a for a, r in rows.items() if r["role"] == "result_reviewer"]
    assert result.startswith(
        f"NOT REVIEWED task #{task_id}: result_reviewer {first} failed twice"
        " (gave no verdict)"
    )
    for aid in (first, second):
        users = await _user_texts(host, aid)
        assert sum(u.startswith(REVIEWER_REMINDER) for u in users) == 1
    (task,) = await WorkStore(runtime["db"]).list_tasks(wid)
    assert task["status"] == "in_progress"


FULL = "FULL TEXT: line one\nline two"
"""Long verdict/handoff text that must reach the next agent, not repeat."""


@pytest.mark.parametrize(
    ("chain", "role", "queue", "confirmation"),
    [
        ("plan", "task_analyzer", {}, "Plan recorded (2 tasks)."),
        (
            "plan",
            "task_assessor",
            {"task_assessor": [_handoff("approve_plan", review=FULL)]},
            "Verdict recorded: plan approved.",
        ),
        (
            "plan",
            "task_assessor",
            {"task_assessor": [_handoff("revise_plan", feedback=FULL)]},
            "Verdict recorded: revision requested.",
        ),
        (
            "exec",
            "result_reviewer",
            {"result_reviewer": [_handoff("approve_result", review=FULL)]},
            "Verdict recorded: result approved.",
        ),
        (
            "exec",
            "result_reviewer",
            {"result_reviewer": [_handoff("request_fix", findings=FULL)]},
            "Verdict recorded: fix requested.",
        ),
        (
            "exec",
            "result_reviewer",
            {"result_reviewer": [_handoff("request_replan", reason=FULL)]},
            "Verdict recorded: replan requested.",
        ),
        (
            "exec",
            "task_executor",
            {"task_executor": [_handoff("declare_blocker", reason=FULL)]},
            "Blocker recorded.",
        ),
    ],
)
async def test_verdict_run_ends_on_a_short_tool_result(
    runtime, workers, script, chain, role, queue, confirmation
):
    """Condition: a chain agent ends its run with a verdict or handoff tool.

    Expected: no extra assistant message: its history ends with the tool
    result, which is a short confirmation; the run result stays the full
    text, and the next agent or the Digester still receives it.
    """
    host, sid = runtime["host"], runtime["session"]["id"]
    script.turns["task_analyzer"] = _propose("A", "B")
    script.queue.update(queue)
    if chain == "plan":
        wid, result = await _draft(runtime, workers, script)
    else:
        wid, _, result, _ = await _execute(runtime, workers, script)
    rows = list((await _chain(host, sid, wid)).values())
    first = next(r for r in rows if r["role"] == role)
    full = FULL if queue else "Proposed 2 tasks: A; B"
    messages = await host.messages(first["id"])
    assert messages[-1]["role"] == "tool_result"
    assert messages[-1]["content"] == confirmation
    assert first["result"] == full
    later = [await _first_user(host, r["id"]) for r in rows[rows.index(first) + 1 :]]
    assert any(full in text for text in [result, *later])


FULL_GOAL = "Add TOML support. Acceptance: ZZ-UI-CHECK the settings page renders."
SUMMARY = "Add TOML support to the config loader."
SUMMARY_LABEL = "Goal (summary; your task below is what you do):\n" + SUMMARY


async def test_start_worker_goal_v1_summary_is_first_sentence(runtime, workers, script):
    """Condition: start a worker whose goal has two sentences.
    Expected: goal v1 keeps the full text; its summary is the first sentence."""
    script.turns["information_digester"] = [{"content": "ok"}]
    main = await runtime["host"].create(runtime["session"]["id"], "main")
    wid = await workers.start_worker(runtime["session"]["id"], FULL_GOAL, main)
    await workers.wait(wid)
    store = WorkStore(runtime["db"])
    assert await store.current_goal(wid) == FULL_GOAL
    assert await store.current_goal_summary(wid) == "Add TOML support."


async def test_chain_agents_get_full_goal_or_summary_by_role(runtime, workers, script):
    """Condition: the Digester sets a goal with an acceptance line and a summary,
    then finds facts, drafts a plan and executes its first task.

    Expected: analyzer and assessor briefs hold the full goal; fact finder,
    executor and reviewer briefs hold only the labelled summary.
    """
    script.turns["task_analyzer"] = _propose("Parse")
    await _start(
        runtime,
        workers,
        script,
        _call("set_goal", content=FULL_GOAL, summary=SUMMARY),
        _call("find_facts", questions=["Q?"]),
        _call("draft_tasks", brief="plan it"),
        _call("execute_task", task_id=1),
    )
    host = runtime["host"]
    rows = await host.list(runtime["session"]["id"])
    briefs = {
        r["role"]: await _first_user(host, r["id"]) for r in rows if r["role"] != "main"
    }
    for role in ("task_analyzer", "task_assessor"):
        assert "ZZ-UI-CHECK" in briefs[role], role
    for role in ("fact_finder", "task_executor", "result_reviewer"):
        assert briefs[role].startswith(SUMMARY_LABEL), role
        assert "ZZ-UI-CHECK" not in briefs[role], role


async def test_exec_chain_fix_round_limit_follows_the_setting(runtime, workers, script):
    """Condition: max_fix_rounds is 1; the first Result Reviewer calls
    request_fix, the second calls it too, then approve_result.

    Expected: 2 executions and 2 reviews; the second request_fix is refused.
    """
    workers.max_fix_rounds = 1
    host, sid = runtime["host"], runtime["session"]["id"]
    fix = _call("request_fix", findings="again")
    script.queue["result_reviewer"] = [
        _handoff("request_fix", findings="again"),
        [fix, _call("approve_result", review="ok"), UNREACHED],
    ]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert [r["role"] for r in rows.values()] == [
        "task_executor",
        "result_reviewer",
    ] * 2
    refused, _ = await _tool_results(host, list(rows)[-1])
    assert refused.startswith("error:")
    assert "fix rounds: 1" in result


async def test_exec_chain_zero_fix_round_limit_means_no_limit(runtime, workers, script):
    """Condition: max_fix_rounds is 0; four Result Reviewers call request_fix,
    the fifth approves. Expected: 5 executions, 4 fix rounds, none refused."""
    workers.max_fix_rounds = 0
    host, sid = runtime["host"], runtime["session"]["id"]
    script.queue["result_reviewer"] = [
        *[_handoff("request_fix", findings="again")] * 4,
        _handoff("approve_result", review="ok"),
    ]
    wid, _, result, _ = await _execute(runtime, workers, script)
    rows = await _chain(host, sid, wid)
    assert [r["role"] for r in rows.values()] == [
        "task_executor",
        "result_reviewer",
    ] * 5
    assert "fix rounds: 4" in result
