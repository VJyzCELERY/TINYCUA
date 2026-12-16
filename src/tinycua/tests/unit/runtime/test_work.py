"""Tests for worker goal, fact and task storage and tools (runtime/work.py)."""

import pytest

from tinycua.runtime.work import (
    SUMMARY_MAX,
    WorkStore,
    brief_with_goal,
    fact_tools,
    first_sentence,
    goal_tools,
    task_tools,
)


@pytest.fixture
def store(db):
    return WorkStore(db)


def _by_name(tools):
    return {t.name: t for t in tools}


async def test_set_goal_versions_and_current_goal_returns_latest(store):
    """Condition: two goal writes for w1, none for w2.
    Expected: versions 1 and 2; latest content and version current; w2 has
    no goal and no version."""
    assert await store.set_goal("w1", "objective: A") == 1
    assert await store.set_goal("w1", "objective: B") == 2
    assert await store.current_goal("w1") == "objective: B"
    assert await store.goal_version("w1") == 2
    assert await store.current_goal("w2") is None
    assert await store.goal_version("w2") is None


async def test_set_goal_rejects_blank_content(store):
    """Condition: whitespace-only goal. Expected: ValueError, nothing stored."""
    with pytest.raises(ValueError, match="goal"):
        await store.set_goal("w1", "   ")
    assert await store.current_goal("w1") is None


async def test_record_and_list_facts_scoped_to_worker(store):
    """Condition: facts for w1 and w2. Expected: each worker lists only its own,
    oldest first, with source and agent run."""
    await store.record_fact("w1", "port is 8080", "config.yaml", agent_run_id="a1")
    await store.record_fact("w1", "uses pytest", "")
    await store.record_fact("w2", "other", "x")
    facts = await store.list_facts("w1")
    assert [(f["statement"], f["source"], f["agent_run_id"]) for f in facts] == [
        ("port is 8080", "config.yaml", "a1"),
        ("uses pytest", "", None),
    ]


async def test_record_fact_rejects_blank_statement(store):
    """Condition: blank statement. Expected: ValueError."""
    with pytest.raises(ValueError, match="statement"):
        await store.record_fact("w1", " ", "src")


async def test_create_and_list_tasks_with_parent(store):
    """Condition: two top-level tasks then a subtask. Expected: ids returned,
    tasks listed in order as pending with parent link."""
    ids = await store.create_tasks(
        "w1", [{"title": "parse", "description": "YAML"}, {"title": "test"}]
    )
    (child,) = await store.create_tasks("w1", [{"title": "lexer"}], parent_id=ids[0])
    tasks = await store.list_tasks("w1")
    assert [(t["id"], t["title"], t["status"], t["parent_id"]) for t in tasks] == [
        (ids[0], "parse", "pending", None),
        (ids[1], "test", "pending", None),
        (child, "lexer", "pending", ids[0]),
    ]
    assert tasks[0]["description"] == "YAML"
    assert await store.list_tasks("w2") == []


@pytest.mark.parametrize(
    ("tasks", "message"),
    [
        ([], "at least one task"),
        ([{"title": " "}], "title"),
        (["not a dict"], "title"),
    ],
)
async def test_create_tasks_rejects_invalid_input(store, tasks, message):
    """Condition: empty list, blank title, non-object item.
    Expected: ValueError naming the problem; nothing stored."""
    with pytest.raises(ValueError, match=message):
        await store.create_tasks("w1", tasks)
    assert await store.list_tasks("w1") == []


async def test_create_tasks_rejects_foreign_parent(store):
    """Condition: parent task owned by another worker. Expected: ValueError."""
    (other,) = await store.create_tasks("w2", [{"title": "x"}])
    with pytest.raises(ValueError, match="no task"):
        await store.create_tasks("w1", [{"title": "y"}], parent_id=other)


async def test_update_task_sets_status_and_result(store):
    """Condition: status then result update. Expected: both persisted."""
    (tid,) = await store.create_tasks("w1", [{"title": "parse"}])
    await store.update_task("w1", tid, status="in_progress")
    await store.update_task("w1", tid, status="done", result="parser.py written")
    (task,) = await store.list_tasks("w1")
    assert (task["status"], task["result"]) == ("done", "parser.py written")


@pytest.mark.parametrize(
    ("worker", "status", "result", "message"),
    [
        ("w1", "finished", None, "invalid status"),
        ("w2", "done", None, "no task"),
        ("w1", None, None, "nothing to update"),
    ],
)
async def test_update_task_rejects_invalid_updates(
    store, worker, status, result, message
):
    """Condition: unknown status, other worker's task, empty update.
    Expected: ValueError naming the problem; task unchanged."""
    (tid,) = await store.create_tasks("w1", [{"title": "parse"}])
    with pytest.raises(ValueError, match=message):
        await store.update_task(worker, tid, status=status, result=result)
    (task,) = await store.list_tasks("w1")
    assert task["status"] == "pending"


async def test_goal_tools_set_and_update(store):
    """Condition: update before any goal, set, then update, each with a summary.
    Expected: update refused first; short version confirmations after."""
    tools = _by_name(goal_tools(store, "w1"))
    assert set(tools) == {"set_goal", "update_goal"}
    assert "set_goal" in await tools["update_goal"].invoke(content="x", summary="x")
    assert await tools["set_goal"].invoke(
        content="objective: A", summary="Build A."
    ) == ("goal v1 saved")
    assert await tools["update_goal"].invoke(
        content="objective: B", summary="Build B."
    ) == ("goal v2 saved")
    assert await tools["set_goal"].invoke(content="", summary="s") == (
        "error: goal is empty"
    )
    assert await store.current_goal("w1") == "objective: B"
    assert await store.current_goal_summary("w1") == "Build B."


@pytest.mark.parametrize("tool_name", ["set_goal", "update_goal"])
@pytest.mark.parametrize(
    ("summary", "error"),
    [
        ("  ", "error: goal summary is empty"),
        ("x" * (SUMMARY_MAX + 1), "error: goal summary is longer than 200 chars"),
    ],
)
async def test_goal_tools_reject_bad_summary(store, tool_name, summary, error):
    """Condition: set_goal/update_goal with a blank or too-long summary.
    Expected: an error string; the stored goal stays as it was."""
    await store.set_goal("w1", "objective: A", "Build A.")
    tools = _by_name(goal_tools(store, "w1"))
    assert await tools[tool_name].invoke(content="objective: B", summary=summary) == (
        error
    )
    assert await store.goal_version("w1") == 1
    assert await store.current_goal_summary("w1") == "Build A."


async def test_set_goal_without_summary_uses_first_sentence(store):
    """Condition: a goal stored without a summary; and no goal at all.
    Expected: the summary is the goal's first sentence; None without a goal."""
    await store.set_goal("w1", "Build a notes app. Check UI is not broken.")
    assert await store.current_goal_summary("w1") == "Build a notes app."
    assert await store.current_goal_summary("w2") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Build X. Check UI.", "Build X."),
        ("  Build X\nAcceptance: UI works", "Build X"),
        ("x" * 300, "x" * SUMMARY_MAX),
    ],
)
def test_first_sentence_splits_and_truncates(text, expected):
    """Condition: sentence end, newline end, overlong single sentence.
    Expected: the first sentence, at most SUMMARY_MAX chars."""
    assert first_sentence(text) == expected


async def test_fact_tools_record_and_list(store):
    """Condition: record two facts, one blank, then list.
    Expected: short confirmations, an error text, and numbered lines."""
    tools = _by_name(fact_tools(store, "w1", "a1"))
    assert await tools["list_facts"].invoke() == "no facts yet"
    assert await tools["record_fact"].invoke(statement="port 8080", source="cfg") == (
        "fact recorded"
    )
    await tools["record_fact"].invoke(statement="uses pytest")
    assert (await tools["record_fact"].invoke(statement=" ")).startswith("error:")
    assert await tools["list_facts"].invoke() == "1. port 8080 (cfg)\n2. uses pytest"
    (fact, _) = await store.list_facts("w1")
    assert fact["agent_run_id"] == "a1"


async def test_task_tools_create_list_update(store):
    """Condition: create from strings and objects, a subtask, update, list.
    Expected: ids reported; list shows status, parent and result."""
    tools = _by_name(task_tools(store, "w1"))
    assert await tools["list_tasks"].invoke() == "no tasks yet"
    out = await tools["create_tasks"].invoke(
        tasks=["parse", {"title": "test", "description": "pytest"}]
    )
    assert out == "created tasks #1, #2"
    await tools["create_tasks"].invoke(tasks=["lexer"], parent_id=1)
    assert await tools["update_task"].invoke(task_id=1, status="done", result="ok") == (
        "task #1 updated"
    )
    assert await tools["list_tasks"].invoke() == (
        "#1 [done] parse => ok\n#2 [pending] test - pytest\n#3 [pending] lexer (in #1)"
    )


async def test_task_tools_return_error_text_for_invalid_input(store):
    """Condition: bad status, unknown task, empty task list.
    Expected: 'error: ...' text instead of exceptions."""
    tools = _by_name(task_tools(store, "w1"))
    await tools["create_tasks"].invoke(tasks=["parse"])
    bad = await tools["update_task"].invoke(task_id=1, status="finished")
    assert bad.startswith("error: invalid status")
    assert "pending|in_progress|done|failed|skipped" in bad
    assert await tools["update_task"].invoke(task_id=9, status="done") == (
        "error: no task #9"
    )
    assert (await tools["create_tasks"].invoke(tasks=[])).startswith("error:")


@pytest.mark.parametrize(
    ("goal", "expected"),
    [
        ("objective: A", "Goal:\nobjective: A\n\nYour task:\nfind the port"),
        (None, "Your task:\nfind the port"),
        ("  ", "Your task:\nfind the port"),
    ],
)
def test_brief_with_goal_combines_goal_and_brief(goal, expected):
    """Condition: goal present, missing, blank.
    Expected: goal section only when there is a goal."""
    assert brief_with_goal(goal, "find the port") == expected


def test_brief_with_goal_puts_request_before_the_task():
    """Condition: a request is given with the goal and the task.
    Expected: sections in order Goal, Request, Your task."""
    assert brief_with_goal("objective: A", "draft a plan", "build X") == (
        "Goal:\nobjective: A\n\nRequest:\nbuild X\n\nYour task:\ndraft a plan"
    )


def test_brief_with_goal_labels_a_summary():
    """Condition: the goal given is the summary.
    Expected: the summary label says the task below is the work."""
    assert brief_with_goal("Build A.", "do task 1", summary=True) == (
        "Goal (summary; your task below is what you do):\nBuild A.\n\n"
        "Your task:\ndo task 1"
    )
