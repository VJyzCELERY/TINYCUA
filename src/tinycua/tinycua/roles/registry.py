"""Agent roles and the builder that turns a role into an ``AgentSpec``.

Each role is a prompt file (``prompts/<role>.md``), a list of tool kinds and
a sandbox flag. Sandboxed roles write to a copy-on-write overlay under
``<data>/sandboxes/<agent_run_id>``; the Task Executor writes the real session
directory and every change is recorded in the change log.

Example:
    >>> ctx = RoleContext(db, session, data_dir, approvals, changes)
    >>> spec = build_spec(ctx, "task_analyzer", aid, extra_tools=delegation_tools)
    >>> await host.start(aid, spec, [brief])
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, Protocol

from tinycua_sdk import RunContext, Tool, tool

from tinycua.cua.display import DisplayManager
from tinycua.cua.frames import FrameStore
from tinycua.cua.tools import screen_tools
from tinycua.runtime.agents import AgentSpec, ToolGuard
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.memory import memory_tools
from tinycua.runtime.questions import Questions, ask_user_tool
from tinycua.store.db import Database
from tinycua.tools.browser import BROWSER_HINT
from tinycua.tools.files import file_tools
from tinycua.tools.process import AgentProcesses, process_tools
from tinycua.tools.python import PYTHON_HINT, ManagedPython
from tinycua.tools.results import OutputStore, read_output_tool
from tinycua.tools.shell import PROCESS_HINT, bash_tool, run_command
from tinycua.tools.web import web_tools
from tinycua.tools.workspace import Workspace

READ_ONLY_FILE_TOOLS = frozenset({"read", "ls", "grep", "find"})
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")
_WORKER_KINDS = ("files", "bash", "process", "web", "memory", "read_output")
_SUBAGENT_KINDS = (*_WORKER_KINDS, "screen")
# Planning roles may ask the user (ask_user); execution stays autonomous.
_PLANNER_KINDS = (*_SUBAGENT_KINDS, "ask_user")
# Every role may view and act on its own screen (one display per agent). Input
# reaches apps outside the sandbox, so approvals gate the act tools for every
# role; a sandboxed agent's screen_launch runs the app inside its own sandbox.


class RoleError(ValueError):
    """Unknown role, unsafe agent id, or a role that cannot run (safe to show)."""


class ApprovalGuards(Protocol):
    """What the builder needs from :class:`~tinycua.runtime.approvals.Approvals`."""

    def guard(self, session_id: str, *, sandboxed: bool) -> ToolGuard:
        """Return a ``before_tool`` guard for an agent in ``session_id``."""
        ...


@dataclass(frozen=True)
class Role:
    """One agent role.

    Attributes:
        name: Role name, also the ``AgentSpec.role``.
        prompt: Prompt file name under ``tinycua/roles/prompts``.
        tools: Tool kinds: ``read_files``, ``files``, ``bash``, ``web``,
            ``memory``, ``read_output``, ``screen`` (capture, window list,
            launch and input on the session's shared screen) or ``ask_user``
            (questions to the user, planning roles only).
        sandboxed: Writes go to a sandbox overlay instead of the workdir.
        priority: Use the LLM gate's priority lane (main agent only).
        turn_budget: Soft turn budget (see ``AgentSpec.turn_budget``).
        budget_note: What the budget nudge asks for.
    """

    name: str
    prompt: str
    tools: tuple[str, ...]
    sandboxed: bool
    priority: bool = False
    turn_budget: int = 0
    budget_note: str = ""

    def instructions(self) -> str:
        """Return the role's system prompt text."""
        path = resources.files("tinycua.roles") / "prompts" / self.prompt
        return path.read_text(encoding="utf-8")


def _role(name: str, tools: tuple[str, ...], sandboxed: bool, **kw: Any) -> Role:
    return Role(name, f"{name}.md", tools, sandboxed, **kw)


ROLES: dict[str, Role] = {
    r.name: r
    for r in (
        _role(
            "main",
            ("read_files", "web", "memory", "screen", "ask_user"),
            False,
            priority=True,
        ),
        _role("information_digester", _PLANNER_KINDS, True),
        _role("fact_finder", _SUBAGENT_KINDS, True),
        _role("task_analyzer", _PLANNER_KINDS, True),
        _role("task_assessor", _PLANNER_KINDS, True),
        _role(
            "task_executor",
            _SUBAGENT_KINDS,
            False,
            turn_budget=60,
            budget_note="Finish the current check, stop your processes and"
            " write your report now.",
        ),
        _role(
            "result_reviewer",
            _SUBAGENT_KINDS,
            True,
            turn_budget=30,
            budget_note="Finish the current check and give your verdict now;"
            " say in the review what you could not check.",
        ),
    )
}


@dataclass
class RoleContext:
    """Shared pieces every agent of one session is built from.

    Attributes:
        db: Runtime store.
        session: Session row (``id``, ``workdir``; approval mode is read per call).
        data_dir: Data directory holding ``sandboxes/`` and ``outputs/``.
        approvals: Source of ``before_tool`` approval guards.
        changes: Change log recording the Task Executor's real writes.
        searxng_url: SearXNG base URL; ``web_search`` only when set.
        allow_private: Let ``fetch_url`` reach non-public addresses.
        sandbox_unavailable: ``probe_sandbox`` result; when set, sandboxed
            roles cannot be built.
        displays: Virtual display manager; without it (or ``frames``) no
            screen tools are built.
        frames: Store for captured screen frames.
        python: TinyCUA's interpreter for ``bash`` (inherited ``PATH`` without).
        questions: Pending ``ask_user`` calls; without it no role gets
            ``ask_user``.
    """

    db: Database
    session: dict[str, Any]
    data_dir: Path
    approvals: ApprovalGuards
    changes: ChangeLog
    searxng_url: str | None = None
    allow_private: bool = False
    sandbox_unavailable: str | None = None
    displays: DisplayManager | None = None
    frames: FrameStore | None = None
    python: ManagedPython | None = None
    questions: Questions | None = None


@dataclass
class _Parts:
    ctx: RoleContext
    aid: str
    ws: Workspace
    store: OutputStore
    procs: AgentProcesses


def _bash(p: _Parts) -> list[Tool]:
    if p.ws.sandboxed:
        return [bash_tool(p.ws, p.store, env=p.procs.env)]
    return [_recorded_bash(p)]


def _screen(p: _Parts) -> list[Tool]:
    displays, frames = p.ctx.displays, p.ctx.frames
    if displays is None or frames is None:
        return []
    sid = p.ctx.session["id"]
    sandbox = p.ws if p.ws.sandboxed else None
    return screen_tools(
        displays, sid, p.ws.root, frames, agent_id=p.aid, can_act=True, sandbox=sandbox
    )


_KINDS: dict[str, Callable[[_Parts], list[Tool]]] = {
    "read_files": lambda p: [
        t for t in file_tools(p.ws) if t.name in READ_ONLY_FILE_TOOLS
    ],
    "files": lambda p: file_tools(p.ws),
    "bash": _bash,
    "web": lambda p: web_tools(p.ctx.searxng_url, p.ctx.allow_private),
    "memory": lambda p: memory_tools(p.ctx.db, p.aid),
    "read_output": lambda p: [read_output_tool(p.store)],
    "process": lambda p: process_tools(p.procs),
    "screen": _screen,
    "ask_user": lambda p: [] if p.ctx.questions is None else [ask_user_tool()],
}


def build_spec(
    ctx: RoleContext,
    role_name: str,
    agent_run_id: str,
    extra_tools: Sequence[Tool] = (),
) -> AgentSpec:
    """Build the ``AgentSpec`` for one agent run of ``role_name``.

    Args:
        ctx: Shared session pieces.
        role_name: A key of :data:`ROLES`.
        agent_run_id: The agent run (names its sandbox and output dirs).
        extra_tools: Caller tools (supervision, goal, delegation), appended last.

    Returns:
        The spec with the role's prompt, tools, priority and approval guard.

    Raises:
        RoleError: Unknown role, unsafe agent id, or sandbox unavailable.
    """
    role = ROLES.get(role_name)
    if role is None:
        raise RoleError(f"unknown role: {role_name}")
    if not _SAFE_ID.fullmatch(agent_run_id):
        raise RoleError(f"invalid agent run id: {agent_run_id!r}")
    if role.sandboxed and ctx.sandbox_unavailable:
        raise RoleError(f"role {role.name} is unavailable: {ctx.sandbox_unavailable}")
    ws = _workspace(ctx, role, agent_run_id)
    out_dir = ctx.data_dir / "outputs" / agent_run_id
    procs = AgentProcesses(ws, out_dir, agent_id=agent_run_id, python=ctx.python)
    parts = _Parts(ctx, agent_run_id, ws, OutputStore(out_dir), procs)
    tools = [t for kind in role.tools for t in _KINDS[kind](parts)]
    return AgentSpec(
        role=role.name,
        instructions=role.instructions(),
        tools=[*tools, *extra_tools],
        priority=role.priority,
        before_tool=_before_tool(ctx, role),
        on_end=_on_end(ctx, role, procs, agent_run_id),
        turn_budget=role.turn_budget,
        budget_note=role.budget_note,
    )


def _before_tool(ctx: RoleContext, role: Role) -> ToolGuard:
    """Return the guard: ``ask_user`` goes to Questions, the rest to approvals."""
    approval = ctx.approvals.guard(ctx.session["id"], sandboxed=role.sandboxed)
    questions = ctx.questions
    if questions is None or "ask_user" not in role.tools:
        return approval
    session_id = ctx.session["id"]

    async def before_tool(rc: RunContext, call: dict[str, Any]) -> Any | None:
        answer = await questions.intercept(session_id, rc.agent_id, call)
        return answer if answer is not None else await approval(rc, call)

    return before_tool


def _on_end(
    ctx: RoleContext, role: Role, procs: AgentProcesses, aid: str
) -> Callable[[], Awaitable[None]]:
    """Return the run-end hook: stop the agent's processes and its display.

    Main's display is kept: main's run ends after every turn, and its screen
    belongs to the session (stopped when the session is deleted).
    """

    async def on_end() -> None:
        await procs.close()
        if ctx.displays is not None and role.name != "main":
            ctx.displays.stop(aid)

    return on_end


def sandbox_upper(ctx: RoleContext, agent_run_id: str) -> Path:
    """Return the sandbox upper directory of a sandboxed agent."""
    return ctx.data_dir / "sandboxes" / agent_run_id / "upper"


def _workspace(ctx: RoleContext, role: Role, aid: str) -> Workspace:
    root = Path(ctx.session["workdir"])
    if role.sandboxed:
        return Workspace(root, upper=sandbox_upper(ctx, aid))
    return Workspace(root, on_change=ctx.changes.hook(ctx.session["id"], aid))


def _recorded_bash(p: _Parts) -> Tool:
    """Return a real-workdir ``bash`` that records the files each command changed."""
    changes, session_id = p.ctx.changes, p.ctx.session["id"]

    @tool(name="bash")
    async def bash(command: str, timeout: int = 120) -> dict:
        """Run a bash command in the session directory.

        Args:
            command: Command line to run.
            timeout: Seconds before it is killed (max 600).
        """
        before = changes.snapshot(p.ws.root)
        env = await p.procs.env()
        result = await run_command(p.ws, command, timeout, p.store, env=env)
        result["files_changed"] = await changes.record_snapshot_diff(
            session_id, p.aid, p.ws.root, before
        )
        return result

    bash.description = f"{bash.description} {PYTHON_HINT} {PROCESS_HINT} {BROWSER_HINT}"
    return bash
