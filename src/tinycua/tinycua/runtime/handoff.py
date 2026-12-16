"""Verdict and handoff tools of agents inside a delegation chain.

Every chain agent ends its run with one tool: the Task Analyzer submits its
plan with ``propose_tasks``; the Task Assessor gives ``approve_plan`` or
``revise_plan``; the Result Reviewer gives ``approve_result``, ``request_fix``
or ``request_replan``; the Task Executor may call ``declare_blocker``
(finishing normally means its work is ready for review). A valid call records
the request on the run's ``Handoff`` and returns ``StopRun``, so the run ends
right after the tool with the tool's text as its result. The text is not
repeated: the tool result is a short confirmation (``Verdict recorded: plan
approved.``) and no assistant message follows it. Invalid calls (blank
text, an invalid plan, a capped ``revise_plan``/``request_fix``) return
``error: ...`` and the run continues. The worker's chain runner reads the
record after the run and starts the next agents.

Example:
    >>> link = Handoff(capped=False)
    >>> tools = handoff_tools("task_assessor", link)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tinycua_sdk import StopRun, Tool, tool

_RECORDED = {
    "approve_plan": "Verdict recorded: plan approved.",
    "revise_plan": "Verdict recorded: revision requested.",
    "approve_result": "Verdict recorded: result approved.",
    "request_fix": "Verdict recorded: fix requested.",
    "request_replan": "Verdict recorded: replan requested.",
    "declare_blocker": "Blocker recorded.",
}
"""Tool result of a valid verdict/handoff; the run result keeps the full text."""

_CAPPED = {
    "revise_plan": (
        "error: the revision limit is reached; revise_plan is no longer"
        " available. Call approve_plan(review) if the plan is good enough."
    ),
    "request_fix": (
        "error: the fix limit is reached; request_fix is no longer available."
        " Call approve_result(review) or request_replan(reason)."
    ),
}


@dataclass
class Handoff:
    """Chain context of one agent run and the verdict or handoff it gave.

    Attributes:
        capped: The chain's round cap is reached; ``revise_plan`` and
            ``request_fix`` refuse.
        tool: Name of the verdict/handoff tool validly called, or ``None``.
        text: Its review, feedback, findings or reason (``propose_tasks``:
            the plan summary).
        tasks: Task Analyzer's valid ``propose_tasks`` items, or ``None``.
    """

    capped: bool = False
    tool: str | None = None
    text: str = ""
    tasks: list[dict[str, str]] | None = None

    def propose(self, tasks: Any) -> str | StopRun:
        """Record a proposed plan; ``StopRun`` ends the run, else an error."""
        try:
            self.tasks = _plan_items(tasks)
        except ValueError as exc:
            return f"error: {exc}"
        n = len(self.tasks)
        titles = "; ".join(t["title"] for t in self.tasks)
        self.tool, self.text = "propose_tasks", f"Proposed {n} tasks: {titles}"
        recorded = f"Plan recorded ({n} task{'s' if n > 1 else ''})."
        return StopRun(self.text, result=recorded, append=False)

    def request(self, name: str, text: str) -> str | StopRun:
        """Record a verdict or handoff; ``StopRun`` ends the run, else an error."""
        if self.capped and name in _CAPPED:
            return _CAPPED[name]
        text = (text or "").strip()
        if not text:
            return f"error: {name} needs a non-empty text"
        self.tool, self.text = name, text
        return StopRun(text, result=_RECORDED[name], append=False)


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
    """Build the verdict/handoff tools of ``role`` for one chain agent run.

    Args:
        role: The agent's role; roles without such tools get none.
        link: Where the call is recorded.

    Returns:
        ``propose_tasks`` (task_analyzer), ``approve_plan`` and
        ``revise_plan`` (task_assessor), ``approve_result``, ``request_fix``
        and ``request_replan`` (result_reviewer), ``declare_blocker``
        (task_executor), or ``[]``. Each ends the run when called validly.
    """

    @tool(name="propose_tasks", can_end_run=True)
    async def propose_tasks(tasks: list[dict[str, str]]) -> str | StopRun:
        """Submit your plan: one item per task, in order. Ends your turn.

        Args:
            tasks: Items {"title": short title, "description": full text of
                what to do and how to check it is done}.
        """
        return link.propose(tasks)

    @tool(name="approve_plan", can_end_run=True)
    async def approve_plan(review: str) -> str | StopRun:
        """Approve the plan. Ends your turn.

        Args:
            review: What you checked and why the plan is good.
        """
        return link.request("approve_plan", review)

    @tool(name="revise_plan", can_end_run=True)
    async def revise_plan(feedback: str) -> str | StopRun:
        """Send the plan back to a fresh Task Analyzer. Ends your turn.

        Args:
            feedback: Each problem in the plan and its fix.
        """
        return link.request("revise_plan", feedback)

    @tool(name="approve_result", can_end_run=True)
    async def approve_result(review: str) -> str | StopRun:
        """Approve the work on the task. Ends your turn.

        Args:
            review: What you checked and what you saw.
        """
        return link.request("approve_result", review)

    @tool(name="request_fix", can_end_run=True)
    async def request_fix(findings: str) -> str | StopRun:
        """Send the task to a fresh Task Executor to fix. Ends your turn.

        Args:
            findings: Each problem you found and its fix.
        """
        return link.request("request_fix", findings)

    @tool(name="request_replan", can_end_run=True)
    async def request_replan(reason: str) -> str | StopRun:
        """Stop this task and ask for a new plan for it. Ends your turn.

        Args:
            reason: Why the task cannot be finished as planned.
        """
        return link.request("request_replan", reason)

    @tool(name="declare_blocker", can_end_run=True)
    async def declare_blocker(reason: str) -> str | StopRun:
        """Say you cannot do the task as given. Ends your turn.

        Args:
            reason: What blocks you.
        """
        return link.request("declare_blocker", reason)

    return {
        "task_analyzer": [propose_tasks],
        "task_assessor": [approve_plan, revise_plan],
        "result_reviewer": [approve_result, request_fix, request_replan],
        "task_executor": [declare_blocker],
    }.get(role, [])
