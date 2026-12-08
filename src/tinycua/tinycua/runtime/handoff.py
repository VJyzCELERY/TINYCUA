"""Handoff tools of checker agents inside a delegation chain.

A chain agent may hand its work to the next fresh agent of the chain: the
Task Assessor with ``revise_plan``, the Result Reviewer with ``request_fix``
or ``request_replan``, the Task Executor with ``declare_blocker``. A handoff
tool only records the request; the worker's chain runner reads it after the
agent's run ends and spawns the next agents. After a handoff the stop guard
refuses every further tool call of that run. Finishing without a handoff tool
is the agent's approval or final word.

Example:
    >>> link = Handoff(capped=False)
    >>> tools = handoff_tools("task_assessor", link)
    >>> spec.before_tool = stop_guard(link, spec.before_tool)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tinycua_sdk import Tool, tool
from tinycua_sdk.agent.run import RunContext

from tinycua.runtime.agents import ToolGuard

HANDED_OFF = "Handed off. Stop now: reply with one short line, no tool calls."
STOP = "error: you already handed off; stop now and reply with one short line"
_CAPPED = {
    "revise_plan": (
        "error: the revision limit is reached; revise_plan is no longer"
        " available. Finish with your final review of this plan."
    ),
    "request_fix": (
        "error: the fix limit is reached; request_fix is no longer available."
        " Approve by finishing with your review, or call request_replan(reason)."
    ),
}


@dataclass
class Handoff:
    """Chain context of one agent run and the handoff it requested.

    Attributes:
        capped: The chain's round cap is reached; ``revise_plan`` and
            ``request_fix`` refuse.
        tool: Name of the handoff tool called, or ``None``.
        text: Its feedback, findings or reason.
        refused: A capped handoff was attempted and refused.
    """

    capped: bool = False
    tool: str | None = None
    text: str = ""
    refused: bool = False

    def request(self, name: str, text: str) -> str:
        """Record a handoff request and return the tool's answer for the model."""
        if self.capped and name in _CAPPED:
            self.refused = True
            return _CAPPED[name]
        text = (text or "").strip()
        if not text:
            return f"error: {name} needs a non-empty text"
        self.tool, self.text = name, text
        return HANDED_OFF


def handoff_tools(role: str, link: Handoff) -> list[Tool]:
    """Build the handoff tools of ``role`` for one chain agent run.

    Args:
        role: The agent's role; roles without handoff tools get none.
        link: Where the request is recorded.

    Returns:
        ``revise_plan`` (task_assessor), ``request_fix`` and ``request_replan``
        (result_reviewer), ``declare_blocker`` (task_executor), or ``[]``.
    """

    @tool(name="revise_plan")
    async def revise_plan(feedback: str) -> str:
        """Send the plan to a fresh Task Analyzer with your feedback, then stop.

        Args:
            feedback: Each problem in the plan and its fix.
        """
        return link.request("revise_plan", feedback)

    @tool(name="request_fix")
    async def request_fix(findings: str) -> str:
        """Send the task to a fresh Task Executor to fix, then stop.

        Args:
            findings: Each problem you found and its fix.
        """
        return link.request("request_fix", findings)

    @tool(name="request_replan")
    async def request_replan(reason: str) -> str:
        """Stop this task and ask for a new plan for it, then stop.

        Args:
            reason: Why the task cannot be finished as planned.
        """
        return link.request("request_replan", reason)

    @tool(name="declare_blocker")
    async def declare_blocker(reason: str) -> str:
        """Say you cannot do the task as given, then stop.

        Args:
            reason: What blocks you.
        """
        return link.request("declare_blocker", reason)

    return {
        "task_assessor": [revise_plan],
        "result_reviewer": [request_fix, request_replan],
        "task_executor": [declare_blocker],
    }.get(role, [])


def stop_guard(link: Handoff, inner: ToolGuard | None) -> ToolGuard:
    """Refuse tool calls after a handoff; otherwise defer to ``inner``.

    Args:
        link: The agent run's handoff record.
        inner: The spec's existing guard (approvals), if any.
    """

    async def before_tool(ctx: RunContext, call: dict[str, Any]) -> Any | None:
        if link.tool is not None:
            return STOP
        return None if inner is None else await inner(ctx, call)

    return before_tool
