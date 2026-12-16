"""User approval of side-effecting tool calls.

In an ``ask`` session, a call to a gated tool (real ``bash``, ``write``,
``edit``, CUA launch and input) is stored as a pending approval, announced as an
``approval.requested`` event, and the agent waits in ``awaiting_approval``
until the user decides. Approved calls run; denied calls return an error the
model can read. ``yolo`` sessions and sandboxed agents are not gated.

Example:
    >>> spec = AgentSpec("task_executor", prompt, tools,
    ...                  before_tool=approvals.guard(session_id, sandboxed=False))
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from tinycua_sdk.agent.run import RunContext

from tinycua.runtime.agents import AgentHost, ToolGuard
from tinycua.store.db import Database

GATED_TOOLS = frozenset(
    {
        "bash",
        "process_start",
        "write",
        "edit",
        "screen_launch",
        "screen_click",
        "screen_type",
        "screen_key",
        "screen_scroll",
    }
)
# Screen input reaches apps outside the sandbox (a sandboxed agent's apps run
# in its sandbox, but input goes to whatever window is focused), so these are
# gated even for sandboxed agents. screen_close only closes a window on the
# agent's own screen and is not gated.
SCREEN_ACTIONS = frozenset(
    {"screen_launch", "screen_click", "screen_type", "screen_key", "screen_scroll"}
)
DENIED = {"error": "denied by the user; do not retry this call unless asked"}


class Approvals:
    """Create, await and decide approval requests for one runtime."""

    def __init__(self, db: Database, host: AgentHost) -> None:
        self.db, self.host = db, host
        self._waiting: dict[str, asyncio.Future[bool]] = {}

    def guard(
        self,
        session_id: str,
        *,
        sandboxed: bool,
        gated: frozenset[str] = GATED_TOOLS,
    ) -> ToolGuard:
        """Return a ``before_tool`` guard for an agent in ``session_id``.

        Args:
            session_id: Session whose approval mode applies (read per call).
            sandboxed: Sandboxed agents need approval only for screen actions.
            gated: Tool names that need approval in ``ask`` mode.
        """

        async def before_tool(ctx: RunContext, call: dict[str, Any]) -> Any | None:
            name = call["name"]
            if name not in gated or (sandboxed and name not in SCREEN_ACTIONS):
                return None
            row = await self.db.fetch_one(
                "SELECT approval_mode FROM sessions WHERE id = ?", (session_id,)
            )
            if row is None or row[0] != "ask":
                return None
            approved = await self._request(session_id, ctx.agent_id, call)
            return None if approved else DENIED

        return before_tool

    async def _request(self, session_id: str, agent_id: str, call: dict) -> bool:
        """Store a pending request, park the agent and wait for the decision."""
        approval_id = f"apr-{uuid.uuid4().hex[:12]}"
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._waiting[approval_id] = future
        args = json.dumps(call.get("arguments") or {})
        await self.db.execute(
            "INSERT INTO approvals(id, session_id, agent_run_id, tool_name, args_json,"
            " status, created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?)",
            (approval_id, session_id, agent_id, call["name"], args, time.time()),
        )
        try:
            await self.host.bus.publish(
                session_id,
                "approval.requested",
                {
                    "id": approval_id,
                    "tool": call["name"],
                    "arguments": json.loads(args),
                },
                agent_run_id=agent_id,
            )
            await self.host.set_status(agent_id, "awaiting_approval")
            approved = await future
        except asyncio.CancelledError:
            # Cancelled at any point after the row exists: never leave it pending.
            await self._settle(approval_id, approve=False)
            raise
        finally:
            self._waiting.pop(approval_id, None)
        await self.host.set_status(agent_id, "running")
        return approved

    async def decide(self, approval_id: str, *, approve: bool) -> bool:
        """Approve or deny a pending request.

        Returns:
            ``False`` when the id is unknown or already decided.
        """
        if not await self._settle(approval_id, approve=approve):
            return False
        future = self._waiting.get(approval_id)
        if future is not None and not future.done():
            future.set_result(approve)
        return True

    async def _settle(self, approval_id: str, *, approve: bool) -> bool:
        """Record a decision once; announce it. ``False`` if not pending."""
        row = await self.get(approval_id)
        if row is None or row["status"] != "pending":
            return False
        status = "approved" if approve else "denied"
        await self.db.execute(
            "UPDATE approvals SET status = ?, decided_at = ?"
            " WHERE id = ? AND status = 'pending'",
            (status, time.time(), approval_id),
        )
        await self.host.bus.publish(
            row["session_id"],
            "approval.decided",
            {"id": approval_id, "status": status},
            agent_run_id=row["agent_run_id"],
        )
        return True

    async def get(self, approval_id: str) -> dict[str, Any] | None:
        """Return one approval row, or ``None``."""
        rows = await self.db.fetch_all(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        )
        return rows[0] if rows else None

    async def list(
        self, session_id: str, status: str | None = None
    ) -> list[dict[str, Any]]:
        """List a session's approvals, oldest first, optionally by status."""
        return await self.db.fetch_all(
            "SELECT * FROM approvals WHERE session_id = ?"
            " AND (? IS NULL OR status = ?) ORDER BY created_at",
            (session_id, status, status),
        )

    async def recover(self) -> int:
        """Deny requests left pending by a previous process.

        Returns:
            Number of requests denied.
        """
        rows = await self.db.fetch_all(
            "SELECT id FROM approvals WHERE status = 'pending'"
        )
        orphans = [row["id"] for row in rows if row["id"] not in self._waiting]
        for approval_id in orphans:
            await self._settle(approval_id, approve=False)
        return len(orphans)
