"""Supervision tools: inspect and question the agents a supervisor oversees.

A subagent simply ends; its final assistant message is its result. When a
supervisor needs more than that result it lists agents, reads or searches
their stored transcripts, or asks a finished agent a follow-up question in
that agent's own session. Every tool only sees agents inside its scope:
the Information Digester sees the whole session (main agent included), the main agent
sees only the workers it started and their subagents.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from tinycua_sdk import Tool, tool

from tinycua.runtime.agents import AgentHost, AgentSpec
from tinycua.runtime.memory import (
    MAX_RANGE,
    read_range,
    search_messages,
    transcript_line,
)

SpecFor = Callable[[str], AgentSpec | Awaitable[AgentSpec]]

_RESULT_WIDTH = 120
_MAX_HITS = 30
_FINISHED = ("done", "failed", "cancelled")


def _descendants(agents: list[dict[str, Any]], root: str) -> list[dict[str, Any]]:
    """Return agents reachable from ``root`` via ``parent_id`` or ``worker_id``."""
    seen = {root}
    grew = True
    while grew:
        grew = False
        for agent in agents:
            linked = agent["parent_id"] in seen or agent["worker_id"] in seen
            if linked and agent["id"] not in seen:
                seen.add(agent["id"])
                grew = True
    return [a for a in agents if a["id"] in seen and a["id"] != root]


def _agent_line(agent: dict[str, Any]) -> str:
    """Format one agent as a single summary line."""
    result = " ".join(str(agent["result"] or "").split())
    if len(result) > _RESULT_WIDTH:
        result = result[: _RESULT_WIDTH - 1] + "…"
    return (
        f"{agent['id']} role={agent['role']} status={agent['status']}"
        f" title={agent['title']!r} parent={agent['parent_id'] or '-'}"
        f" result: {result or '-'}"
    )


class _Supervisor:
    """Scope checks and queries behind the supervision tools."""

    def __init__(
        self, host: AgentHost, session_id: str, scope: str | None, spec_for: SpecFor
    ) -> None:
        self.host, self.session_id = host, session_id
        self.scope, self.spec_for = scope, spec_for

    async def visible(self) -> list[dict[str, Any]]:
        """Return the agents in scope, in creation order."""
        agents = await self.host.list(self.session_id)
        return agents if self.scope is None else _descendants(agents, self.scope)

    async def find(self, agent_id: str) -> dict[str, Any] | None:
        """Return the agent row if it is in scope."""
        return next((a for a in await self.visible() if a["id"] == agent_id), None)

    async def list_agents(self) -> str:
        """List agents in scope, one per line."""
        return "\n".join(map(_agent_line, await self.visible())) or "no agents"

    async def read(self, agent_id: str, first: int, last: int | None) -> str:
        """Return a numbered transcript range of an in-scope agent."""
        if await self.find(agent_id) is None:
            return _out_of_scope(agent_id)
        first = max(0, int(first))
        last = first + MAX_RANGE - 1 if last is None else int(last)
        return await read_range(self.host.db, agent_id, first, last)

    async def search(self, query: str, agent_ids: list[str] | None) -> str:
        """Search in-scope transcripts by keywords, best match first."""
        visible = [a["id"] for a in await self.visible()]
        outside = [a for a in agent_ids or [] if a not in visible]
        if outside:
            return _out_of_scope(", ".join(outside))
        rows = await search_messages(
            self.host.db, query, agent_ids or visible, _MAX_HITS
        )
        lines = [f"{r['agent_run_id']} {transcript_line(r)}" for r in rows]
        return "\n".join(lines) or "no matches"

    async def ask(self, agent_id: str, question: str) -> str:
        """Resume a finished in-scope agent with a question; return its answer.

        The main agent is refused: resuming it would rebuild it without its
        worker tools and write the question into the user's chat.
        """
        agent = await self.find(agent_id)
        if agent is None:
            return _out_of_scope(agent_id)
        if agent["role"] == "main":
            return (
                f"error: {agent_id} is the main agent and cannot be asked; read its"
                " conversation with read_transcript or search_transcripts"
            )
        if self.host.live(agent_id) is not None or agent["status"] not in _FINISHED:
            return (
                f"error: {agent_id} is {agent['status']}; read its transcript with"
                " read_transcript or wait for it to finish"
            )
        spec = self.spec_for(agent_id)
        if inspect.isawaitable(spec):
            spec = await spec
        try:
            await self.host.start(
                agent_id, spec, [{"role": "user", "content": question}]
            )
        except RuntimeError:
            return f"error: {agent_id} started running; try again later"
        return await self.host.wait(agent_id) or f"error: {agent_id} gave no answer"


def _out_of_scope(agent_id: str) -> str:
    return f"error: no agent {agent_id} in your scope"


def supervision_tools(
    host: AgentHost, session_id: str, *, scope: str | None, spec_for: SpecFor
) -> list[Tool]:
    """Build the supervision tools scoped to a set of agents.

    Args:
        host: Agent host holding the session's agents and transcripts.
        session_id: Session whose agents may be visible.
        scope: ``None`` for every agent in the session (Information Digester);
            an agent id for the agents descending from it via ``parent_id`` or
            ``worker_id``, excluding itself (main agent over its workers).
        spec_for: Returns (or resolves to) the ``AgentSpec`` used to resume an
            agent for ``ask_agent``.

    Returns:
        The four tools.
    """
    sup = _Supervisor(host, session_id, scope, spec_for)

    @tool(name="list_agents")
    async def list_agents() -> str:
        """List the agents you supervise: id, role, status, title, parent, result."""
        return await sup.list_agents()

    @tool(name="read_transcript")
    async def read_transcript(
        agent_id: str, from_seq: int = 0, to_seq: int | None = None
    ) -> str:
        """Read an agent's transcript as numbered ``#N role: text`` lines.

        Args:
            agent_id: Agent to read.
            from_seq: First message number.
            to_seq: Last message number (at most 200 lines are returned).
        """
        return await sup.read(agent_id, from_seq, to_seq)

    @tool(name="search_transcripts")
    async def search_transcripts(query: str, agent_ids: list[str] | None = None) -> str:
        """Search agent transcripts by keywords, best match first.

        Args:
            query: Keywords to look for.
            agent_ids: Agents to search; all agents you supervise when omitted.
        """
        return await sup.search(query, agent_ids)

    @tool(name="ask_agent")
    async def ask_agent(agent_id: str, question: str) -> str:
        """Ask a finished agent (not the main agent) a follow-up question.

        Args:
            agent_id: Finished agent to ask.
            question: The question; the agent answers with its full context.
        """
        return await sup.ask(agent_id, question)

    return [list_agents, read_transcript, search_transcripts, ask_agent]
