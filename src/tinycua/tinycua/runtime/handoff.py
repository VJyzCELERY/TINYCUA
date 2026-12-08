"""Handoff tools of checker agents inside a delegation chain.

A chain agent may hand its work to the next fresh agent of the chain: the
Task Assessor with ``revise_plan``, the Result Reviewer with ``request_fix``
or ``request_replan``, the Task Executor with ``declare_blocker``. A handoff
tool only records the request; the worker's chain runner reads it after the
agent's run ends and spawns the next agents. After a handoff the stop guard
refuses every further tool call of that run. Finishing without a handoff tool
is the agent's approval or final word.

The plan chain's Task Analyzer submits its plan with ``propose_tasks``: a list
of ``{title, description}`` items recorded on the same record (a later valid
call replaces it). It is not a handoff, so the stop guard does not apply.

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
        tasks: Task Analyzer's last valid ``propose_tasks`` items, or ``None``.
    """

    capped: bool = False
    tool: str | None = None
    text: str = ""
    refused: bool = False
    tasks: list[dict[str, str]] | None = None

    def propose(self, tasks: Any) -> str:
        """Record a proposed plan and return the tool's answer for the model."""
        try:
            self.tasks = _plan_items(tasks)
        except ValueError as exc:
            return f"error: {exc}"
        return (
            f"Plan recorded ({len(self.tasks)} tasks). Finish with a one-line summary."
        )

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


MAX_DESCRIPTION = 1500
"""Longest task description ``propose_tasks`` accepts."""
MAX_CODE_LINES = 10
"""Longest fenced code block a task description may hold."""


def _plan_items(tasks: Any) -> list[dict[str, str]]:
    """Validate proposed tasks into ``{title, description}`` items.

    Raises:
        ValueError: If ``tasks`` is not a non-empty list, or an item lacks a
            non-blank title or description.
    """
    if not isinstance(tasks, list) or not tasks:
        msg = "give a non-empty list of tasks"
        raise ValueError(msg)
    items = []
    for n, item in enumerate(tasks, 1):
        fields = item if isinstance(item, dict) else {}
        title = str(fields.get("title") or "").strip()
        description = str(fields.get("description") or "").strip()
        if not title or not description:
            msg = f"task {n} needs a non-empty title and description"
            raise ValueError(msg)
        _check_planning(n, description)
        items.append({"title": title, "description": description})
    return items


def _check_planning(n: int, description: str) -> None:
    """Refuse a description that does the work instead of describing it.

    Raises:
        ValueError: If it is longer than ``MAX_DESCRIPTION`` characters or has a
            fenced code block longer than ``MAX_CODE_LINES`` lines.
    """
    hint = "describe what to do and how to check it; do not write the code or file"
    if len(description) > MAX_DESCRIPTION:
        msg = (
            f"task {n} description is {len(description)} characters "
            f"(max {MAX_DESCRIPTION}); {hint}"
        )
        raise ValueError(msg)
    blocks = description.split("```")[1::2]
    longest = max((len(b.strip("\n").splitlines()) for b in blocks), default=0)
    if longest > MAX_CODE_LINES:
        msg = (
            f"task {n} has a code block of {longest} lines "
            f"(max {MAX_CODE_LINES}); {hint}"
        )
        raise ValueError(msg)


def handoff_tools(role: str, link: Handoff) -> list[Tool]:
    """Build the handoff tools of ``role`` for one chain agent run.

    Args:
        role: The agent's role; roles without handoff tools get none.
        link: Where the request is recorded.

    Returns:
        ``propose_tasks`` (task_analyzer), ``revise_plan`` (task_assessor),
        ``request_fix`` and ``request_replan`` (result_reviewer),
        ``declare_blocker`` (task_executor), or ``[]``.
    """

    @tool(name="propose_tasks")
    async def propose_tasks(tasks: list[dict[str, str]]) -> str:
        """Submit your plan: one item per task, in order.

        Args:
            tasks: Items {"title": short title, "description": full text of
                what to do and how to check it is done}.
        """
        return link.propose(tasks)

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
        "task_analyzer": [propose_tasks],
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
