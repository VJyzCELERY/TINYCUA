"""Workers: a Digester loop plus the subagents it delegates to.

A worker is one ``digester`` agent row whose ``worker_id`` is its own id. The
Digester plans, delegates and judges through tools: ``find_facts`` (one
FactFinder per question), ``draft_tasks`` (Drafter then Assessor),
``execute_task`` (Executor then Reviewer) and ``finish``. Every subagent starts
with only the worker's goal and its brief. When the Digester's loop ends, the
recorded ``finish`` outcome (or its final message as ``done``) is stored on its
row and published as a ``worker.finished`` event.

Example:
    >>> workers = Workers(host, contexts, WorkStore(db))
    >>> wid = await workers.start_worker(session_id, "Add TOML support", main_id)
    >>> outcome = await workers.wait(wid)
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from tinycua_sdk import Tool, tool

from tinycua.roles import RoleContext, RoleError, build_spec
from tinycua.runtime.agents import AgentHost, AgentSpec
from tinycua.runtime.supervision import supervision_tools
from tinycua.runtime.work import (
    WorkStore,
    brief_with_goal,
    fact_tools,
    goal_tools,
    task_tools,
)

ContextFor = Callable[[str], Awaitable[RoleContext]]

FINISH_STATUSES = ("done", "needs_input", "failed")
_FACT_ROLES = ("fact_finder", "executor")
_STOP = "Finished ({status}). Stop now: reply with one short line, no tool calls."


def _user(text: str) -> dict[str, str]:
    return {"role": "user", "content": text}


class Workers:
    """Start Digester workers and build specs for every agent of a worker."""

    def __init__(self, host: AgentHost, contexts: ContextFor, store: WorkStore) -> None:
        """Bind the workers to their runtime pieces.

        Args:
            host: Agent host running every agent.
            contexts: Returns the ``RoleContext`` of a session id.
            store: Goal, fact and task store.
        """
        self.host, self.contexts, self.store = host, contexts, store
        self._outcomes: dict[str, dict[str, Any]] = {}
        self._watchers: dict[str, asyncio.Task[dict[str, Any] | None]] = {}

    async def start_worker(self, session_id: str, goal: str, parent_id: str) -> str:
        """Create a Digester, store goal v1 and start it with the goal.

        Args:
            session_id: Session the worker runs in.
            goal: The user's request as the initial goal.
            parent_id: Agent that started the worker (the main agent).

        Returns:
            The worker id (the Digester's agent run id).

        Raises:
            ValueError: If ``goal`` is blank.
            RoleError: If the Digester cannot be built (sandbox unavailable).
        """
        if not (goal or "").strip():
            msg = "goal is empty"
            raise ValueError(msg)
        title = goal.strip().splitlines()[0][:60]
        wid = await self.host.create(
            session_id, "digester", parent_id=parent_id, title=title, brief=goal
        )
        await self.host.db.execute(
            "UPDATE agent_runs SET worker_id = ? WHERE id = ?", (wid, wid)
        )
        await self.store.set_goal(wid, goal)
        try:
            await self.continue_worker(wid, goal)
        except RoleError as exc:
            await self.host.finish(wid, "failed", None, str(exc))
            raise
        return wid

    async def continue_worker(self, worker_id: str, message: str) -> None:
        """Run a stopped Digester again with a new user message (e.g. an answer).

        Raises:
            RuntimeError: If the Digester is still running.
        """
        spec = await self.spec_for(worker_id)
        await self.host.start(worker_id, spec, [_user(message)])
        self._outcomes.pop(worker_id, None)
        self._watchers[worker_id] = asyncio.create_task(self._watch(worker_id))

    async def wait(self, worker_id: str) -> dict[str, Any] | None:
        """Wait for the current Digester run and return its published outcome.

        Returns:
            ``{worker_id, status, summary, question}``, or ``None`` when the
            run was cancelled or no run was started in this process.
        """
        watcher = self._watchers.get(worker_id)
        return None if watcher is None else await watcher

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
        if role == "digester":
            extra = [
                *goal_tools(self.store, wid),
                *fact_tools(self.store, wid, agent_id),
                *task_tools(self.store, wid),
                *supervision_tools(
                    self.host, row["session_id"], scope=None, spec_for=self.spec_for
                ),
                *self._delegation_tools(row["session_id"], wid),
            ]
        elif role in _FACT_ROLES and wid:
            extra = fact_tools(self.store, wid, agent_id)
        return build_spec(ctx, role, agent_id, extra_tools=extra)

    async def _watch(self, wid: str) -> dict[str, Any] | None:
        """After the Digester's loop ends, store and publish the worker outcome."""
        await self.host.wait(wid)
        row = await self.host.get(wid)
        outcome = self._outcomes.pop(wid, None)
        if outcome is None:
            if row["status"] == "cancelled":
                return None
            done = row["status"] == "done"
            outcome = {
                "worker_id": wid,
                "status": "done" if done else "failed",
                "summary": row["result"] or row["error"] or "",
                "question": None,
            }
        else:
            failed = outcome["status"] == "failed"
            await self.host.finish(
                wid, "failed" if failed else "done", outcome["summary"], None
            )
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
        aid = await self.host.create(
            session_id, role, parent_id=wid, worker_id=wid, brief=brief
        )
        try:
            spec = await self.spec_for(aid)
        except RoleError as exc:
            await self.host.finish(aid, "failed", None, str(exc))
            return aid, f"error: {exc}"
        await self.host.start(aid, spec, [_user(brief_with_goal(goal, brief))])
        answer = await self.host.wait(aid)
        if answer:
            return aid, answer
        row = await self.host.get(aid)
        return aid, f"error: {role} {row['status']}: {row['error'] or 'no answer'}"

    async def _file_changes(self, session_id: str, aid: str) -> str:
        """Return the paths an agent changed in the real workdir, or ``none``."""
        rows = await self.host.db.fetch_all(
            "SELECT DISTINCT path FROM file_changes WHERE session_id = ?"
            " AND agent_run_id = ? ORDER BY path",
            (session_id, aid),
        )
        return ", ".join(r["path"] for r in rows) or "none"

    async def _task_text(self, wid: str, task_id: int) -> str:
        task = next(t for t in await self.store.list_tasks(wid) if t["id"] == task_id)
        text = f"#{task['id']} {task['title']}"
        return f"{text} - {task['description']}" if task["description"] else text

    def _delegation_tools(self, session_id: str, wid: str) -> list[Tool]:
        """Build the Digester's delegation and ``finish`` tools for one worker."""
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
            """Get a task plan from the Drafter, reviewed by the Assessor.

            Args:
                brief: What the plan must cover and anything to fix.
            """
            if not (brief or "").strip():
                return "error: brief is empty"
            drafter, draft = await run(session_id, wid, "drafter", brief)
            review = f"Review this task plan.\nRequest: {brief}\n\nPlan:\n{draft}"
            assessor, verdict = await run(session_id, wid, "assessor", review)
            return f"[{drafter}] draft:\n{draft}\n\n[{assessor}] review:\n{verdict}"

        @tool(name="execute_task")
        async def execute_task(task_id: int, instructions: str) -> str:
            """Do one task with the Executor, then have the Reviewer check it.

            Args:
                task_id: Task number from the plan.
                instructions: How to do it, including fixes from earlier tries.
            """
            try:
                await self.store.update_task(wid, task_id, "in_progress")
            except ValueError as exc:
                return f"error: {exc}"
            task = await self._task_text(wid, task_id)
            executor, report = await run(
                session_id, wid, "executor", f"Task {task}\n{instructions}"
            )
            files = await self._file_changes(session_id, executor)
            review = (
                f"Review the work on task {task}.\nInstructions: {instructions}\n\n"
                f"Executor report:\n{report}\n\nFiles changed: {files}"
            )
            reviewer, verdict = await run(session_id, wid, "reviewer", review)
            return (
                f"[{executor}] report:\n{report}\nfiles changed: {files}\n\n"
                f"[{reviewer}] review:\n{verdict}"
            )

        @tool(name="finish")
        async def finish(status: str, summary: str, question: str | None = None) -> str:
            """End the worker and report to the main agent.

            Args:
                status: done, needs_input or failed.
                summary: What was done, or why it failed.
                question: The one question for the user (needs_input only).
            """
            error = _finish_error(status, summary, question)
            if error:
                return error
            self._outcomes[wid] = {
                "worker_id": wid,
                "status": status,
                "summary": summary.strip(),
                "question": (question or "").strip() or None,
            }
            return _STOP.format(status=status)

        return [find_facts, draft_tasks, execute_task, finish]


def _finish_error(status: str, summary: str, question: str | None) -> str | None:
    """Return an ``error: ...`` text for invalid ``finish`` arguments."""
    if status not in FINISH_STATUSES:
        return f"error: invalid status {status!r}; use {'|'.join(FINISH_STATUSES)}"
    if not (summary or "").strip():
        return "error: summary is empty"
    if status == "needs_input" and not (question or "").strip():
        return "error: needs_input needs a question"
    return None
