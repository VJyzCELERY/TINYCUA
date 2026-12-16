"""Controllable agent runs: pause, resume, steer, cancel and hooks.

``AgentRun`` drives one agent conversation as a background task. Unlike
``BaseLoop`` it keeps its own state (status, history, cancellation), so one
``Agent`` may serve many concurrent runs, and a finished run's ``messages``
can seed a new run to continue the conversation exactly.

Example:
    >>> run = AgentRun(agent, [{"role": "user", "content": "hi"}])
    >>> answer = await run.start().wait()

A tool declared with ``can_end_run=True`` may return ``StopRun(reply)`` to end
the run right after it: no further LLM turn, ``reply`` is the run's result and
its last assistant message (unless ``append=False``), and later calls of the
same turn are not run.
"""

# ruff: noqa: ARG002 - LoopHooks defaults intentionally ignore their arguments.

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import uuid
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from tinycua_sdk.agent.executor import ToolExecutor
from tinycua_sdk.agent.loop import normalize_tool_result
from tinycua_sdk.providers.open_ai_chat_completions import _extract_inline_thinking

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from tinycua_sdk.agent.agent import Agent
    from tinycua_sdk.tools.decorators import Tool


class RunStatus(StrEnum):
    """Lifecycle states of an ``AgentRun``."""

    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class RunContext:
    """Identity of a run, passed to every hook."""

    run_id: str
    agent_id: str
    agent: Agent


class LoopHooks:
    """Extension points for ``AgentRun``; every method is a no-op by default."""

    async def before_llm(
        self, ctx: RunContext, messages: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Return the message list actually sent to the model.

        Args:
            ctx: Run identity.
            messages: System message plus full history.

        Returns:
            The (possibly compacted) list to send.
        """
        return messages

    def llm_slot(self, ctx: RunContext) -> AbstractAsyncContextManager[Any]:
        """Return a context manager held for the duration of one LLM call.

        Args:
            ctx: Run identity.

        Returns:
            An async context manager, e.g. a semaphore slot.
        """
        return contextlib.nullcontext()

    async def before_tool(self, ctx: RunContext, call: dict[str, Any]) -> Any | None:
        """Decide about a tool call before it runs.

        Args:
            ctx: Run identity.
            call: ``{"id", "name", "arguments"}`` with parsed arguments.

        Returns:
            ``None`` to run the tool, or a value used as its result instead.
        """
        return None

    async def after_tool(
        self, ctx: RunContext, call: dict[str, Any], result: Any
    ) -> Any:
        """Observe or replace a tool result.

        Args:
            ctx: Run identity.
            call: The executed call.
            result: The tool's return value.

        Returns:
            The result to give the model.
        """
        return result

    async def on_event(self, ctx: RunContext, event: dict[str, Any]) -> None:
        """Receive every stream and lifecycle event of the run.

        Args:
            ctx: Run identity.
            event: Event dict with a ``type`` key.
        """

    async def on_turn_end(
        self, ctx: RunContext, messages: list[dict[str, Any]]
    ) -> None:
        """Called after each completed turn with the full history.

        Args:
            ctx: Run identity.
            messages: History without the system message.
        """


@dataclass(frozen=True)
class StopRun:
    """Tool return value that ends the run right after the tool.

    Only honored for tools built with ``can_end_run=True``.

    Attributes:
        reply: The run's result, appended as its last assistant message.
        result: The tool result recorded in the history; ``None`` uses ``reply``.
        append: Whether ``reply`` is appended as the last assistant message;
            ``False`` ends the history with the tool result.
    """

    reply: str
    result: Any = None
    append: bool = True


NOT_RUN = {"error": "not run: an earlier tool call of this turn ended the run"}
"""Result of tool calls after a ``StopRun`` in the same turn."""


@dataclass
class _Turn:
    content: str = ""
    reasoning: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


class _Interrupted(Exception):
    """Raised internally when pause or cancel interrupts an await."""


class AgentRun:
    """One controllable conversation of an agent, executed as a task.

    Attributes:
        run_id: Unique run identifier.
        agent_id: Caller-assigned agent identity (defaults to the agent name).
        messages: History without the system message, updated every turn.
        status: Current ``RunStatus``.
        result: Final assistant text when done.
        finish_reason: ``stop``, ``no_progress`` or ``max_iterations`` when done.
        error: Failure message when failed.
    """

    def __init__(
        self,
        agent: Agent,
        messages: list[dict[str, Any]],
        *,
        tools: list[Tool] | None = None,
        instructions: str | None = None,
        hooks: LoopHooks | None = None,
        run_id: str | None = None,
        agent_id: str | None = None,
        max_iterations: int = 50,
    ) -> None:
        self.agent = agent
        self.messages = list(messages)
        self.tools = list(agent.tools if tools is None else tools)
        self.instructions = agent.instructions if instructions is None else instructions
        self.hooks = hooks or LoopHooks()
        self.run_id = run_id or uuid.uuid4().hex
        self.agent_id = agent_id or agent.name
        self.max_iterations = max_iterations
        self.status = RunStatus.PENDING
        self.result: str | None = None
        self.finish_reason: str | None = None
        self.error: str | None = None
        self._ctx = RunContext(self.run_id, self.agent_id, agent)
        self._steers: list[str] = []
        self._interrupt = asyncio.Event()
        self._resume = asyncio.Event()
        self._cancelled = False
        self._cancel_event = asyncio.Event()
        self._status_changed = asyncio.Condition()
        self._task: asyncio.Task[None] | None = None
        self._stop: StopRun | None = None

    # -- control ---------------------------------------------------------------

    def start(self) -> AgentRun:
        """Start the run in a background task.

        Returns:
            This run, for chaining (``await run.start().wait()``).
        """
        self._task = asyncio.get_running_loop().create_task(self._main())
        return self

    async def wait(self) -> str | None:
        """Wait for the run to finish.

        Returns:
            The final assistant text, or ``None`` when failed or cancelled.
        """
        if self._task is not None:
            await asyncio.shield(self._task)
        return self.result

    async def wait_status(self, status: RunStatus) -> None:
        """Wait until the run reaches ``status``.

        Args:
            status: The status to wait for.
        """
        async with self._status_changed:
            await self._status_changed.wait_for(lambda: self.status is status)

    def pause(self) -> None:
        """Pause at the next checkpoint, discarding an in-flight LLM turn."""
        if self.status in (RunStatus.PENDING, RunStatus.RUNNING):
            self._resume.clear()
            self._interrupt.set()

    def resume(self) -> None:
        """Continue a paused run."""
        self._interrupt.clear()
        self._resume.set()

    def steer(self, text: str) -> None:
        """Queue a user message delivered before the next LLM call.

        Args:
            text: Message content.
        """
        self._steers.append(text)

    def cancel(self) -> None:
        """Stop the run; a running tool batch is cancelled."""
        self._cancelled = True
        self._cancel_event.set()
        self._interrupt.set()
        self._resume.set()

    # -- main loop -------------------------------------------------------------

    async def _main(self) -> None:
        try:
            await self._set_status(RunStatus.RUNNING)
            await self._emit({"type": "run.started"})
            await self._loop()
        except _Interrupted:
            await self._set_status(RunStatus.CANCELLED)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
            await self._set_status(RunStatus.FAILED)
        await self._emit(
            {
                "type": "run.completed",
                "status": self.status.value,
                "finish_reason": self.finish_reason,
                "error": self.error,
            }
        )

    async def _loop(self) -> None:
        previous: tuple[tuple[str, str], ...] = ()
        iterations = 0
        while iterations < self.max_iterations:
            await self._checkpoint()
            turn = await self._llm_turn()
            if turn is None:
                continue
            iterations += 1
            if turn.error:
                raise RuntimeError(turn.error)
            signature = tuple((c["name"], c["arguments"]) for c in turn.tool_calls)
            final = self._final(turn, signature, previous)
            if final is not None:
                await self._finish(*final)
                return
            previous = signature
            if turn.tool_calls:
                await self._run_tools(turn)
            if self._stop is not None and self._stop.append:
                self.messages.append({"role": "assistant", "content": self._stop.reply})
            await self.hooks.on_turn_end(self._ctx, self.messages)
            if self._stop is not None:
                await self._finish(self._stop.reply, "stop")
                return
        await self._finish(self._last_text(), "max_iterations")

    def _final(
        self, turn: _Turn, signature: tuple, previous: tuple
    ) -> tuple[str, str] | None:
        """Return ``(text, reason)`` when this turn ends the run."""
        if not turn.tool_calls:
            self.messages.append(_assistant(turn))
            return None if self._steers else (turn.content, "stop")
        if signature == previous:
            return turn.content or self._last_text(), "no_progress"
        return None

    async def _checkpoint(self) -> None:
        if self._cancelled:
            raise _Interrupted
        if self._interrupt.is_set():
            await self._set_status(RunStatus.PAUSED)
            await self._emit({"type": "run.paused"})
            await self._resume.wait()
            if self._cancelled:
                raise _Interrupted
            await self._set_status(RunStatus.RUNNING)
            await self._emit({"type": "run.resumed"})
        while self._steers:
            text = self._steers.pop(0)
            self.messages.append({"role": "user", "content": text})
            await self._emit({"type": "run.steered", "content": text})

    async def _set_status(self, status: RunStatus) -> None:
        async with self._status_changed:
            self.status = status
            self._status_changed.notify_all()

    async def _finish(self, text: str | None, reason: str) -> None:
        self.result = text or ""
        self.finish_reason = reason
        await self._set_status(RunStatus.DONE)

    async def _emit(self, event: dict[str, Any]) -> None:
        await self.hooks.on_event(
            self._ctx, {**event, "run_id": self.run_id, "agent_id": self.agent_id}
        )

    def _last_text(self) -> str:
        for message in reversed(self.messages):
            if message.get("role") == "assistant" and message.get("content"):
                return str(message["content"])
        return ""

    # -- LLM turn --------------------------------------------------------------

    async def _llm_turn(self) -> _Turn | None:
        """Run one streamed LLM call; ``None`` when interrupted by pause."""
        system = {"role": "system", "content": self.instructions or ""}
        view = await self.hooks.before_llm(self._ctx, [system, *self.messages])
        try:
            async with self.hooks.llm_slot(self._ctx):
                stream = await self._race(
                    self.agent._call_llm(view, self.tools or None, stream=True)
                )
                return await self._consume(stream)
        except _Interrupted:
            if self._cancelled:
                raise
            return None

    async def _race(self, awaitable: Any, signal: asyncio.Event | None = None) -> Any:
        """Await ``awaitable`` unless ``signal`` (default: pause/cancel) fires first."""
        task = asyncio.ensure_future(awaitable)
        interrupt = asyncio.ensure_future((signal or self._interrupt).wait())
        done, _ = await asyncio.wait(
            {task, interrupt}, return_when=asyncio.FIRST_COMPLETED
        )
        if task in done:
            interrupt.cancel()
            return task.result()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task
        raise _Interrupted

    async def _consume(self, stream: AsyncIterator[dict[str, Any]]) -> _Turn:
        turn = _Turn()
        iterator = stream.__aiter__()
        try:
            while True:
                try:
                    event = await self._race(iterator.__anext__())
                except StopAsyncIteration:
                    break
                await self._absorb(turn, event)
        finally:
            with contextlib.suppress(Exception):
                await stream.aclose()  # type: ignore[attr-defined]
        if not turn.reasoning and turn.content:
            extracted, stripped = _extract_inline_thinking(turn.content)
            if extracted:
                turn.reasoning, turn.content = extracted, stripped
        return turn

    async def _absorb(self, turn: _Turn, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "response.output_text.delta":
            turn.content += event.get("delta", "")
        elif kind == "response.reasoning.delta":
            turn.reasoning += event.get("delta", "")
        elif kind == "tool_call.ready":
            turn.tool_calls.append(event)
        elif kind in ("response.failed", "error"):
            turn.error = str(
                event.get("error", {}).get("message") or event.get("error")
            )
        await self._emit(dict(event))

    # -- tools -----------------------------------------------------------------

    async def _run_tools(self, turn: _Turn) -> None:
        calls = [_call_record(call) for call in turn.tool_calls]
        results = await self._race(self._tool_batch(calls), self._cancel_event)
        self.messages.append(_assistant(turn, calls))
        for call, result in zip(calls, results, strict=True):
            self.messages.append(normalize_tool_result(call["id"], result))

    async def _tool_batch(self, calls: list[dict[str, Any]]) -> list[Any]:
        ending = {t.name for t in self.tools if getattr(t, "can_end_run", False)}
        in_order = any(c["name"] in ending for c in calls)
        if self.agent.policy.parallel_tool_calls and not in_order:
            return list(await asyncio.gather(*(self._one_tool(c) for c in calls)))
        return [await self._one_tool(c) for c in calls]

    async def _one_tool(self, call: dict[str, Any]) -> Any:
        await self._emit({"type": "tool.started", "call": _public(call)})
        if self._stop is not None:
            result = NOT_RUN
        else:
            result = self._stopping(call, await self._tool_result(call))
        result = await self.hooks.after_tool(self._ctx, call, result)
        await self._emit(
            {"type": "tool.finished", "call": _public(call), "result": result}
        )
        return result

    def _stopping(self, call: dict[str, Any], result: Any) -> Any:
        """Record a ``StopRun`` of a ``can_end_run`` tool; return the tool result."""
        if not isinstance(result, StopRun):
            return result
        tool = next((t for t in self.tools if t.name == call["name"]), None)
        if tool is not None and getattr(tool, "can_end_run", False):
            self._stop = result
        return result.reply if result.result is None else result.result

    async def _tool_result(self, call: dict[str, Any]) -> Any:
        if call["parse_error"]:
            return {"error": call["parse_error"]}
        decision = await self.hooks.before_tool(self._ctx, call)
        if decision is not None:
            return decision
        tool = next((t for t in self.tools if t.name == call["name"]), None)
        if tool is None:
            return {"error": f"Unknown tool: {call['name']}"}
        try:
            return await invoke_tool(tool, call["arguments"], self.agent)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return {"error": f"Tool execution failed: {exc}"}


async def invoke_tool(tool: Tool, arguments: dict[str, Any], agent: Agent) -> Any:
    """Run a tool with permission checks, off the event loop when sync.

    Args:
        tool: Tool to run.
        arguments: Parsed arguments.
        agent: Agent whose permission map applies.

    Returns:
        The tool's return value or a permission error dict.
    """
    denied = await ToolExecutor.check_permission(tool, arguments, agent)
    if denied is not None:
        return denied
    if inspect.iscoroutinefunction(tool._callable):
        return await tool.invoke(**arguments)
    result = await asyncio.to_thread(tool.invoke, **arguments)
    return await result if inspect.isawaitable(result) else result


def _call_record(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("arguments") or "{}"
    try:
        arguments, error = json.loads(raw), None
    except json.JSONDecodeError as exc:
        arguments, error = (
            {},
            f"Failed to parse arguments for tool '{event['name']}': {exc}",
        )
    return {
        "id": event.get("call_id") or event.get("id") or uuid.uuid4().hex,
        "name": event["name"],
        "arguments": arguments,
        "raw_arguments": raw,
        "parse_error": error,
    }


def _public(call: dict[str, Any]) -> dict[str, Any]:
    return {"id": call["id"], "name": call["name"], "arguments": call["arguments"]}


def _assistant(
    turn: _Turn, calls: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": turn.content}
    if calls:
        message["tool_calls"] = [
            {
                "id": c["id"],
                "type": "function",
                "function": {"name": c["name"], "arguments": c["raw_arguments"]},
            }
            for c in calls
        ]
    if turn.reasoning:
        message["reasoning_content"] = turn.reasoning
    return message


__all__ = [
    "NOT_RUN",
    "AgentRun",
    "LoopHooks",
    "RunContext",
    "RunStatus",
    "StopRun",
    "invoke_tool",
]
