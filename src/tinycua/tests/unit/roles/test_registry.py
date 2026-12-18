"""Tests for the role registry and agent spec builder (tinycua/roles)."""

import asyncio
import shutil

import pytest
from tinycua_sdk import RunContext, tool

from tinycua.cua.display import DisplayManager
from tinycua.cua.frames import FrameStore
from tinycua.cua.tools import ACT_TOOLS, VIEW_TOOLS
from tinycua.roles import ROLES, RoleContext, RoleError, build_spec
from tinycua.runtime.approvals import Approvals
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.questions import Questions
from tinycua.runtime.sessions import Sessions
from tinycua.tools.python import PYTHON_HINT

SUBAGENT_TOOLS = {
    "read",
    "write",
    "edit",
    "ls",
    "find",
    "grep",
    "bash",
    "process_start",
    "process_output",
    "process_stop",
    "process_list",
    "fetch_url",
    "recall",
    "pin",
    "mark",
    "read_output",
}


@tool(name="start_worker")
def start_worker(goal: str) -> str:
    """Fake caller-supplied tool.

    Args:
        goal: Goal.
    """
    return goal


class RecordingApprovals:
    """Approvals stand-in that records how guards were requested."""

    def __init__(self):
        self.calls = []

    def guard(self, session_id, *, sandboxed):
        self.calls.append((session_id, sandboxed))

        async def before_tool(ctx, call):
            return None

        return before_tool


@pytest.fixture
async def session(db, tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    sessions = Sessions(db, tmp_path / "data")
    return await sessions.create(title="t", workdir=str(workdir), approval_mode="ask")


@pytest.fixture
def make_ctx(db, tmp_path, session):
    def make(**overrides):
        fields = {
            "db": db,
            "session": session,
            "data_dir": tmp_path / "data",
            "approvals": RecordingApprovals(),
            "changes": ChangeLog(db, tmp_path / "data" / "blobs"),
        }
        return RoleContext(**{**fields, **overrides})

    return make


def _names(spec):
    return {t.name for t in spec.tools}


async def _call(spec, name, **kwargs):
    return await next(t for t in spec.tools if t.name == name).invoke(**kwargs)


def test_registry_lists_all_roles_with_prompts():
    """Condition: every registered role. Expected: seven roles, non-empty prompts,
    only Task Executor and main are unsandboxed, only main has priority."""
    assert set(ROLES) == {
        "main",
        "information_digester",
        "fact_finder",
        "task_analyzer",
        "task_assessor",
        "task_executor",
        "result_reviewer",
    }
    assert all(len(role.instructions().strip()) > 50 for role in ROLES.values())
    assert {n for n, r in ROLES.items() if not r.sandboxed} == {"main", "task_executor"}
    assert {n for n, r in ROLES.items() if r.priority} == {"main"}


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("main", {"read", "ls", "find", "grep", "fetch_url", "recall", "pin", "mark"}),
        ("information_digester", SUBAGENT_TOOLS),
        ("fact_finder", SUBAGENT_TOOLS),
        ("task_analyzer", SUBAGENT_TOOLS),
        ("task_assessor", SUBAGENT_TOOLS),
        ("result_reviewer", SUBAGENT_TOOLS),
        ("task_executor", SUBAGENT_TOOLS),
    ],
)
def test_build_spec_gives_role_tool_set(make_ctx, role, expected):
    """Condition: build each role without SearXNG. Expected: its tool names,
    its prompt as instructions, and main alone on the priority lane."""
    spec = build_spec(make_ctx(), role, f"{role}-1")
    assert _names(spec) == expected
    assert spec.role == role
    assert spec.instructions == ROLES[role].instructions()
    assert spec.priority is (role == "main")


@pytest.mark.parametrize("role", sorted(ROLES))
def test_every_role_can_view_and_act_on_its_screen(make_ctx, tmp_path, role):
    """Condition: a display manager and frame store in the context.
    Expected: every role gets the view tools and the launch and input tools
    (each agent has its own screen)."""
    data = tmp_path / "data"
    ctx = make_ctx(displays=DisplayManager(data), frames=FrameStore(data))
    screen = {n for n in _names(build_spec(ctx, role, f"{role}-1")) if "screen" in n}
    assert screen == VIEW_TOOLS | ACT_TOOLS


@pytest.mark.skipif(
    shutil.which("Xvfb") is None or shutil.which("bwrap") is None,
    reason="needs Xvfb and bubblewrap",
)
@pytest.mark.parametrize(
    ("role", "sandboxed"), [("task_assessor", True), ("task_executor", False)]
)
async def test_screen_launch_follows_the_role_sandbox(
    make_ctx, session, tmp_path, role, sandboxed
):
    """Condition: a role's screen_launch runs a command writing ``marker``.
    Expected: a sandboxed role's write lands only in its sandbox upper dir;
    the Task Executor's write lands in the real session directory."""
    data = tmp_path / "data"
    displays = DisplayManager(data)
    ctx = make_ctx(displays=displays, frames=FrameStore(data))
    aid = f"{role}-1"
    try:
        await _call(
            build_spec(ctx, role, aid), "screen_launch", command="echo hi > marker"
        )
        real = tmp_path / "work" / "marker"
        upper = data / "sandboxes" / aid / "upper" / "marker"
        expected = upper if sandboxed else real
        for _ in range(200):
            if expected.exists():
                break
            await asyncio.sleep(0.05)
        assert expected.read_text() == "hi\n"
        assert real.exists() is not sandboxed
    finally:
        displays.stop_all()


@pytest.mark.skipif(shutil.which("Xvfb") is None, reason="needs Xvfb")
@pytest.mark.parametrize(
    ("role", "stopped"), [("task_executor", True), ("main", False)]
)
async def test_run_end_stops_the_agent_display_except_main(
    make_ctx, tmp_path, role, stopped
):
    """Condition: an agent used its screen, then its run ends (on_end).
    Expected: its display is stopped; main's stays for the session (main's run
    ends after every turn)."""
    data = tmp_path / "data"
    displays = DisplayManager(data)
    ctx = make_ctx(displays=displays, frames=FrameStore(data))
    aid = f"{role}-1"
    spec = build_spec(ctx, role, aid)
    try:
        await _call(spec, "screen_windows")
        assert displays.get(aid) is not None
        await spec.on_end()
        assert (displays.get(aid) is None) is stopped
    finally:
        displays.stop_all()


def test_build_spec_adds_web_search_and_extra_tools(make_ctx):
    """Condition: SearXNG configured and a caller tool. Expected: web_search
    present and the extra tool appended last."""
    ctx = make_ctx(searxng_url="http://127.0.0.1:8888")
    spec = build_spec(ctx, "main", "main-1", extra_tools=[start_worker])
    assert "web_search" in _names(spec)
    assert spec.tools[-1] is start_worker


def test_build_spec_requests_guard_by_sandbox_flag(make_ctx, session):
    """Condition: task_analyzer then task_executor. Expected: guard asked as sandboxed
    for the Task Analyzer and as real for the Task Executor."""
    ctx = make_ctx()
    build_spec(ctx, "task_analyzer", "task_analyzer-1")
    build_spec(ctx, "task_executor", "task_executor-1")
    assert ctx.approvals.calls == [(session["id"], True), (session["id"], False)]


async def test_sandboxed_role_bypasses_approval_in_ask_mode(make_ctx, db):
    """Condition: real Approvals, ask-mode session, sandboxed result_reviewer calls
    bash. Expected: guard lets the call through without a request."""
    spec = build_spec(
        make_ctx(approvals=Approvals(db, None)), "result_reviewer", "rev-1"
    )
    ctx = RunContext(run_id="r", agent_id="rev-1", agent=None)
    assert await spec.before_tool(ctx, {"name": "bash", "arguments": {}}) is None


async def test_sandboxed_role_writes_only_to_overlay(make_ctx, session, tmp_path):
    """Condition: fact finder writes a file. Expected: it lands in
    <data>/sandboxes/<id>/upper, the workdir is untouched, nothing recorded."""
    ctx = make_ctx()
    spec = build_spec(ctx, "fact_finder", "ff-1")
    await _call(spec, "write", path="notes.md", content="hi\n")
    upper = tmp_path / "data" / "sandboxes" / "ff-1" / "upper"
    assert (upper / "notes.md").read_text() == "hi\n"
    assert not (tmp_path / "work" / "notes.md").exists()
    assert await ctx.changes.list(session["id"]) == []


async def test_task_executor_writes_real_files_and_records_changes(
    make_ctx, session, tmp_path
):
    """Condition: task_executor writes a file. Expected: real workdir file and one
    recorded change attributed to the Task Executor."""
    ctx = make_ctx()
    spec = build_spec(ctx, "task_executor", "exec-1")
    await _call(spec, "write", path="out.txt", content="done\n")
    assert (tmp_path / "work" / "out.txt").read_text() == "done\n"
    rows = await ctx.changes.list(session["id"])
    assert [(r["path"], r["agent_run_id"]) for r in rows] == [("out.txt", "exec-1")]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
async def test_task_executor_bash_records_snapshot_diff(make_ctx, session, tmp_path):
    """Condition: task_executor bash creates a file. Expected: command output plus
    the file change recorded in the change log."""
    ctx = make_ctx()
    spec = build_spec(ctx, "task_executor", "exec-2")
    result = await _call(spec, "bash", command="echo made > made.txt && echo ok")
    assert result["exit_code"] == 0
    assert "ok" in result["output"]
    assert result["files_changed"] == 1
    rows = await ctx.changes.list(session["id"])
    assert [(r["path"], r["agent_run_id"]) for r in rows] == [("made.txt", "exec-2")]


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bubblewrap")
@pytest.mark.parametrize("role", ["task_executor", "task_analyzer"])
async def test_bash_runs_on_managed_python(make_ctx, ready_python, role):
    """Condition: a real-write and a sandboxed role's bash runs python3.
    Expected: both resolve TinyCUA's interpreter; the description says so."""
    spec = build_spec(make_ctx(python=ready_python), role, f"{role}-1")
    bash = next(t for t in spec.tools if t.name == "bash")
    result = await bash.invoke(command="python3 -c 'import sys; print(sys.executable)'")
    assert result["output"].strip() == str(ready_python.bin_dir / "python3")
    assert PYTHON_HINT in bash.description


def test_sandboxed_role_unavailable_when_probe_failed(make_ctx):
    """Condition: sandbox probe reported a reason. Expected: sandboxed roles
    raise RoleError with it; main and Task Executor still build."""
    ctx = make_ctx(sandbox_unavailable="bwrap is not installed")
    with pytest.raises(RoleError, match="bwrap is not installed"):
        build_spec(ctx, "information_digester", "dig-1")
    assert build_spec(ctx, "task_executor", "exec-1").role == "task_executor"
    assert build_spec(ctx, "main", "main-1").role == "main"


@pytest.mark.parametrize(
    ("role", "agent_run_id"),
    [("planner", "planner-1"), ("task_analyzer", "../escape"), ("task_analyzer", "")],
)
def test_build_spec_rejects_unknown_role_or_unsafe_id(make_ctx, role, agent_run_id):
    """Condition: unknown role or a path-like agent id. Expected: RoleError."""
    with pytest.raises(RoleError):
        build_spec(make_ctx(), role, agent_run_id)


@pytest.mark.parametrize(
    ("role", "budget", "asks"),
    [
        ("task_executor", 60, "report"),
        ("result_reviewer", 30, "verdict"),
        ("main", 0, ""),
    ],
)
def test_soft_turn_budget_per_role(make_ctx, role, budget, asks):
    """Condition: build Executor, Reviewer and main specs.
    Expected: 60/30 soft turn budgets with a wrap-up note; none for main."""
    spec = build_spec(make_ctx(), role, f"{role}-1")
    assert spec.turn_budget == budget
    assert asks in spec.budget_note


PLANNING_ROLES = {"main", "information_digester", "task_analyzer", "task_assessor"}


@pytest.mark.parametrize("role", sorted(ROLES))
def test_only_planning_roles_get_ask_user(make_ctx, runtime_questions, role):
    """Condition: build each role with a Questions service in the context.
    Expected: ask_user only for main, Digester, Analyzer and Assessor."""
    spec = build_spec(make_ctx(questions=runtime_questions), role, f"{role}-1")
    assert ("ask_user" in _names(spec)) is (role in PLANNING_ROLES)


async def test_before_tool_answers_ask_user_and_defers_other_tools(
    make_ctx, runtime_questions
):
    """Condition: a spec built with Questions; an invalid ask_user call and a
    bash call reach its before_tool.
    Expected: ask_user is handled by Questions (an error result here); bash
    falls through to the approval guard (None)."""
    approvals = RecordingApprovals()
    ctx = make_ctx(questions=runtime_questions, approvals=approvals)
    spec = build_spec(ctx, "task_analyzer", "task_analyzer-1")
    rc = RunContext(run_id="r", agent_id="task_analyzer-1", agent=None)
    ask = {"id": "c1", "name": "ask_user", "arguments": {"questions": []}}
    assert str(await spec.before_tool(rc, ask)).startswith("error:")
    bash = {"id": "c2", "name": "bash", "arguments": {"command": "ls"}}
    assert await spec.before_tool(rc, bash) is None
    assert approvals.calls == [(ctx.session["id"], True)]


@pytest.fixture
def runtime_questions():
    """A Questions service; these tests never reach its host."""
    return Questions(host=None)
