"""Scripted LLM client for deterministic tests of agent runs.

Example:
    >>> agent = scripted_agent([{"content": "hi"}], name="a", instructions="x")
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from tinycua_sdk.agent.agent import Agent
from tinycua_sdk.agent.llm_client import LLMClient


class ScriptedLLMClient(LLMClient):
    """LLM client that replays scripted turns as canonical stream events.

    Each turn is a dict with optional keys ``content`` (str), ``reasoning``
    (str), ``tool_calls`` (list of ``{"name", "arguments"}``; arguments may be
    a dict or JSON string), ``chunk_delay`` (seconds between content chunks)
    and ``fail`` (error message emitted as ``response.failed``). When the
    script is exhausted the last turn repeats.

    Attributes:
        calls: The message list received by every call, in order.
    """

    def __init__(self, turns: list[dict[str, Any]]) -> None:
        self._turns = turns
        self.calls: list[list[dict[str, Any]]] = []
        self.tool_specs: list[list[dict[str, Any]] | None] = []

    def _next_turn(self, messages: list[Any], tools: list[Any] | None) -> dict:
        self.calls.append([dict(m) for m in messages])
        self.tool_specs.append(tools)
        index = min(len(self.calls) - 1, len(self._turns) - 1)
        return self._turns[index]

    async def _chat_impl(
        self,
        messages: list[Any],
        tools: list[Any] | None = None,
        stream: bool = False,
        raw_events: bool = False,  # noqa: ARG002
    ) -> Any:
        """Return the next scripted turn as a response or event stream."""
        turn = self._next_turn(messages, tools)
        if stream:
            return self._stream(turn)
        return {
            "content": turn.get("content"),
            "tool_calls": _tool_calls(turn) or None,
            "usage": None,
            "finish_reason": "stop",
            "model": "scripted",
        }

    async def _stream(self, turn: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "response.created"}
        if turn.get("fail"):
            yield {"type": "response.failed", "error": {"message": turn["fail"]}}
            return
        if turn.get("reasoning"):
            yield {"type": "response.reasoning.delta", "delta": turn["reasoning"]}
        for chunk in _chunks(turn.get("content") or ""):
            if turn.get("chunk_delay"):
                await asyncio.sleep(turn["chunk_delay"])
            yield {"type": "response.output_text.delta", "delta": chunk, "index": 0}
        for call in _tool_calls(turn):
            yield {"type": "tool_call.ready", **call}
        usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        yield {"type": "response.usage", "usage": usage}
        yield {"type": "response.completed", "finish_reason": "stop"}

    async def close(self) -> None:
        """Release nothing; present for interface compatibility."""


def _chunks(text: str) -> list[str]:
    words = text.split(" ")
    return [w if i == len(words) - 1 else w + " " for i, w in enumerate(words) if w]


def _tool_calls(turn: dict[str, Any]) -> list[dict[str, str]]:
    calls = []
    for i, call in enumerate(turn.get("tool_calls") or []):
        args = call.get("arguments", {})
        call_id = call.get("id", f"call_{i}")
        calls.append(
            {
                "id": call_id,
                "call_id": call_id,
                "name": call["name"],
                "arguments": args if isinstance(args, str) else json.dumps(args),
            }
        )
    return calls


def scripted_agent(turns: list[dict[str, Any]], **agent_kwargs: Any) -> Agent:
    """Build an Agent whose LLM client replays ``turns``.

    Args:
        turns: Scripted turns, see ``ScriptedLLMClient``.
        **agent_kwargs: Keyword arguments forwarded to ``Agent``.

    Returns:
        The agent; its client is available as ``agent._llm_client``.
    """
    agent_kwargs.setdefault("name", "scripted")
    agent = Agent(**agent_kwargs)
    agent._llm_client = ScriptedLLMClient(turns)
    return agent
