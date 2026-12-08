"""Workers: an Information Digester loop plus the subagents it delegates to.

A worker is one ``information_digester`` agent row whose ``worker_id`` is its
own id. The Information Digester plans, delegates and judges through tools:
``find_facts`` (one FactFinder per question), ``draft_tasks`` (Task Analyzer
then Task Assessor) and ``execute_task`` (Task Executor then Result Reviewer).
Every subagent starts with only the worker's goal and its brief. There is no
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
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tinycua_sdk import Tool, tool

from tinycua.roles import ROLES, RoleContext, RoleError, build_spec, sandbox_upper
from tinycua.runtime.agents import TERMINAL, AgentHost, AgentSpec, new_agent_id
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


MAX_FIX_ROUNDS = 2
_FIX = (
    "The checker asked for changes:\n{feedback}\n\n"
    "Fix them. Your last message is your updated result."
)
_RECHECK = "Check the updated result:\n{work}"


@dataclass(frozen=True)
class _Pair:
    """A maker agent whose result a checker agent reviews."""

    maker: str
    brief: str
    checker: str
    review: Callable[[str], str]
    fix_word: str


def _verdict(text: str) -> str:
    """Return the first word of a checker's answer, e.g. ``READY``."""
    match = re.match(r"[^A-Za-z]*([A-Za-z_]+)", text)
    return match.group(1).upper() if match else ""


def _round_note(rounds: int, verdict: str, fix_word: str) -> str:
    if _verdict(verdict) == fix_word:
        return f"\n\n(still {fix_word} after {rounds} fix rounds; you decide)"
    if rounds:
        return f"\n\n(revised {rounds} time{'s' if rounds > 1 else ''})"
    return ""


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
        self._watchers: dict[str, asyncio.Task[dict[str, Any] | None]] = {}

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

    async def _delegate(
        self, session_id: str, wid: str, role: str, brief: str
    ) -> tuple[str, str]:
        """Run one subagent of the worker on goal + brief.

        Returns:
            ``(agent_id, final answer or error text)``.
        """
        goal = await self.store.current_goal(wid)
        aid = new_agent_id(role)
        await self._create(
            session_id, role, aid, parent_id=wid, worker_id=wid, brief=brief
        )
        try:
            spec = await self.spec_for(aid)
        except RoleError as exc:
            await self.host.finish(aid, "failed", None, str(exc))
            return aid, f"error: {exc}"
        await self.host.start(aid, spec, [_user(brief_with_goal(goal, brief))])
        return aid, await self._answer(session_id, role, aid)

    async def _resume(self, session_id: str, role: str, aid: str, message: str) -> str:
        """Continue a finished subagent in its own session with ``message``."""
        await self.host.start(aid, await self.spec_for(aid), [_user(message)])
        return await self._answer(session_id, role, aid)

    async def _answer(self, session_id: str, role: str, aid: str) -> str:
        """Wait for a subagent and return its last message plus files changed."""
        answer = await self.host.wait(aid)
        if not answer:
            row = await self.host.get(aid)
            answer = f"error: {role} {row['status']}: {row['error'] or 'no answer'}"
        return f"{answer}\n{await self._touched(session_id, role, aid)}"

    async def _checked(self, session_id: str, wid: str, pair: _Pair) -> str:
        """Run maker then checker; loop the checker's fix requests back.

        While the checker's verdict asks for a fix (at most ``MAX_FIX_ROUNDS``
        times), the same maker gets the feedback in its own session and the
        same checker checks the new result. The Digester then judges.

        Returns:
            Both agents' last messages with their ids and a round note.
        """
        maker_id, work = await self._delegate(session_id, wid, pair.maker, pair.brief)
        checker_id, verdict = await self._delegate(
            session_id, wid, pair.checker, pair.review(work)
        )
        rounds = 0
        while _verdict(verdict) == pair.fix_word and rounds < MAX_FIX_ROUNDS:
            rounds += 1
            work = await self._resume(
                session_id, pair.maker, maker_id, _FIX.format(feedback=verdict)
            )
            verdict = await self._resume(
                session_id, pair.checker, checker_id, _RECHECK.format(work=work)
            )
        note = _round_note(rounds, verdict, pair.fix_word)
        return (
            f"[{maker_id}] {pair.maker}:\n{work}\n\n"
            f"[{checker_id}] {pair.checker}:\n{verdict}{note}"
        )

    async def _touched(self, session_id: str, role: str, aid: str) -> str:
        """List the files an agent changed, so it need not report them itself.

        Sandboxed agents: the files in their sandbox upper layer. Real-workdir
        agents: their recorded ``file_changes`` rows.

        Returns:
            ``files changed: a, b`` (``(sandbox only)`` when sandboxed), with a
            ``deleted:`` part for sandbox deletions, or ``files changed: none``.
        """
        if not ROLES[role].sandboxed:
            rows = await self.host.db.fetch_all(
                "SELECT DISTINCT path FROM file_changes WHERE session_id = ?"
                " AND agent_run_id = ? ORDER BY path",
                (session_id, aid),
            )
            paths = ", ".join(r["path"] for r in rows) or "none"
            return f"files changed: {paths}"
        ctx = await self.contexts(session_id)
        upper = sandbox_upper(ctx, aid)
        changes = Workspace(Path(ctx.session["workdir"]), upper=upper).sandbox_changes()
        text = (
            f"files changed (sandbox only): {', '.join(changes['changed']) or 'none'}"
        )
        if changes["deleted"]:
            text += f"; deleted: {', '.join(changes['deleted'])}"
        return text

    async def _task_text(self, wid: str, task_id: int) -> str:
        task = next(t for t in await self.store.list_tasks(wid) if t["id"] == task_id)
        text = f"#{task['id']} {task['title']}"
        return f"{text} - {task['description']}" if task["description"] else text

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
            """Get a task plan from the Task Analyzer, reviewed by the Task Assessor.

            Args:
                brief: What the plan must cover and anything to fix.
            """
            if not (brief or "").strip():
                return "error: brief is empty"
            return await self._checked(
                session_id,
                wid,
                _Pair(
                    "task_analyzer",
                    brief,
                    "task_assessor",
                    lambda draft: (
                        f"Review this task plan.\nRequest: {brief}\n\nPlan:\n{draft}"
                    ),
                    "REVISE",
                ),
            )

        @tool(name="execute_task")
        async def execute_task(task_id: int, instructions: str) -> str:
            """Do one task with the Task Executor; the Result Reviewer checks it.

            Args:
                task_id: Task number from the plan.
                instructions: How to do it, including fixes from earlier tries.
            """
            try:
                await self.store.update_task(wid, task_id, "in_progress")
            except ValueError as exc:
                return f"error: {exc}"
            task = await self._task_text(wid, task_id)
            return await self._checked(
                session_id,
                wid,
                _Pair(
                    "task_executor",
                    f"Task {task}\n{instructions}",
                    "result_reviewer",
                    lambda report: (
                        f"Review the work on task {task}.\n"
                        f"Instructions: {instructions}\n\n"
                        f"Task Executor's last message:\n{report}"
                    ),
                    "NEEDS_FIX",
                ),
            )

        return [find_facts, draft_tasks, execute_task]
