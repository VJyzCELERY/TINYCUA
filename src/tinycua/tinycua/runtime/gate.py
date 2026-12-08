"""LLM concurrency gate: a live-resizable FIFO semaphore with a priority lane.

``max_parallel_llm = 1`` makes every agent's LLM calls strictly sequential;
the main agent uses the priority lane so user-facing turns go first.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import AsyncIterator


class LLMGate:
    """Limit concurrent LLM calls across all agents."""

    def __init__(self, limit: int = 1) -> None:
        self._limit = max(1, limit)
        self._active = 0
        self._normal: deque[asyncio.Future] = deque()
        self._priority: deque[asyncio.Future] = deque()

    @property
    def limit(self) -> int:
        """Current maximum number of concurrent holders."""
        return self._limit

    def set_limit(self, limit: int) -> None:
        """Change the limit; extra capacity admits waiters immediately.

        Args:
            limit: New limit (minimum 1).
        """
        self._limit = max(1, limit)
        self._admit()

    @contextlib.asynccontextmanager
    async def slot(self, *, priority: bool = False) -> AsyncIterator[None]:
        """Hold one slot for the duration of the block.

        Args:
            priority: Use the priority lane (served before normal waiters).

        Yields:
            Nothing; the slot is released on exit, cancellation included.
        """
        if self._active < self._limit and not (self._priority or self._normal):
            self._active += 1
        else:
            waiter = asyncio.get_running_loop().create_future()
            (self._priority if priority else self._normal).append(waiter)
            try:
                await waiter
            except asyncio.CancelledError:
                if waiter.done() and not waiter.cancelled():
                    self._release()
                else:
                    self._discard(waiter)
                raise
        try:
            yield
        finally:
            self._release()

    def _discard(self, waiter: asyncio.Future) -> None:
        for lane in (self._priority, self._normal):
            if waiter in lane:
                lane.remove(waiter)

    def _release(self) -> None:
        self._active -= 1
        self._admit()

    def _admit(self) -> None:
        while self._active < self._limit and (self._priority or self._normal):
            waiter = (self._priority or self._normal).popleft()
            if not waiter.done():
                self._active += 1
                waiter.set_result(None)
