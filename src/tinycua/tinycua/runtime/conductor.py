"""Session conductor: main-agent turns, worker control and worker reports.

A user message interrupt-pauses the session's workers, runs one main-agent
turn, then auto-resumes them. The main agent controls the workers it started
through tools. When a worker finishes, a follow-up main turn receives its
report (its Information Digester's last message) so the main agent can answer the user,
or ask the user a question the worker ended with. A successful
``start_worker`` ends main's turn at once (the SDK's ``StopRun``); its reply
is generated, so main starts workers at most once per turn.

Example:
    >>> conductor = Conductor(host, workers, SessionControl(host))
    >>> reply = await conductor.send(session_id, "Create hello.txt")
    >>> await conductor.drain()  # wait for workers and their report turns
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from tinycua_sdk import StopRun, Tool, tool

from tinycua.roles import build_spec
from tinycua.runtime.agents import TERMINAL, AgentHost, AgentSpec
from tinycua.runtime.control import SessionControl
from tinycua.runtime.supervision import supervision_tools
from tinycua.runtime.worker import Workers

logger = logging.getLogger(__name__)

_WORKER = "information_digester"
_NOT_YOURS = "error: no worker {} of yours; use list_workers"
CONTINUE_MESSAGE = "Continue where you left off."
_STALE_HINT = (
    "Stale workers above: ask the user, then resume_worker(worker_id, message)"
    " or cancel_worker(worker_id) to clean up."
)


_GOAL_TITLE = 80
"""Characters of a goal's first line shown in the start reply."""


def _user(text: str) -> dict[str, str]:
    return {"role": "user", "content": text}


def _norm(text: str | None) -> str:
    """Return ``text`` with whitespace collapsed and case folded."""
    return " ".join((text or "").split()).casefold()


def _title(goal: str) -> str:
    """Return the goal's first line, cut to ``_GOAL_TITLE`` characters."""
    line = goal.strip().splitlines()[0]
    return line if len(line) <= _GOAL_TITLE else line[: _GOAL_TITLE - 1] + "…"


def _goal_list(goals: Any) -> list[str] | str:
    """Validate ``start_worker`` goals; a plain string is one goal.

    Returns:
        The goals, or an ``error: ...`` text.
    """
    if isinstance(goals, str):
        goals = [goals]
    if not isinstance(goals, list) or not goals:
        return "error: give at least one goal; nothing started"
    texts = [str(g) if isinstance(g, str) else "" for g in goals]
    for n, goal in enumerate(texts, 1):
        if not goal.strip():
            return f"error: goal {n} is empty; nothing started"
    if len({_norm(g) for g in texts}) < len(texts):
        return "error: two goals are the same; nothing started"
    return texts


def _report_text(outcome: dict[str, Any]) -> str:
    """Render a worker outcome as the main agent's follow-up message."""
    return (
        f"[worker {outcome['worker_id']} finished: {outcome['status']}]\n"
        f"{outcome['summary']}"
    )


class Conductor:
    """Run main-agent turns for sessions and give the main agent worker tools."""

    def __init__(
        self, host: AgentHost, workers: Workers, control: SessionControl
    ) -> None:
        """Bind the conductor to its runtime pieces.

        Args:
            host: Agent host running every agent.
            workers: Starts workers and rebuilds agent specs.
            control: Interrupt/auto-resume and hold/release protocol.
        """
        self.host, self.workers, self.control = host, workers, control
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._report_cancel: set[str] = set()

    async def main_id(self, session_id: str) -> str:
        """Return the session's main agent id, creating the agent if needed."""
        for row in await self.host.list(session_id):
            if row["role"] == "main":
                return row["id"]
        return await self.host.create(session_id, "main", title="main")

    async def send(self, session_id: str, text: str) -> str | None:
        """Handle a user message: interrupt workers, run main, auto-resume.

        Args:
            session_id: Session the message belongs to.
            text: The user's message.

        Returns:
            The main agent's reply for this turn.
        """
        async with self._lock(session_id):
            await self.control.interrupt_session(session_id)
            try:
                return await self._turn(session_id, text)
            finally:
                await self.control.auto_resume(session_id)

    async def drain(self) -> None:
        """Wait until every watched worker and its report turn has finished."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def continue_worker(
        self, session_id: str, worker_id: str, message: str | None = None
    ) -> None:
        """Run a stopped worker's Information Digester again and report when it ends.

        Args:
            session_id: Session of the worker.
            worker_id: Worker (Information Digester) that is not running.
            message: New user message; defaults to ``CONTINUE_MESSAGE``.

        Raises:
            RuntimeError: If the Information Digester is still running.
            RoleError: If the Information Digester cannot be built (no sandbox).
        """
        await self.workers.continue_worker(worker_id, message or CONTINUE_MESSAGE)
        self._watch(session_id, worker_id)

    async def cancel_worker(self, worker_id: str, *, report: bool = False) -> bool:
        """Cancel a worker's whole tree (see ``Workers.cancel_worker``).

        Args:
            worker_id: Worker to cancel.
            report: Run a report turn when a running worker ends cancelled
                (a user/UI cancel); main's own ``cancel_worker`` passes False.

        Returns:
            Whether anything was cancelled.
        """
        if report and self.host.live(worker_id) is not None:
            self._report_cancel.add(worker_id)
        return await self.workers.cancel_worker(worker_id)

    def _lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    async def _turn(self, session_id: str, text: str) -> str | None:
        """Run one main-agent turn with ``text`` and return its reply."""
        mid = await self.main_id(session_id)
        if self.host.live(mid) is not None:
            await self.host.wait(mid)
        spec = await self._main_spec(session_id, mid)
        await self.host.start(mid, spec, [_user(text)])
        return await self.host.wait(mid)

    async def _main_spec(self, session_id: str, mid: str) -> AgentSpec:
        """Build the main agent's spec with worker tools and a status summary.

        The status block starts with the session's real working folder, so
        main gives workers paths in it instead of inventing ones.
        """
        ctx = await self.workers.contexts(session_id)
        tools = [
            *self._worker_tools(session_id, mid),
            *supervision_tools(
                self.host, session_id, scope=mid, spec_for=self.workers.spec_for
            ),
        ]
        spec = build_spec(ctx, "main", mid, extra_tools=tools)
        status = await self._status(session_id, mid)
        workdir = ctx.session["workdir"]
        spec.instructions += f"\n\nWorking folder: {workdir}\n{status}"
        return spec

    async def _workers_of(self, session_id: str, mid: str) -> list[dict[str, Any]]:
        rows = await self.host.list(session_id)
        return [r for r in rows if r["role"] == _WORKER and r["parent_id"] == mid]

    def _stale_mark(self, worker: dict[str, Any], rows: list[dict[str, Any]]) -> str:
        """Mark a worker nothing will finish, or an ended one with open subagents."""
        if worker["status"] not in TERMINAL:
            return "" if self.host.live(worker["id"]) else ", stale"
        open_subagents = any(
            r["worker_id"] == worker["id"]
            and r["id"] != worker["id"]
            and r["status"] not in TERMINAL
            for r in rows
        )
        return ", dangling subagents" if open_subagents else ""

    async def _status(self, session_id: str, mid: str) -> str:
        """Summarize main's workers (id, status, hold, stale mark, title).

        A final hint line tells main how to clean up stale workers.
        """
        rows = await self.host.list(session_id)
        lines, stale = [], False
        for r in rows:
            if r["role"] != _WORKER or r["parent_id"] != mid:
                continue
            held = ", held" if r["hold"] and r["status"] not in TERMINAL else ""
            mark = self._stale_mark(r, rows)
            stale = stale or bool(mark)
            lines.append(f"- {r['id']} [{r['status']}{held}{mark}] {r['title']}")
        if not lines:
            return "Workers: none"
        return "Workers:\n" + "\n".join([*lines, *([_STALE_HINT] if stale else [])])

    def _watch(self, session_id: str, wid: str) -> None:
        """Run a report turn for the main agent when the worker finishes."""
        task = asyncio.create_task(self._report(session_id, wid))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _report(self, session_id: str, wid: str) -> None:
        try:
            outcome = await self.workers.wait(wid)
            reported = wid in self._report_cancel
            self._report_cancel.discard(wid)
            if outcome is None or (outcome["status"] == "cancelled" and not reported):
                return
            async with self._lock(session_id):
                await self._turn(session_id, _report_text(outcome))
        except Exception:
            logger.exception("worker report turn failed worker_id=%s", wid)

    async def _live_tree(self, session_id: str, wid: str) -> list[str]:
        """Live agents of a worker, subagents first, the Information Digester last."""
        rows = await self.host.list(session_id)
        ids = [
            r["id"]
            for r in rows
            if r["worker_id"] == wid and r["id"] != wid and self.host.live(r["id"])
        ]
        return [*ids, wid] if self.host.live(wid) else ids

    async def _for_tree(
        self, session_id: str, wid: str, action: Callable[[str], Awaitable[Any]]
    ) -> bool:
        """Apply ``action`` to every live agent of a worker.

        Returns:
            Whether any agent was live.
        """
        ids = await self._live_tree(session_id, wid)
        for aid in ids:
            await action(aid)
        return bool(ids)

    async def _not_yours(self, session_id: str, mid: str, wid: str) -> str | None:
        """Return an error text unless ``wid`` is one of main's workers."""
        rows = await self._workers_of(session_id, mid)
        return None if any(r["id"] == wid for r in rows) else _NOT_YOURS.format(wid)

    async def _start(self, session_id: str, mid: str, goals: Any) -> str | StopRun:
        """Start one worker per goal and end main's turn.

        Every goal is checked before any starts: blank, repeated, already an
        active worker's goal, or over the ``max_parallel_llm`` cap (counting
        main's active workers) is an ``error: ...`` and nothing starts.

        Returns:
            ``StopRun`` with the generated reply (tool result: the worker ids),
            or an error text (main's turn goes on).
        """
        texts = _goal_list(goals)
        if isinstance(texts, str):
            return texts
        for goal in texts:
            if dup := await self._same_goal(session_id, mid, goal):
                return (
                    f"error: worker {dup} already works on {_title(goal)!r}; nothing"
                    " started. Wait for its report (steer_worker adds instructions)."
                )
        cap = self.host.gate.limit
        active = [
            r
            for r in await self._workers_of(session_id, mid)
            if r["status"] not in TERMINAL
        ]
        if len(active) + len(texts) > cap:
            return (
                f"error: at most {cap} worker(s) may run at once (max_parallel_llm);"
                f" {len(active)} active, {len(texts)} asked; nothing started."
                " Wait for a report, or cancel_worker one."
            )
        started = []
        for goal in texts:
            try:
                wid = await self.workers.start_worker(session_id, goal, mid)
            except ValueError as exc:
                return f"error: {exc}"
            self._watch(session_id, wid)
            started.append(wid)
        lines = "".join(f"{n}. {_title(g)}\n" for n, g in enumerate(texts, 1))
        reply = (
            f"Started {len(texts)} worker(s):\n{lines}"
            "I'll report back when they finish."
        )
        result = "; ".join(
            f"started worker {wid}: {_title(g)}"
            for wid, g in zip(started, texts, strict=True)
        )
        return StopRun(reply, result=f"{result}. Reports arrive when they end.")

    async def _same_goal(self, session_id: str, mid: str, goal: str) -> str | None:
        """Return the id of main's active worker with the same goal, if any."""
        for r in await self._workers_of(session_id, mid):
            if r["status"] in TERMINAL:
                continue
            if _norm(await self.workers.store.current_goal(r["id"])) == _norm(goal):
                return r["id"]
        return None

    async def _pause(self, session_id: str, mid: str, wid: str) -> str:
        if error := await self._not_yours(session_id, mid, wid):
            return error
        if not await self._for_tree(session_id, wid, self.control.hold):
            return f"error: worker {wid} is not running"
        return f"worker {wid} held"

    async def _resume(
        self, session_id: str, mid: str, wid: str, message: str | None
    ) -> str:
        if error := await self._not_yours(session_id, mid, wid):
            return error
        row = await self.host.get(wid)
        if row["status"] == "running" and not row["hold"]:
            return (
                f"error: worker {wid} is already running; wait for its report "
                "or use steer_worker to add instructions"
            )

        async def release(aid: str) -> bool:
            return await self.control.release(aid, message if aid == wid else None)

        if await self._for_tree(session_id, wid, release):
            return f"worker {wid} resumed"
        if not message and (await self.host.get(wid))["status"] in TERMINAL:
            return f"error: worker {wid} has ended; give a message"
        await self.continue_worker(session_id, wid, message)
        return f"worker {wid} continued"

    async def _steer(self, session_id: str, mid: str, wid: str, message: str) -> str:
        if error := await self._not_yours(session_id, mid, wid):
            return error
        if not await self.host.steer(wid, message):
            return f"error: worker {wid} is not running; use resume_worker"
        return f"message queued for worker {wid}"

    async def _cancel(self, session_id: str, mid: str, wid: str) -> str:
        if error := await self._not_yours(session_id, mid, wid):
            return error
        if not await self.cancel_worker(wid):
            return f"error: worker {wid} has already ended"
        return f"worker {wid} cancelled"

    def _worker_tools(self, session_id: str, mid: str) -> list[Tool]:
        """Tools the main agent uses to start and control its workers.

        ``start_worker``'s description states the current worker cap (the
        LLM gate's ``max_parallel_llm`` limit).
        """

        @tool(name="start_worker", can_end_run=True)
        async def start_worker(goals: list[str]) -> str | StopRun:
            """Start workers for tasks that write files or run commands.

            Args:
                goals: One clear objective per independent worker, with the
                    user's constraints.
            """
            return await self._start(session_id, mid, goals)

        start_worker.description = (
            f"Start up to {self.host.gate.limit} worker(s) at once, one per"
            " independent goal, for tasks that write files or run commands."
            " Ends your turn; each worker's report arrives later."
        )

        @tool(name="list_workers")
        async def list_workers() -> str:
            """List your workers with their status and goal title."""
            return await self._status(session_id, mid)

        @tool(name="pause_worker")
        async def pause_worker(worker_id: str) -> str:
            """Hold a running worker until you resume it.

            Args:
                worker_id: Worker to hold.
            """
            return await self._pause(session_id, mid, worker_id)

        @tool(name="resume_worker")
        async def resume_worker(worker_id: str, message: str | None = None) -> str:
            """Resume a held or interrupted worker, or continue an ended one.

            Args:
                worker_id: Worker to resume.
                message: New instructions or the user's answer to its question.
            """
            return await self._resume(session_id, mid, worker_id, message)

        @tool(name="steer_worker")
        async def steer_worker(worker_id: str, message: str) -> str:
            """Add instructions to a running worker.

            Args:
                worker_id: Worker to steer.
                message: The new instructions.
            """
            return await self._steer(session_id, mid, worker_id, message)

        @tool(name="cancel_worker")
        async def cancel_worker(worker_id: str) -> str:
            """Stop a worker and all its subagents, also after a restart.

            Args:
                worker_id: Worker to cancel.
            """
            return await self._cancel(session_id, mid, worker_id)

        return [
            start_worker,
            list_workers,
            pause_worker,
            resume_worker,
            steer_worker,
            cancel_worker,
        ]
