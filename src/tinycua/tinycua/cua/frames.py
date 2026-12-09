"""Stored screen frames: PNG files per agent plus ``screen.frame`` events.

Frames live at ``<data>/frames/<session_id>/<agent_id>/<frame_id>.png``; each
agent has its own screen. Frame ids sort by creation time, so the latest
frame is the greatest id.

Example:
    >>> frames = FrameStore(data_dir, bus)
    >>> frame_id = await frames.save(session_id, agent_id, png, 1280, 800)
    >>> frames.latest(session_id, agent_id)  # Path of that PNG
"""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from typing import Any, Protocol

_SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")
_FRAME_ID = re.compile(r"frm-[0-9a-f]+")


class EventPublisher(Protocol):
    """What the store needs from :class:`~tinycua.runtime.events.EventBus`."""

    async def publish(
        self,
        session_id: str,
        type_: str,
        payload: dict[str, Any],
        agent_run_id: str | None = None,
    ) -> Any:
        """Publish one event."""
        ...


class FrameStore:
    """Save and find screen frames."""

    def __init__(self, data_dir: Path, bus: EventPublisher | None = None) -> None:
        """Create a store under ``data_dir/frames``; ``bus`` gets frame events."""
        self.root = data_dir / "frames"
        self.bus = bus

    async def save(
        self, session_id: str, agent_id: str, png: bytes, width: int, height: int
    ) -> str:
        """Store one PNG frame and publish ``screen.frame`` (tagged with the agent).

        Args:
            session_id: Owning session (a safe id).
            agent_id: Agent whose screen it shows (a safe id).
            png: Encoded PNG bytes.
            width: Image width in pixels.
            height: Image height in pixels.

        Returns:
            The new frame id.

        Raises:
            ValueError: Unsafe session or agent id.
        """
        for value in (session_id, agent_id):
            if not _SAFE_ID.fullmatch(value):
                raise ValueError(f"invalid id: {value!r}")
        frame_id = f"frm-{time.time_ns():016x}{uuid.uuid4().hex[:6]}"
        folder = self.root / session_id / agent_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{frame_id}.png").write_bytes(png)
        if self.bus is not None:
            payload = {"frame_id": frame_id, "width": width, "height": height}
            await self.bus.publish(
                session_id, "screen.frame", payload, agent_run_id=agent_id
            )
        return frame_id

    def latest(self, session_id: str, agent_id: str | None = None) -> Path | None:
        """Return the newest frame PNG of a session (or one agent), or ``None``."""
        ids = [session_id] if agent_id is None else [session_id, agent_id]
        if not all(_SAFE_ID.fullmatch(i) for i in ids):
            return None
        folder = self.root.joinpath(*ids)
        return max(folder.glob("**/frm-*.png"), key=lambda p: p.name, default=None)

    def path(self, frame_id: str) -> Path | None:
        """Return the PNG path of a frame id, or ``None`` if unknown or unsafe."""
        if not _FRAME_ID.fullmatch(frame_id):
            return None
        return next(self.root.glob(f"*/*/{frame_id}.png"), None)
