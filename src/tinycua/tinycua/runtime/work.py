"""Worker goal, facts and task list, plus the tools that edit them.

The Information Digester distills what it learns into the worker's **goal** (free text:
objective, constraints, acceptance notes, key facts) plus a short **summary**
(one or two sentences, at most ``SUMMARY_MAX`` chars). Every goal write is a new
version; the latest is current. Planning roles get the full goal in their
brief; task-focused roles get only the summary (see ``brief_with_goal``).
Facts are short statements agents record with their source; tasks are the
Information Digester-owned plan. Tool outputs stay short for small models, and invalid
input comes back as ``error: ...`` text instead of an exception.
"""

from __future__ import annotations

import time

from tinycua_sdk import Tool, tool

from tinycua.store.db import Database

TASK_STATUSES = ("pending", "in_progress", "done", "failed", "skipped")
_RESULT_WIDTH = 200
SUMMARY_MAX = 200
"""Longest goal summary, in characters."""


def _required(value: str, what: str) -> str:
    """Return ``value`` stripped, raising ``ValueError`` when it is blank."""
    text = (value or "").strip()
    if not text:
        msg = f"{what} is empty"
        raise ValueError(msg)
    return text


def first_sentence(text: str) -> str:
    """Return the first sentence of ``text`` (up to ``. `` or a newline).

    Args:
        text: Goal text.

    Returns:
        The sentence, stripped and cut to ``SUMMARY_MAX`` chars.
    """
    line = (text or "").strip().split("\n", 1)[0]
    head, dot, _ = line.partition(". ")
    return (head + dot).strip()[:SUMMARY_MAX]


def _summary(value: str) -> str:
    """Return a stripped goal summary, raising ``ValueError`` if blank or long."""
    text = _required(value, "goal summary")
    if len(text) > SUMMARY_MAX:
        msg = f"goal summary is longer than {SUMMARY_MAX} chars"
        raise ValueError(msg)
    return text


def _task_rows(tasks: list) -> list[tuple[str, str]]:
    """Validate task items into ``(title, description)`` pairs."""
    if not tasks:
        msg = "give at least one task"
        raise ValueError(msg)
    rows = []
    for item in tasks:
        if not isinstance(item, dict):
            msg = "each task needs a title"
            raise ValueError(msg)
        title = _required(str(item.get("title") or ""), "task title")
        rows.append((title, str(item.get("description") or "").strip()))
    return rows


class WorkStore:
    """Goal versions, facts and tasks of workers, keyed by worker id."""

    def __init__(self, db: Database) -> None:
        """Bind the store to a database.

        Args:
            db: Migrated database holding the work tables.
        """
        self.db = db

    async def set_goal(
        self, worker_id: str, content: str, summary: str | None = None
    ) -> int:
        """Store a new goal version for a worker.

        Args:
            worker_id: Worker the goal belongs to.
            content: Full goal text; replaces the previous version.
            summary: Short summary; ``None`` uses the goal's first sentence.

        Returns:
            The new version number (1 for the first goal).

        Raises:
            ValueError: If ``content`` is blank, or ``summary`` is blank or
                longer than ``SUMMARY_MAX`` chars.
        """
        content = _required(content, "goal")
        summary = first_sentence(content) if summary is None else _summary(summary)
        row = await self.db.fetch_one(
            "SELECT COALESCE(MAX(version), 0) + 1 FROM worker_goals"
            " WHERE worker_id = ?",
            (worker_id,),
        )
        version = int(row[0])
        await self.db.execute(
            "INSERT INTO worker_goals(worker_id, version, content, summary,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (worker_id, version, content, summary, time.time()),
        )
        return version

    async def current_goal(self, worker_id: str) -> str | None:
        """Return the latest goal text of a worker, or ``None`` if unset."""
        row = await self.db.fetch_one(
            "SELECT content FROM worker_goals WHERE worker_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (worker_id,),
        )
        return row[0] if row else None

    async def current_goal_summary(self, worker_id: str) -> str | None:
        """Return the latest goal summary of a worker, or ``None`` if unset.

        A goal stored before summaries existed falls back to its first sentence.
        """
        row = await self.db.fetch_one(
            "SELECT content, summary FROM worker_goals WHERE worker_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (worker_id,),
        )
        if row is None:
            return None
        return row["summary"] or first_sentence(row["content"])

    async def goal_version(self, worker_id: str) -> int | None:
        """Return the latest goal version of a worker, or ``None`` if unset."""
        row = await self.db.fetch_one(
            "SELECT MAX(version) FROM worker_goals WHERE worker_id = ?",
            (worker_id,),
        )
        return row[0]

    async def record_fact(
        self,
        worker_id: str,
        statement: str,
        source: str,
        agent_run_id: str | None = None,
    ) -> int:
        """Record a fact for a worker.

        Args:
            worker_id: Worker the fact belongs to.
            statement: The fact itself.
            source: Where it came from (file, URL, agent); may be empty.
            agent_run_id: Agent that found it, if known.

        Returns:
            The fact id.

        Raises:
            ValueError: If ``statement`` is blank.
        """
        statement = _required(statement, "fact statement")
        return await self.db.execute(
            "INSERT INTO facts(worker_id, agent_run_id, statement, source,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (worker_id, agent_run_id, statement, (source or "").strip(), time.time()),
        )

    async def list_facts(self, worker_id: str) -> list[dict]:
        """Return a worker's facts, oldest first."""
        return await self.db.fetch_all(
            "SELECT id, agent_run_id, statement, source, created_at FROM facts"
            " WHERE worker_id = ? ORDER BY id",
            (worker_id,),
        )

    async def _check_owner(self, worker_id: str, task_id: int) -> None:
        """Raise ``ValueError`` unless ``task_id`` belongs to ``worker_id``."""
        row = await self.db.fetch_one(
            "SELECT 1 FROM tasks WHERE id = ? AND worker_id = ?",
            (task_id, worker_id),
        )
        if row is None:
            msg = f"no task #{task_id}"
            raise ValueError(msg)

    async def create_tasks(
        self, worker_id: str, tasks: list, parent_id: int | None = None
    ) -> list[int]:
        """Add tasks to a worker's list.

        Args:
            worker_id: Worker owning the tasks.
            tasks: Items ``{"title": str, "description": str?}``.
            parent_id: Optional parent task (must belong to the worker).

        Returns:
            The new task ids, in input order.

        Raises:
            ValueError: If the list is empty, an item lacks a title, or the
                parent is not one of the worker's tasks.
        """
        rows = _task_rows(tasks)
        if parent_id is not None:
            await self._check_owner(worker_id, parent_id)
        now = time.time()
        return [
            await self.db.execute(
                "INSERT INTO tasks(worker_id, parent_id, title, description,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (worker_id, parent_id, title, description, now, now),
            )
            for title, description in rows
        ]

    async def list_tasks(self, worker_id: str) -> list[dict]:
        """Return a worker's tasks in creation order."""
        return await self.db.fetch_all(
            "SELECT id, parent_id, title, description, status, result"
            " FROM tasks WHERE worker_id = ? ORDER BY id",
            (worker_id,),
        )

    async def update_task(
        self,
        worker_id: str,
        task_id: int,
        status: str | None = None,
        result: str | None = None,
    ) -> None:
        """Change a task's status and/or result.

        Args:
            worker_id: Worker that must own the task.
            task_id: Task to update.
            status: One of ``TASK_STATUSES``.
            result: Outcome text; replaces the previous result.

        Raises:
            ValueError: If the status is unknown, nothing is given, or the
                task does not belong to the worker.
        """
        if status is None and result is None:
            msg = "nothing to update; give status or result"
            raise ValueError(msg)
        if status is not None and status not in TASK_STATUSES:
            msg = f"invalid status {status!r}; use {'|'.join(TASK_STATUSES)}"
            raise ValueError(msg)
        await self._check_owner(worker_id, task_id)
        await self.db.execute(
            "UPDATE tasks SET status = COALESCE(?, status),"
            " result = COALESCE(?, result), updated_at = ? WHERE id = ?",
            (status, result, time.time(), task_id),
        )


def brief_with_goal(
    goal: str | None,
    brief: str,
    request: str | None = None,
    *,
    summary: bool = False,
) -> str:
    """Build a subagent's first user message: goal, request, then its task.

    Args:
        goal: The worker's current goal (or its summary), if any.
        brief: What this subagent should do (its role's assignment).
        request: Context from the requester, shown as information, not as the task.
        summary: ``goal`` is the summary; label it so the task stays the work.

    Returns:
        The message text; empty goal or request sections are omitted.
    """
    label = "Goal (summary; your task below is what you do)" if summary else "Goal"
    sections = [
        f"{label}:\n{goal.strip()}" if goal and goal.strip() else "",
        f"Request:\n{request.strip()}" if request and request.strip() else "",
        f"Your task:\n{brief}",
    ]
    return "\n\n".join(part for part in sections if part)


def goal_tools(store: WorkStore, worker_id: str) -> list[Tool]:
    """Build the Information Digester's ``set_goal`` and ``update_goal`` tools.

    Args:
        store: Work store.
        worker_id: Worker whose goal the tools write.

    Returns:
        The two tools.
    """

    async def save(content: str, summary: str) -> str:
        try:
            version = await store.set_goal(worker_id, content, summary or "")
        except ValueError as exc:
            return f"error: {exc}"
        return f"goal v{version} saved"

    @tool(name="set_goal")
    async def set_goal(content: str, summary: str) -> str:
        """Write the worker's goal: objective, constraints, acceptance, key facts.

        Args:
            content: The full goal text.
            summary: One or two sentences: what the user wants, no acceptance
                details (at most 200 chars).
        """
        return await save(content, summary)

    @tool(name="update_goal")
    async def update_goal(content: str, summary: str) -> str:
        """Replace the goal with a revised full text (keeps old versions).

        Args:
            content: The full revised goal text.
            summary: One or two sentences: what the user wants, no acceptance
                details (at most 200 chars).
        """
        if await store.current_goal(worker_id) is None:
            return "error: no goal yet; use set_goal first"
        return await save(content, summary)

    return [set_goal, update_goal]


def fact_tools(store: WorkStore, worker_id: str, agent_run_id: str) -> list[Tool]:
    """Build ``record_fact`` and ``list_facts`` for one agent of a worker.

    Args:
        store: Work store.
        worker_id: Worker the facts belong to.
        agent_run_id: Agent credited with recorded facts.

    Returns:
        The two tools.
    """

    @tool(name="record_fact")
    async def record_fact(statement: str, source: str = "") -> str:
        """Save one fact you verified, so other agents can reuse it.

        Args:
            statement: The fact, in one short sentence.
            source: Where you found it (file path, URL, command).
        """
        try:
            await store.record_fact(worker_id, statement, source, agent_run_id)
        except ValueError as exc:
            return f"error: {exc}"
        return "fact recorded"

    @tool(name="list_facts")
    async def list_facts() -> str:
        """List the facts recorded so far."""
        facts = await store.list_facts(worker_id)
        lines = [
            f"{n}. {f['statement']}" + (f" ({f['source']})" if f["source"] else "")
            for n, f in enumerate(facts, 1)
        ]
        return "\n".join(lines) or "no facts yet"

    return [record_fact, list_facts]


def _task_line(task: dict) -> str:
    """Format one task as a single short line."""
    line = f"#{task['id']} [{task['status']}] {task['title']}"
    if task["description"]:
        line += f" - {task['description']}"
    if task["parent_id"] is not None:
        line += f" (in #{task['parent_id']})"
    if task["result"]:
        line += f" => {task['result'][:_RESULT_WIDTH]}"
    return line


def task_tools(store: WorkStore, worker_id: str) -> list[Tool]:
    """Build ``create_tasks``, ``list_tasks`` and ``update_task``.

    Args:
        store: Work store.
        worker_id: Worker whose task list the tools edit.

    Returns:
        The three tools.
    """

    @tool(name="create_tasks")
    async def create_tasks(
        tasks: list[str | dict[str, str]], parent_id: int | None = None
    ) -> str:
        """Add tasks by hand; draft_tasks creates approved plans for you.

        Args:
            tasks: Items {"title": short title, "description": full text of
                what to do and how to check it is done}. Give each task a
                full description; a title alone loses the detail. Plain
                title strings are also accepted.
            parent_id: Task these are subtasks of, if any.
        """
        items = [{"title": t} if isinstance(t, str) else t for t in tasks or []]
        try:
            ids = await store.create_tasks(worker_id, items, parent_id)
        except ValueError as exc:
            return f"error: {exc}"
        return "created tasks " + ", ".join(f"#{i}" for i in ids)

    @tool(name="list_tasks")
    async def list_tasks() -> str:
        """List the plan's tasks with status and result."""
        tasks = await store.list_tasks(worker_id)
        return "\n".join(_task_line(t) for t in tasks) or "no tasks yet"

    @tool(name="update_task")
    async def update_task(
        task_id: int, status: str | None = None, result: str | None = None
    ) -> str:
        """Set a task's status and/or result.

        Args:
            task_id: Task number.
            status: pending, in_progress, done, failed or skipped.
            result: Short outcome of the task.
        """
        try:
            await store.update_task(worker_id, task_id, status, result)
        except ValueError as exc:
            return f"error: {exc}"
        return f"task #{task_id} updated"

    return [create_tasks, list_tasks, update_task]
