"""Host SDK ``AgentRun``s with persisted transcripts, status and events.

Every agent (main, information_digester, subagents) is one ``agent_runs`` row. Starting
an agent loads its stored history, appends new messages, and runs it with
hooks that persist each turn, publish events, and take an LLM gate slot.

Example:
    >>> aid = await host.create(session_id, "main")
    >>> await host.start(aid, AgentSpec("main", "You are...", tools), [user_msg])
    >>> answer = await host.wait(aid)
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any

from tinycua_sdk import Agent, AgentRun, LanguageModel, LoopHooks, RunContext, Tool

from tinycua.runtime.events import EventBus
from tinycua.runtime.gate import LLMGate
from tinycua.runtime.messages import dump_message, load_message, message_text
from tinycua.store.db import Database

ToolGuard = Callable[[RunContext, dict[str, Any]], Awaitable[Any | None]]
ViewBuilder = Callable[[str, list[dict[str, Any]]], Awaitable[list[dict[str, Any]]]]

log = logging.getLogger(__name__)
AgentFactory = Callable[["AgentSpec", LanguageModel], Agent]

TERMINAL = frozenset({"done", "failed", "cancelled"})
"""Agent statuses after which nothing runs the agent again on its own."""

_RESULT_PREVIEW = 4000
_SAFETY_STOPS = ("no_progress", "max_iterations")
DEFAULT_MAX_ITERATIONS = 0
"""Default LLM turn cap per agent start: ``0`` = no limit (``no_progress`` stays)."""
_TOOL_DELTA_INTERVAL = 0.1
_TOOL_DELTA_CHARS = 200
_TOOL_ARGS_END = (
    "response.function_call_arguments.done",
    "tool_call.ready",
    "response.completed",
)


def _turn_cap(spec_cap: int | None, host_cap: int) -> int:
    """Return the SDK turn cap: the spec's, else the host's; ``0`` = no limit.

    The SDK has no "unlimited" value, so no limit is ``sys.maxsize`` turns.
    """
    cap = host_cap if spec_cap is None else spec_cap
    return cap if cap > 0 else sys.maxsize


@dataclass
class AgentSpec:
    """What to run: role, system instructions, tools and policies.

    Attributes:
        role: Role name (``main``, ``information_digester``, ``task_executor``...).
        instructions: System prompt.
        tools: Tools available to the agent.
        priority: Use the LLM gate's priority lane (main agent).
        before_tool: Optional guard; a non-``None`` return replaces the call.
        max_iterations: LLM turn cap per start; ``None`` uses the host's
            ``max_iterations`` (the global setting); ``0`` means no limit.
        on_end: Awaited once when this start's run ends (done, failed or
            cancelled), e.g. to stop the agent's background processes.
        turn_budget: Soft LLM-turn budget per start: after ``turn_budget``
            and ``2 * turn_budget`` turns the run is steered with "You have
            used N turns. <budget_note>"; ``0`` = no nudges. Never stops it.
        budget_note: What the nudge asks the agent to do.
    """

    role: str
    instructions: str
    tools: list[Tool] = field(default_factory=list)
    priority: bool = False
    before_tool: ToolGuard | None = None
    max_iterations: int | None = None
    on_end: Callable[[], Awaitable[None]] | None = None
    turn_budget: int = 0
    budget_note: str = ""


def default_agent_factory(spec: AgentSpec, model: LanguageModel) -> Agent:
    """Build a real SDK agent for ``spec``."""
    return Agent(
        name=spec.role,
        instructions=spec.instructions,
        llm_model=model,
        tools=spec.tools,
    )


class _HostHooks(LoopHooks):
    def __init__(
        self, host: AgentHost, session_id: str, spec: AgentSpec, persisted: int
    ) -> None:
        self.host, self.session_id, self.spec = host, session_id, spec
        self.persisted = persisted
        self._tool_calls: list[tuple[str, dict[str, Any]]] = []
        self._pending: dict[str, Any] | None = None
        self._flushed_at = 0.0
        self._turns = 0

    def llm_slot(self, ctx: RunContext) -> AbstractAsyncContextManager[Any]:  # noqa: ARG002
        return self.host.gate.slot(priority=self.spec.priority)

    async def before_llm(self, ctx: RunContext, messages: list[dict]) -> list[dict]:
        if self.host.view_builder is None:
            return messages
        return await self.host.view_builder(ctx.agent_id, messages)

    async def before_tool(self, ctx: RunContext, call: dict[str, Any]) -> Any | None:
        return (
            None
            if self.spec.before_tool is None
            else await self.spec.before_tool(ctx, call)
        )

    async def on_turn_end(self, ctx: RunContext, messages: list[dict]) -> None:
        await self.persist(ctx.agent_id, messages)
        self._turns += 1
        budget = self.spec.turn_budget
        run = self.host.live(ctx.agent_id)
        if budget and self._turns in (budget, 2 * budget) and run is not None:
            run.steer(f"You have used {self._turns} turns. {self.spec.budget_note}")

    async def persist(self, agent_run_id: str, messages: list[dict]) -> None:
        for seq in range(self.persisted, len(messages)):
            await self.host.append_message(agent_run_id, seq, messages[seq])
        self.persisted = len(messages)

    async def on_event(self, ctx: RunContext, event: dict[str, Any]) -> None:
        kind = event["type"]
        aid = ctx.agent_id
        if kind in ("response.output_text.delta", "response.reasoning.delta"):
            delta = {
                "kind": "reasoning" if "reasoning" in kind else "content",
                "delta": event.get("delta", ""),
            }
            await self.host.bus.publish(
                self.session_id, "llm.delta", delta, agent_run_id=aid, ephemeral=True
            )
        elif kind == "response.usage":
            await self.host.bus.publish(
                self.session_id, "llm.usage", event["usage"], agent_run_id=aid
            )
        elif kind in ("tool.started", "tool.finished", "run.steered"):
            await self.host.bus.publish(
                self.session_id, kind, _event_body(event), agent_run_id=aid
            )
        await self._tool_stream_event(aid, kind, event)
        await self._status_event(ctx, kind, event)

    async def _tool_stream_event(self, aid: str, kind: str, event: dict) -> None:
        """Publish streaming tool-call arguments as coalesced ``llm.tool_delta``.

        A call's start is sent at once (empty ``delta``); argument chunks are
        buffered and sent at most every ``_TOOL_DELTA_INTERVAL`` seconds, once
        ``_TOOL_DELTA_CHARS`` are buffered, or when the arguments end.
        """
        if kind == "response.created":
            self._tool_calls = []
        elif kind == "response.output_item.added":
            await self._flush_tool_delta(aid)
            call = {
                "index": len(self._tool_calls),
                "id": event.get("call_id") or event.get("id") or None,
                "name": event.get("name", ""),
            }
            self._tool_calls.append((event.get("id", ""), call))
            await self._publish_tool_delta(aid, {**call, "delta": ""})
        elif kind == "response.function_call_arguments.delta":
            await self._buffer_tool_delta(aid, event)
        elif kind in _TOOL_ARGS_END:
            await self._flush_tool_delta(aid)

    async def _buffer_tool_delta(self, aid: str, event: dict) -> None:
        if not self._tool_calls:
            return
        item = event.get("id", "")
        call = next(
            (c for i, c in reversed(self._tool_calls) if item and i == item),
            self._tool_calls[-1][1],
        )
        if self._pending is not None and self._pending["index"] != call["index"]:
            await self._flush_tool_delta(aid)
        if self._pending is None:
            self._pending = {**call, "delta": ""}
        self._pending["delta"] += event.get("arguments", "")
        due = time.monotonic() - self._flushed_at >= _TOOL_DELTA_INTERVAL
        if due or len(self._pending["delta"]) >= _TOOL_DELTA_CHARS:
            await self._flush_tool_delta(aid)

    async def _flush_tool_delta(self, aid: str) -> None:
        pending, self._pending = self._pending, None
        if pending and pending["delta"]:
            self._flushed_at = time.monotonic()
            await self._publish_tool_delta(aid, pending)

    async def _publish_tool_delta(self, aid: str, payload: dict) -> None:
        await self.host.bus.publish(
            self.session_id, "llm.tool_delta", payload, agent_run_id=aid, ephemeral=True
        )

    async def _status_event(self, ctx: RunContext, kind: str, event: dict) -> None:
        status = {
            "run.started": "running",
            "run.paused": "paused",
            "run.resumed": "running",
        }.get(kind)
        if kind == "run.completed":
            run = self.host.live(ctx.agent_id)
            if run is not None:
                await self.persist(ctx.agent_id, run.messages)
            status, error = event["status"], event.get("error")
            if event.get("finish_reason") in _SAFETY_STOPS:
                status, error = "failed", event["finish_reason"]
            await self.host.finish(
                ctx.agent_id, status, run.result if run else None, error
            )
        elif status:
            await self.host.set_status(ctx.agent_id, status)


def _event_body(event: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in event.items() if k not in ("type", "run_id", "agent_id")}
    if "result" in body:
        text = (
            body["result"] if isinstance(body["result"], str) else repr(body["result"])
        )
        body["result"] = text[:_RESULT_PREVIEW]
    return body


def new_agent_id(role: str) -> str:
    """Return a fresh agent run id such as ``task_executor-1a2b3c4d``."""
    return f"{role}-{uuid.uuid4().hex[:8]}"


class AgentHost:
    """Create, start and control agents; keep their state in the store."""

    def __init__(
        self,
        db: Database,
        bus: EventBus,
        gate: LLMGate,
        resolve_model: Callable[[str], Awaitable[LanguageModel]],
        agent_factory: AgentFactory = default_agent_factory,
    ) -> None:
        self.db, self.bus, self.gate = db, bus, gate
        self._resolve_model = resolve_model
        self._factory = agent_factory
        self._runs: dict[str, AgentRun] = {}
        self._done: dict[str, asyncio.Event] = {}
        self._on_end: dict[str, Callable[[], Awaitable[None]]] = {}
        self.view_builder: ViewBuilder | None = None
        self.max_iterations = DEFAULT_MAX_ITERATIONS

    async def create(
        self,
        session_id: str,
        role: str,
        *,
        parent_id: str | None = None,
        worker_id: str | None = None,
        title: str = "",
        brief: str = "",
        sandbox_dir: str | None = None,
        agent_id: str | None = None,
        task_id: int | None = None,
    ) -> str:
        """Insert a pending agent row and announce it.

        Args:
            session_id: Owning session.
            role: Role name.
            parent_id: Agent that started this one.
            worker_id: Worker the agent belongs to.
            title: Display title (defaults to the role).
            brief: The agent's task brief.
            sandbox_dir: Where a sandboxed agent's writes go.
            agent_id: Id to use (see ``new_agent_id``); generated if omitted.
            task_id: Task whose ``execute_task`` chain the agent belongs to.

        Returns:
            The new agent run id.
        """
        aid = agent_id or new_agent_id(role)
        now = time.time()
        await self.db.execute(
            "INSERT INTO agent_runs(id, session_id, parent_id, worker_id, role, status,"
            " title, brief, sandbox_dir, task_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?)",
            (
                aid,
                session_id,
                parent_id,
                worker_id,
                role,
                title or role,
                brief,
                sandbox_dir,
                task_id,
                now,
                now,
            ),
        )
        await self.bus.publish(
            session_id, "agent.created", await self.get(aid), agent_run_id=aid
        )
        return aid

    async def get(self, agent_run_id: str) -> dict[str, Any]:
        """Return the agent row.

        Raises:
            KeyError: If the agent does not exist.
        """
        row = await self.db.fetch_one(
            "SELECT * FROM agent_runs WHERE id = ?", (agent_run_id,)
        )
        if row is None:
            raise KeyError(agent_run_id)
        return dict(row)

    async def list(self, session_id: str) -> list[dict[str, Any]]:
        """Return all agents of a session in creation order."""
        return await self.db.fetch_all(
            "SELECT * FROM agent_runs WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        )

    async def messages(self, agent_run_id: str) -> list[dict[str, Any]]:
        """Return the agent's full stored transcript."""
        rows = await self.db.fetch_all(
            "SELECT content_json FROM messages WHERE agent_run_id = ? ORDER BY seq",
            (agent_run_id,),
        )
        return [load_message(r["content_json"]) for r in rows]

    async def append_message(
        self, agent_run_id: str, seq: int, message: dict[str, Any]
    ) -> None:
        """Persist one transcript message (idempotent per ``seq``)."""
        await self.db.execute(
            "INSERT OR IGNORE INTO messages(agent_run_id, seq, role, content_json,"
            " text, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                agent_run_id,
                seq,
                message.get("role", ""),
                dump_message(message),
                message_text(message),
                time.time(),
            ),
        )

    async def start(
        self, agent_run_id: str, spec: AgentSpec, new_messages: list[dict[str, Any]]
    ) -> AgentRun:
        """Start (or continue) an agent with its stored history plus new messages.

        Raises:
            RuntimeError: If the agent is already running.
        """
        if agent_run_id in self._runs:
            raise RuntimeError(f"agent {agent_run_id} is already running")
        row = await self.get(agent_run_id)
        history = await self.messages(agent_run_id)
        hooks = _HostHooks(self, row["session_id"], spec, len(history))
        model = await self._resolve_model(row["session_id"])
        agent = self._factory(spec, model)
        run = AgentRun(
            agent,
            [*history, *new_messages],
            hooks=hooks,
            run_id=uuid.uuid4().hex,
            agent_id=agent_run_id,
            max_iterations=_turn_cap(spec.max_iterations, self.max_iterations),
        )
        await hooks.persist(agent_run_id, run.messages)
        await self.db.execute(
            "UPDATE agent_runs SET hold = 0, result = NULL, error = NULL,"
            " ended_at = NULL WHERE id = ?",
            (agent_run_id,),
        )
        # No await from registering to starting: a caller cancelled meanwhile
        # must never leave a registered run that never starts (wait would hang).
        self._runs[agent_run_id] = run
        self._done[agent_run_id] = asyncio.Event()
        if spec.on_end is not None:
            self._on_end[agent_run_id] = spec.on_end
        run.start()
        return run

    def live(self, agent_run_id: str) -> AgentRun | None:
        """Return the in-memory run if the agent is active in this process."""
        return self._runs.get(agent_run_id)

    async def wait(self, agent_run_id: str) -> str | None:
        """Wait for an active agent to finish and return its result."""
        run = self._runs.get(agent_run_id)
        if run is not None:
            await self._done[agent_run_id].wait()
        return (await self.get(agent_run_id))["result"]

    async def wait_status(self, agent_run_id: str, status: str) -> None:
        """Wait until the live run reports ``status``."""
        run = self._runs.get(agent_run_id)
        if run is not None:
            from tinycua_sdk import RunStatus

            await run.wait_status(RunStatus(status))

    async def pause(self, agent_run_id: str, *, hold: bool = False) -> bool:
        """Pause an active agent; ``hold`` keeps it paused across auto-resume.

        Returns:
            Whether a live run was paused.
        """
        if hold:
            await self.db.execute(
                "UPDATE agent_runs SET hold = 1 WHERE id = ?", (agent_run_id,)
            )
        run = self._runs.get(agent_run_id)
        if run is None:
            return False
        run.pause()
        return True

    async def resume(self, agent_run_id: str, message: str | None = None) -> bool:
        """Resume a paused live agent, optionally steering it first.

        Returns:
            Whether a live run was resumed.
        """
        await self.db.execute(
            "UPDATE agent_runs SET hold = 0 WHERE id = ?", (agent_run_id,)
        )
        run = self._runs.get(agent_run_id)
        if run is None:
            return False
        if message:
            run.steer(message)
        run.resume()
        return True

    async def steer(self, agent_run_id: str, message: str) -> bool:
        """Queue a message for a live agent's next LLM call."""
        run = self._runs.get(agent_run_id)
        if run is None:
            return False
        run.steer(message)
        return True

    async def cancel(self, agent_run_id: str) -> bool:
        """Cancel a live agent; a stored non-live agent is marked cancelled."""
        run = self._runs.get(agent_run_id)
        if run is not None:
            run.cancel()
            return True
        await self.finish(agent_run_id, "cancelled", None, None)
        return False

    async def set_status(self, agent_run_id: str, status: str) -> None:
        """Persist and announce a status change."""
        await self.db.execute(
            "UPDATE agent_runs SET status = ?, updated_at = ? WHERE id = ?",
            (status, time.time(), agent_run_id),
        )
        row = await self.get(agent_run_id)
        await self.bus.publish(
            row["session_id"],
            "agent.status",
            {"status": status, "hold": bool(row["hold"])},
            agent_run_id=agent_run_id,
        )

    async def finish(
        self, agent_run_id: str, status: str, result: str | None, error: str | None
    ) -> None:
        """Record a terminal status and release the live run."""
        now = time.time()
        await self.db.execute(
            "UPDATE agent_runs SET result = ?, error = ?, ended_at = ? WHERE id = ?",
            (result, error, now, agent_run_id),
        )
        await self.set_status(agent_run_id, status)
        run = self._runs.pop(agent_run_id, None)
        done = self._done.get(agent_run_id)
        if run is not None:
            await run.agent.close()
        await self._run_on_end(agent_run_id)
        if done is not None:
            done.set()

    async def end_all(self) -> None:
        """Run every pending ``on_end`` hook (server shutdown)."""
        for agent_run_id in list(self._on_end):
            await self._run_on_end(agent_run_id)

    async def _run_on_end(self, agent_run_id: str) -> None:
        """Await and drop ``agent_run_id``'s ``on_end`` hook, logging failures."""
        on_end = self._on_end.pop(agent_run_id, None)
        if on_end is None:
            return
        try:
            await on_end()
        except Exception:
            log.exception("agent on_end failed agent=%s", agent_run_id)

    async def recover(self) -> int:
        """Mark agents left active by a previous process as interrupted (held).

        Returns:
            Number of agents marked.
        """
        rows = await self.db.fetch_all(
            "SELECT id FROM agent_runs WHERE status IN ('pending', 'running', 'paused')"
        )
        for row in rows:
            await self.db.execute(
                "UPDATE agent_runs SET hold = 1 WHERE id = ?", (row["id"],)
            )
            await self.set_status(row["id"], "interrupted")
        return len(rows)
