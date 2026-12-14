"""Interrupt/resume protocol around a main-agent turn.

A user message interrupt-pauses every running non-main agent of the session;
after the main turn those agents auto-resume unless a hold was set meanwhile
(user UI pause or the main agent's ``pause_worker``). Steering a paused agent
needs no queue here: ``AgentHost.steer`` queues the message inside the SDK run,
which delivers it before the next LLM call after resume.

Example:
    >>> control = SessionControl(host)
    >>> await control.interrupt_session(session_id)
    >>> ...  # main turn
    >>> await control.auto_resume(session_id)
"""

from __future__ import annotations

from tinycua_sdk import RunStatus

from tinycua.runtime.agents import AgentHost

_ACTIVE = (RunStatus.PENDING, RunStatus.RUNNING)


class SessionControl:
    """Interrupt-pause and auto-resume a session's agents; hold and release."""

    def __init__(self, host: AgentHost) -> None:
        self.host = host
        self._interrupted: dict[str, list[str]] = {}

    async def interrupt_session(self, session_id: str) -> list[str]:
        """Interrupt-pause every live, running, unheld non-main agent.

        Returns:
            Ids paused by this call, in creation order.
        """
        known = self._interrupted.setdefault(session_id, [])
        paused = []
        for row in await self.host.list(session_id):
            aid = row["id"]
            run = self.host.live(aid)
            if row["role"] == "main" or row["hold"] or aid in known:
                continue
            if run is not None and run.status in _ACTIVE:
                await self.host.pause(aid)
                paused.append(aid)
        known.extend(paused)
        return paused

    async def auto_resume(
        self, session_id: str, steers: dict[str, str] | None = None
    ) -> list[str]:
        """Resume interrupt-paused agents that were not held meanwhile.

        Args:
            session_id: Session whose interrupt bookkeeping is consumed.
            steers: Optional message per agent id, delivered on resume.

        Returns:
            Ids actually resumed.
        """
        steers = steers or {}
        resumed = []
        for aid in self._interrupted.pop(session_id, []):
            if (await self.host.get(aid))["hold"]:
                continue
            if await self.host.resume(aid, steers.get(aid)):
                resumed.append(aid)
        return resumed

    def forget(self, session_id: str, agent_ids: list[str]) -> None:
        """Drop deleted agents from the session's interrupt bookkeeping."""
        if session_id in self._interrupted:
            gone = set(agent_ids)
            self._interrupted[session_id] = [
                a for a in self._interrupted[session_id] if a not in gone
            ]

    async def hold(self, agent_id: str) -> bool:
        """User/UI pause that survives auto-resume.

        Returns:
            Whether a live run was paused.
        """
        return await self.host.pause(agent_id, hold=True)

    async def release(self, agent_id: str, message: str | None = None) -> bool:
        """Clear a hold and resume, optionally steering first.

        Returns:
            Whether a live run was resumed.
        """
        return await self.host.resume(agent_id, message)
