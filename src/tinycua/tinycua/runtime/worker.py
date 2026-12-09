"""Workers: an Information Digester loop plus the subagents it delegates to.

A worker is one ``information_digester`` agent row whose ``worker_id`` is its
own id. The Information Digester plans and delegates through tools:
``find_facts`` (one FactFinder per question), ``draft_tasks`` (plan chain) and
``execute_task`` (execution chain); ``task_trace`` shows a task's chain.

Chains run every round in fresh agents, and every chain agent ends its run
with a tool (see ``handoff``): a valid call ends the run at once. Plan chain:
Task Analyzer (``propose_tasks``) -> Task Assessor (``approve_plan`` or
``revise_plan``); ``revise_plan`` runs a fresh analyzer (its child) and
assessor, at most ``MAX_ROUNDS`` times. An approved plan's tasks are created
by the runner: top-level for ``draft_tasks``, children of the failed task for
a replan. Execution chain: Task Executor -> Result Reviewer
(``approve_result``, ``request_fix`` or ``request_replan``), briefed from the
stored task; ``request_fix`` runs a fresh executor/reviewer pair (at most
``Workers.max_fix_rounds`` times: the ``max_fix_rounds`` setting, 0 = no
limit); ``request_replan`` or the executor's
``declare_blocker`` runs a plan chain on the failed task. The runner, not the
agents, counts rounds and enforces caps. Approval is explicit: only
``approve_plan`` / ``approve_result`` approve. The task is marked ``done``
(approved) or ``failed`` (replan). An analyzer, assessor or reviewer that
finishes without its tool gets one reminder on the same run; a chain agent
that still gave none, or failed, gets one fresh replacement; a second failure
is never approval: no tasks are created and an executed task stays
``in_progress``.

Every subagent starts with only the worker's goal and its brief. Planning
roles (``FULL_GOAL_ROLES``) get the full goal; every other role gets only the
goal summary, so it works on its own task, not the plan's acceptance. There is no
report tool: each agent's last message is its result, and the files it changed
are appended automatically. When the Information Digester's loop ends, its last
message is published as the worker's report in a ``worker.finished`` event.

Example:
    >>> workers = Workers(host, contexts, WorkStore(db))
    >>> wid = await workers.start_worker(session_id, "Add TOML support", main_id)
    >>> outcome = await workers.wait(wid)
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tinycua_sdk import Tool, tool

from tinycua.roles import ROLES, RoleContext, RoleError, build_spec, sandbox_upper
from tinycua.runtime.agents import TERMINAL, AgentHost, AgentSpec, new_agent_id
from tinycua.runtime.handoff import Handoff, handoff_tools
from tinycua.runtime.supervision import supervision_tools
from tinycua.runtime.work import (
    WorkStore,
    brief_with_goal,
    fact_tools,
    goal_tools,
    task_tools,
)
from tinycua.tools.workspace import Workspace

ContextFor = Callable[[str], Awaitable[RoleContext]]


MAX_ROUNDS = 3
# Default for the ``max_fix_rounds`` setting (review fix rounds per task).
DEFAULT_MAX_FIX_ROUNDS = 3
"""Revision rounds of a plan chain and fix rounds of an execution chain."""

FULL_GOAL_ROLES = frozenset({"information_digester", "task_analyzer", "task_assessor"})
"""Roles whose brief holds the full goal; other roles get only its summary."""

_PLAN = (
    "Draft a task plan for the goal and request above and submit it with"
    " propose_tasks. Do not create or change files."
)
_REMIND = {
    "task_analyzer": "You did not submit the plan. Call propose_tasks with the"
    " tasks now.",
    "task_assessor": "You did not give a verdict. Call approve_plan(review) or"
    " revise_plan(feedback).",
    "result_reviewer": "You did not give a verdict. Call approve_result(review),"
    " request_fix(findings) or request_replan(reason).",
}
"""One reminder for a chain agent that finished without its required tool."""
_ASSESS = (
    "Review this task plan.\nRequest: {brief}\n\nTasks:\n{tasks}\n\n"
    "Analyzer summary:\n{summary}"
)
_REVISE = (
    "Revise this task plan.\nRequest: {brief}\n\nPrevious tasks:\n{tasks}\n\n"
    "Task Assessor feedback:\n{feedback}\n\n"
    "Submit the whole revised plan with propose_tasks."
)
_REVIEW = (
    "Review the work on this task.\n{task}\n\nTask Executor's last message:\n{report}"
)
_FIX = (
    "{task}\n\nThe Result Reviewer asked for fixes:\n{findings}\n\n"
    "Fix these findings only; do not add other work. The rest of the task is"
    " already done.\n\nPrevious Task Executor's last message:\n{report}"
)
_REPLAN = (
    "This task failed and needs a new plan.\n{task}\n\n"
    "Last Task Executor message:\n{report}\n\nReviews:\n{reviews}\n\n"
    "Reason: {reason}\n\nPlan replacement tasks for it and submit them with"
    " propose_tasks."
)
_RUN_HINT = "Run them with execute_task(task_id)."
_REPLAN_RUN_HINT = (
    "Run the new tasks with execute_task(task_id); skip any you reject with"
    " update_task(task_id, status='skipped')."
)
_PLAN_FAILED = (
    "the plan was NOT reviewed and no tasks were created. Call draft_tasks"
    " again or report the failure."
)
_REPLAN_FAILED_HINT = (
    "The replacement plan was NOT reviewed: never create tasks from it."
    " Call draft_tasks for this task again or report the failure."
)
_TRACE_WIDTH = 100


@dataclass
class _Step:
    """One finished agent run of a chain.

    Attributes:
        aid: Agent id.
        answer: Its last message.
        files: ``files changed: ...`` line (Task Executor only, else empty).
        link: Its verdict/handoff record.
        error: Why it failed: it ended without an answer, or without its
            required tool (analyzer: ``submitted no plan``; assessor/reviewer:
            ``gave no verdict``); after the replacement also failed,
            ``<role> <first id> failed twice (<reason>)``.
    """

    aid: str
    answer: str
    files: str
    link: Handoff
    error: str | None

    @property
    def text(self) -> str:
        """The last message plus the files changed line, if any."""
        return f"{self.answer}\n{self.files}" if self.files else self.answer


@dataclass
class _Chain:
    """State of one ``draft_tasks`` or ``execute_task`` chain.

    Attributes:
        task: ``#N title`` of the executed task.
        brief: Executor brief: stored task text plus the Digester's notes.
    """

    session_id: str
    wid: str
    task_id: int | None = None
    task: str = ""
    brief: str = ""
    ids: list[str] = field(default_factory=list)
    rounds: int = 0
    reviews: list[str] = field(default_factory=list)
    report: str = ""


@dataclass
class _Plan:
    """Outcome of a plan chain: approved tasks and review, or an error."""

    tasks: list[dict[str, str]]
    review: str
    rounds: int
    error: str | None = None


def _numbered(tasks: list[dict[str, str]]) -> str:
    """Render tasks as ``1. title`` lines, each followed by its description."""
    if not tasks:
        return "none"
    return "\n\n".join(
        f"{n}. {t['title']}\n{t['description']}" for n, t in enumerate(tasks, 1)
    )


def _first_line(text: str | None) -> str:
    """Return the first non-empty line of ``text``, cut for a trace line."""
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "-")
    return line if len(line) <= _TRACE_WIDTH else line[: _TRACE_WIDTH - 1] + "…"


def _ancestors(row: dict[str, Any], rows: dict[str, dict]) -> list[dict]:
    """Return the ancestors of ``row`` inside ``rows``, nearest first."""
    found = []
    while row["parent_id"] in rows:
        row = rows[row["parent_id"]]
        found.append(row)
    return found


def _user(text: str) -> dict[str, str]:
    return {"role": "user", "content": text}


class Workers:
    """Start Information Digester workers and build specs for their agents."""

    def __init__(self, host: AgentHost, contexts: ContextFor, store: WorkStore) -> None:
        """Bind the workers to their runtime pieces.

        Args:
            host: Agent host running every agent.
            contexts: Returns the ``RoleContext`` of a session id.
            store: Goal, fact and task store.
        """
        self.host, self.contexts, self.store = host, contexts, store
        # Review fix rounds per task (the ``max_fix_rounds`` setting); 0 = no limit.
        self.max_fix_rounds = DEFAULT_MAX_FIX_ROUNDS
        self._watchers: dict[str, asyncio.Task[dict[str, Any] | None]] = {}
        self._links: dict[str, Handoff] = {}

    async def start_worker(self, session_id: str, goal: str, parent_id: str) -> str:
        """Create an Information Digester, store goal v1 and start it with the goal.

        Args:
            session_id: Session the worker runs in.
            goal: The user's request as the initial goal.
            parent_id: Agent that started the worker (the main agent).

        Returns:
            The worker id (the Information Digester's agent run id).

        Raises:
            ValueError: If ``goal`` is blank.
            RoleError: If the Information Digester cannot be built (no sandbox).
        """
        if not (goal or "").strip():
            msg = "goal is empty"
            raise ValueError(msg)
        title = goal.strip().splitlines()[0][:60]
        wid = new_agent_id("information_digester")
        await self._create(
            session_id,
            "information_digester",
            wid,
            parent_id=parent_id,
            worker_id=wid,
            title=title,
            brief=goal,
        )
        await self.store.set_goal(wid, goal)
        try:
            await self.continue_worker(wid, goal)
        except RoleError as exc:
            await self.host.finish(wid, "failed", None, str(exc))
            raise
        return wid

    async def continue_worker(self, worker_id: str, message: str) -> None:
        """Run a stopped Information Digester again with a new user message.

        Raises:
            RuntimeError: If the Information Digester is still running.
        """
        spec = await self.spec_for(worker_id)
        await self._cancel_orphans(worker_id)
        await self.host.start(worker_id, spec, [_user(message)])
        self._watchers[worker_id] = asyncio.create_task(self._watch(worker_id))

    async def _create(
        self, session_id: str, role: str, aid: str, **fields: Any
    ) -> None:
        """Create an agent row, recording the sandbox dir of sandboxed roles."""
        sandbox = None
        if ROLES[role].sandboxed:
            sandbox = str(sandbox_upper(await self.contexts(session_id), aid))
        await self.host.create(
            session_id, role, agent_id=aid, sandbox_dir=sandbox, **fields
        )

    async def _cancel_orphans(self, worker_id: str) -> None:
        """Cancel subagents a restart left interrupted under this worker.

        Their delegating tool call died with the old process, so nothing can
        resume them; the Information Digester delegates again if it still needs
        the work.
        """
        row = await self.host.get(worker_id)
        for agent in await self.host.list(row["session_id"]):
            orphan = agent["worker_id"] == worker_id and agent["id"] != worker_id
            if orphan and agent["status"] == "interrupted":
                await self.host.finish(agent["id"], "cancelled", None, None)

    async def wait(self, worker_id: str) -> dict[str, Any] | None:
        """Wait for the current Information Digester run and return its outcome.

        Returns:
            ``{worker_id, status, summary}``, or ``None`` when no run was
            started in this process.
        """
        watcher = self._watchers.get(worker_id)
        return None if watcher is None else await watcher

    async def cancel_worker(self, worker_id: str) -> bool:
        """Cancel a worker's whole tree, live or not.

        The Information Digester is cancelled and waited for first, so it cannot
        react to its subagents' cancellation or start new ones; then every subagent
        that has not ended. An Information Digester that was not running in this process
        gets its ``worker.finished`` (``cancelled``) event here; a running one
        gets it from its watcher.

        Returns:
            Whether anything was cancelled.
        """
        row = await self.host.get(worker_id)
        running = self.host.live(worker_id) is not None
        ended = row["status"] in TERMINAL and not running
        watcher = self._watchers.get(worker_id) if running else None
        if watcher is not None and watcher.done():
            watcher = None  # left from an earlier run (e.g. an ask_agent restart)
        if not ended:
            await self.host.cancel(worker_id)
            await self.host.wait(worker_id)
        cancelled = await self._cancel_subagents(row)
        if ended:
            return cancelled
        if watcher is not None:
            await watcher
        else:
            await self._publish(worker_id)
        return True

    async def _cancel_subagents(self, worker: dict[str, Any]) -> bool:
        """Cancel and wait for the worker's subagents that have not ended."""
        wid = worker["id"]
        ids = [
            a["id"]
            for a in await self.host.list(worker["session_id"])
            if a["worker_id"] == wid
            and a["id"] != wid
            and (a["status"] not in TERMINAL or self.host.live(a["id"]))
        ]
        for aid in ids:
            await self.host.cancel(aid)
            await self.host.wait(aid)
        return bool(ids)

    async def spec_for(self, agent_id: str) -> AgentSpec:
        """Rebuild the ``AgentSpec`` of an existing agent from its row.

        While the agent runs inside a chain it also gets its role's verdict
        and handoff tools.

        Raises:
            KeyError: If the agent does not exist.
            RoleError: If its role cannot be built.
        """
        row = await self.host.get(agent_id)
        ctx = await self.contexts(row["session_id"])
        role, wid = row["role"], row["worker_id"]
        extra: list[Tool] = []
        if role == "information_digester":
            extra = [
                *goal_tools(self.store, wid),
                *fact_tools(self.store, wid, agent_id),
                *task_tools(self.store, wid),
                *supervision_tools(
                    self.host, row["session_id"], scope=None, spec_for=self.spec_for
                ),
                *self._delegation_tools(row["session_id"], wid),
            ]
        elif wid:
            extra = fact_tools(self.store, wid, agent_id)
        link = self._links.get(agent_id)
        if link is not None:
            extra = [*extra, *handoff_tools(role, link)]
        return build_spec(ctx, role, agent_id, extra_tools=extra)

    async def _watch(self, wid: str) -> dict[str, Any] | None:
        """Publish the Information Digester's final message as the worker's report.

        There is no report tool: the last assistant message is the summary
        (a question in it is for the user, relayed by the main agent).
        """
        await self.host.wait(wid)
        return await self._publish(wid)

    async def _publish(self, wid: str) -> dict[str, Any]:
        """Publish the ended Information Digester's ``worker.finished`` event.

        Returns:
            ``{worker_id, status, summary}``; status is ``done``,
            ``cancelled`` or ``failed`` (any other end state).
        """
        row = await self.host.get(wid)
        status = row["status"] if row["status"] in ("done", "cancelled") else "failed"
        outcome = {
            "worker_id": wid,
            "status": status,
            "summary": row["result"] or row["error"] or status,
        }
        await self.host.bus.publish(
            row["session_id"], "worker.finished", outcome, agent_run_id=wid
        )
        return outcome

    async def _spawn(
        self,
        session_id: str,
        wid: str,
        role: str,
        brief: str,
        *,
        parent: str | None = None,
        task_id: int | None = None,
        link: Handoff | None = None,
        request: str | None = None,
        title: str | None = None,
    ) -> str:
        """Create, start and wait for one subagent of the worker on goal + brief.

        ``FULL_GOAL_ROLES`` get the full goal; other roles get its summary.

        Args:
            session_id: Session of the worker.
            wid: Worker id.
            role: Subagent role.
            brief: Its task brief.
            parent: Parent agent (defaults to the Information Digester).
            task_id: Task whose ``execute_task`` chain it belongs to.
            link: Chain context; gives it handoff tools while it runs.
            request: Requester's context, shown before the brief as information.
            title: Row title (``replaces <id>`` for a replacement chain agent).

        Returns:
            The agent id; its row holds the result or the error.
        """
        full = role in FULL_GOAL_ROLES
        goal = await (
            self.store.current_goal(wid)
            if full
            else self.store.current_goal_summary(wid)
        )
        aid = new_agent_id(role)
        await self._create(
            session_id,
            role,
            aid,
            parent_id=parent or wid,
            worker_id=wid,
            brief=brief,
            task_id=task_id,
            title=title,
        )
        message = brief_with_goal(goal, brief, request, summary=not full)
        await self._run(aid, message, link)
        return aid

    async def _run(self, aid: str, message: str, link: Handoff | None) -> None:
        """Start an existing subagent with one more user message and wait for it.

        Args:
            aid: Agent id.
            message: The new user message.
            link: Chain context; gives it handoff tools while it runs.
        """
        if link is not None:
            self._links[aid] = link
        try:
            spec = await self.spec_for(aid)
            await self.host.start(aid, spec, [_user(message)])
            await self.host.wait(aid)
        except RoleError as exc:
            await self.host.finish(aid, "failed", None, str(exc))
        finally:
            self._links.pop(aid, None)

    async def _delegate(
        self, session_id: str, wid: str, role: str, brief: str
    ) -> tuple[str, str]:
        """Run one subagent of the worker on goal + brief.

        Returns:
            ``(agent_id, final answer or error text)``.
        """
        aid = await self._spawn(session_id, wid, role, brief)
        return aid, await self._answer(session_id, role, aid)

    async def _answer(self, session_id: str, role: str, aid: str) -> str:
        """Return a finished subagent's last message plus files changed."""
        row = await self.host.get(aid)
        answer = row["result"] or (
            f"error: {role} {row['status']}: {row['error'] or 'no answer'}"
        )
        return f"{answer}\n{await self._touched(session_id, role, aid)}"

    async def _touched(self, session_id: str, role: str, aid: str) -> str:
        """List the files an agent changed, so it need not report them itself.

        Sandboxed agents: the files in their sandbox upper layer. Real-workdir
        agents: their recorded ``file_changes`` rows.

        Returns:
            ``files changed: a, b`` (``(sandbox only)`` when sandboxed), with a
            ``deleted:`` part for sandbox deletions, or ``files changed: none``.
        """
        if not ROLES[role].sandboxed:
            return await self._changed(session_id, [aid])
        ctx = await self.contexts(session_id)
        upper = sandbox_upper(ctx, aid)
        changes = Workspace(Path(ctx.session["workdir"]), upper=upper).sandbox_changes()
        text = (
            f"files changed (sandbox only): {', '.join(changes['changed']) or 'none'}"
        )
        if changes["deleted"]:
            text += f"; deleted: {', '.join(changes['deleted'])}"
        return text

    async def _changed(self, session_id: str, aids: list[str]) -> str:
        """Return ``files changed: ...`` from the agents' ``file_changes`` rows."""
        paths = {
            row["path"]
            for aid in aids
            for row in await self.host.db.fetch_all(
                "SELECT DISTINCT path FROM file_changes WHERE session_id = ?"
                " AND agent_run_id = ?",
                (session_id, aid),
            )
        }
        return f"files changed: {', '.join(sorted(paths)) or 'none'}"

    async def _step(
        self,
        chain: _Chain,
        role: str,
        brief: str,
        parent: str,
        *,
        capped: bool = False,
        request: str | None = None,
    ) -> _Step:
        """Run one fresh chain agent; a failed one gets one fresh replacement.

        The replacement has the same role, brief and parent and is not a
        round. If it fails too, the step's error says both failed: a failure
        is never an approval.
        """
        args = (chain, role, brief, parent, capped, request)
        first = await self._attempt(*args)
        if first.error is None:
            return first
        second = await self._attempt(*args, replaces=first.aid)
        if second.error is not None:
            second.error = f"{role} {first.aid} failed twice ({second.error})"
        return second

    async def _attempt(
        self,
        chain: _Chain,
        role: str,
        brief: str,
        parent: str,
        capped: bool,
        request: str | None,
        replaces: str | None = None,
    ) -> _Step:
        """Run one chain agent and read its answer, verdict and failure.

        An analyzer, assessor or reviewer that finishes without its tool gets
        one reminder on the same run; without it after that, it failed.
        """
        link = Handoff(capped=capped)
        aid = await self._spawn(
            chain.session_id,
            chain.wid,
            role,
            brief,
            parent=parent,
            task_id=chain.task_id,
            link=link,
            request=request,
            title=f"replaces {replaces}" if replaces else None,
        )
        chain.ids.append(aid)
        row = await self.host.get(aid)
        remind = _REMIND.get(role)
        if remind and link.tool is None and row["status"] == "done":
            await self._run(aid, remind, link)
            row = await self.host.get(aid)
        files = ""
        if role == "task_executor":
            files = await self._touched(chain.session_id, role, aid)
        error = None
        if link.tool is None and row["status"] != "done":
            error = f"{row['status']}: {row['error'] or 'no answer'}"
        elif link.tool is None and remind:
            error = (
                "submitted no plan" if role == "task_analyzer" else "gave no verdict"
            )
        return _Step(aid, row["result"] or "", files, link, error)

    async def _plan_chain(
        self, chain: _Chain, brief: str, parent: str, *, request: str | None = None
    ) -> _Plan:
        """Task Analyzer -> Task Assessor; ``revise_plan`` runs a fresh pair.

        At most ``MAX_ROUNDS`` revisions; then ``revise_plan`` refuses and the
        assessor must call ``approve_plan``. With ``request`` (the Digester's
        brief) the first analyzer gets it as information and ``brief`` as its
        task. An analyzer without a proposal or an assessor without a verdict
        (each after its one reminder and one replacement in ``_step``) ends
        the chain with an error: the plan was not approved.
        """
        analyzer_brief, rounds, asked = brief, 0, request or brief
        while True:
            analyzer = await self._step(
                chain,
                "task_analyzer",
                analyzer_brief,
                parent,
                request=request if rounds == 0 else None,
            )
            if analyzer.error:
                return _Plan([], "", rounds, analyzer.error)
            tasks = analyzer.link.tasks or []
            assessor = await self._step(
                chain,
                "task_assessor",
                _ASSESS.format(
                    brief=asked,
                    tasks=_numbered(tasks),
                    summary=analyzer.answer or "none",
                ),
                analyzer.aid,
                capped=rounds >= MAX_ROUNDS,
            )
            if assessor.error:
                return _Plan(tasks, "", rounds, assessor.error)
            if assessor.link.tool == "approve_plan":
                return _Plan(tasks, assessor.answer, rounds)
            rounds += 1
            parent = assessor.aid
            analyzer_brief = _REVISE.format(
                brief=asked, tasks=_numbered(tasks), feedback=assessor.link.text
            )

    async def _settle(self, wid: str, plan: _Plan, parent_id: int | None = None) -> str:
        """Create an approved plan's tasks and describe them.

        Args:
            wid: Worker id.
            plan: Plan chain outcome.
            parent_id: Task the new tasks are children of (replan), if any.

        Returns:
            ``approved (rounds: N); created tasks #a, #b`` plus one
            ``#id title`` line per task, or for a failed chain
            ``error: <error>; the plan was NOT reviewed ...`` without the
            proposal (an unapproved plan is never offered).
        """
        if plan.error:
            return f"error: {plan.error}; {_PLAN_FAILED}"
        ids = await self.store.create_tasks(wid, plan.tasks, parent_id)
        under = f" (subtasks of #{parent_id})" if parent_id is not None else ""
        lines = "\n".join(
            f"#{i} {t['title']}" for i, t in zip(ids, plan.tasks, strict=True)
        )
        created = ", ".join(f"#{i}" for i in ids)
        return (
            f"approved (rounds: {plan.rounds}); created tasks {created}{under}\n{lines}"
        )

    async def _exec_chain(self, chain: _Chain) -> str:
        """Task Executor -> Result Reviewer, with fix rounds and one replan.

        Returns:
            The APPROVED or REPLAN text for the Information Digester, or an
            error when a chain agent ended without an answer.
        """
        brief, parent = chain.brief, chain.wid
        while True:
            executor = await self._step(chain, "task_executor", brief, parent)
            if executor.error:
                return self._stopped(chain, executor.error)
            chain.report = executor.text
            if executor.link.tool:
                return await self._replan(chain, executor)
            reviewer = await self._step(
                chain,
                "result_reviewer",
                _REVIEW.format(task=chain.brief, report=executor.text),
                executor.aid,
                capped=0 < self.max_fix_rounds <= chain.rounds,
            )
            if reviewer.error:
                return self._stopped(chain, reviewer.error)
            chain.reviews.append(reviewer.answer)
            if reviewer.link.tool == "approve_result":
                return await self._approved(chain, executor, reviewer)
            if reviewer.link.tool == "request_replan":
                return await self._replan(chain, reviewer)
            chain.rounds += 1
            parent = reviewer.aid
            brief = _FIX.format(
                task=chain.brief,
                findings=reviewer.link.text,
                report=executor.text,
            )

    def _stopped(self, chain: _Chain, error: str) -> str:
        """Describe a chain stopped by an agent that failed twice (not reviewed)."""
        return (
            f"NOT REVIEWED task #{chain.task_id}: {error}; the task stays in"
            " progress. Call execute_task again or report the failure.\n"
            f"agents: {', '.join(chain.ids)}"
        )

    async def _approved(self, chain: _Chain, executor: _Step, reviewer: _Step) -> str:
        """Mark the task done and summarize the approved chain."""
        await self.store.update_task(chain.wid, chain.task_id, "done", executor.answer)
        executors = [i for i in chain.ids if i.startswith("task_executor-")]
        files = await self._changed(chain.session_id, executors)
        return (
            f"APPROVED task {chain.task} (fix rounds: {chain.rounds});"
            f" task marked done.\nResult:\n{executor.answer}\n{files}\n\n"
            f"Final review:\n{reviewer.answer}\n\nagents: {', '.join(chain.ids)}"
        )

    async def _replan(self, chain: _Chain, point: _Step) -> str:
        """Run a plan chain on the failed task; mark it failed; summarize.

        An approved replan's tasks are created as children of the failed task.
        """
        reason = point.link.text
        brief = _REPLAN.format(
            task=chain.brief,
            report=chain.report,
            reviews="\n---\n".join(chain.reviews) or "none",
            reason=reason,
        )
        plan = await self._plan_chain(chain, brief, point.aid)
        outcome = await self._settle(chain.wid, plan, chain.task_id)
        await self.store.update_task(chain.wid, chain.task_id, "failed", reason)
        last = chain.reviews[-1] if chain.reviews else "none"
        hint = _REPLAN_FAILED_HINT if plan.error else _REPLAN_RUN_HINT
        return (
            f"REPLAN task {chain.task} (fix rounds: {chain.rounds});"
            f" task marked failed.\nFailure: {point.aid}: {reason}\n\n"
            f"Last review:\n{last}\n\nReplan {outcome}\n\n"
            f"Task Assessor's final word:\n{plan.review or 'none'}\n\n"
            f"agents: {', '.join(chain.ids)}\n{hint}"
        )

    async def _trace(self, wid: str, task_id: int) -> str:
        """List the agents of one of the worker's tasks, indented by depth."""
        if not any(t["id"] == task_id for t in await self.store.list_tasks(wid)):
            return f"error: no task #{task_id}"
        rows = await self.host.db.fetch_all(
            "SELECT id, parent_id, role, status, result, title FROM agent_runs"
            " WHERE worker_id = ? AND task_id = ? ORDER BY created_at",
            (wid, task_id),
        )
        if not rows:
            return f"no agents ran for task #{task_id}"
        by_id = {r["id"]: r for r in rows}
        lines = []
        for row in rows:
            up = _ancestors(row, by_id)
            rnd = sum(a["role"] == row["role"] for a in up)
            ref = row["id"]
            if (row["title"] or "").startswith("replaces "):
                ref += f", {row['title']}"
            lines.append(
                f"{'  ' * len(up)}{row['role']} [{row['status']}] round {rnd}:"
                f" {_first_line(row['result'])} ({ref})"
            )
        lines.append("Use read_transcript(agent_id) for an agent's details.")
        return "\n".join(lines)

    async def _task_text(self, wid: str, task_id: int, notes: str) -> tuple[str, str]:
        """Return ``(#N title, Executor brief)`` of a stored task.

        The brief is ``Task #N title``, the stored description and, when given,
        the Information Digester's notes.
        """
        task = next(t for t in await self.store.list_tasks(wid) if t["id"] == task_id)
        head = f"#{task['id']} {task['title']}"
        brief = f"Task {head}\n{task['description'] or ''}".rstrip()
        if notes.strip():
            brief += f"\n\nNotes from the Information Digester:\n{notes.strip()}"
        return head, brief

    def _delegation_tools(self, session_id: str, wid: str) -> list[Tool]:
        """Build the Information Digester's delegation tools for one worker."""
        run = self._delegate

        @tool(name="find_facts")
        async def find_facts(questions: list[str]) -> str:
            """Ask FactFinders: one agent per question, answers come back together.

            Args:
                questions: Short, separate questions.
            """
            asked = [q.strip() for q in questions or [] if str(q).strip()]
            if not asked:
                return "error: give at least one question"
            found = await asyncio.gather(
                *(run(session_id, wid, "fact_finder", q) for q in asked)
            )
            return "\n\n".join(
                f"[{aid}] Q: {q}\nA: {answer}"
                for q, (aid, answer) in zip(asked, found, strict=True)
            )

        @tool(name="draft_tasks")
        async def draft_tasks(brief: str) -> str:
            """Get a task plan checked by the Task Assessor; creates its tasks.

            Args:
                brief: What the plan must cover.
            """
            if not (brief or "").strip():
                return "error: brief is empty"
            chain = _Chain(session_id, wid)
            plan = await self._plan_chain(chain, _PLAN, wid, request=brief)
            if plan.error:
                return f"PLAN {await self._settle(wid, plan)}\nagents: " + ", ".join(
                    chain.ids
                )
            return (
                f"PLAN {await self._settle(wid, plan)}\n\n"
                f"Final review:\n{plan.review or 'none'}\n\n"
                f"agents: {', '.join(chain.ids)}\n{_RUN_HINT}"
            )

        @tool(name="execute_task")
        async def execute_task(task_id: int, notes: str = "") -> str:
            """Do one stored task: Task Executor, checked by the Result Reviewer.

            Args:
                task_id: Task number from the plan.
                notes: Extra context for the Task Executor (optional).
            """
            try:
                await self.store.update_task(wid, task_id, "in_progress")
            except ValueError as exc:
                return f"error: {exc}"
            head, brief = await self._task_text(wid, task_id, notes or "")
            return await self._exec_chain(_Chain(session_id, wid, task_id, head, brief))

        @tool(name="task_trace")
        async def task_trace(task_id: int) -> str:
            """List the agents that worked on a task, one line each.

            Args:
                task_id: Task number.
            """
            return await self._trace(wid, task_id)

        return [find_facts, draft_tasks, execute_task, task_trace]
