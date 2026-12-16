import asyncio

import pytest

from tinycua.runtime.gate import LLMGate


async def _hold(gate, log, name, delay=0.05, priority=False):
    async with gate.slot(priority=priority):
        log.append(("in", name))
        await asyncio.sleep(delay)
        log.append(("out", name))


async def test_capacity_one_never_overlaps():
    """Condition: limit 1, three holders. Expected: strictly sequential."""
    gate, log = LLMGate(1), []
    await asyncio.gather(*(_hold(gate, log, n) for n in "abc"))
    assert [k for k, _ in log] == ["in", "out"] * 3


async def test_capacity_two_allows_overlap():
    """Condition: limit 2. Expected: two holders inside at once."""
    gate, log = LLMGate(2), []
    await asyncio.gather(*(_hold(gate, log, n) for n in "ab"))
    assert [k for k, _ in log][:2] == ["in", "in"]


async def test_priority_waiter_jumps_queue():
    """Condition: busy gate, normal then priority waiter.

    Expected: priority goes first.
    """
    gate, log = LLMGate(1), []
    first = asyncio.ensure_future(_hold(gate, log, "busy", 0.1))
    await asyncio.sleep(0.01)
    normal = asyncio.ensure_future(_hold(gate, log, "normal"))
    await asyncio.sleep(0.01)
    prio = asyncio.ensure_future(_hold(gate, log, "main", priority=True))
    await asyncio.gather(first, normal, prio)
    assert [n for k, n in log if k == "in"] == ["busy", "main", "normal"]


async def test_raising_limit_admits_waiters_immediately():
    """Condition: limit raised while a waiter is queued. Expected: waiter admitted."""
    gate, log = LLMGate(1), []
    a = asyncio.ensure_future(_hold(gate, log, "a", 0.3))
    await asyncio.sleep(0.01)
    b = asyncio.ensure_future(_hold(gate, log, "b", 0.01))
    await asyncio.sleep(0.01)
    gate.set_limit(2)
    await asyncio.sleep(0.05)
    assert ("in", "b") in log
    await asyncio.gather(a, b)


async def test_cancelled_waiter_does_not_leak_slot():
    """Condition: waiter cancelled while queued. Expected: later holders still run."""
    gate = LLMGate(1)
    log = []
    a = asyncio.ensure_future(_hold(gate, log, "a", 0.05))
    await asyncio.sleep(0.01)
    b = asyncio.ensure_future(_hold(gate, log, "b"))
    await asyncio.sleep(0.01)
    b.cancel()
    with pytest.raises(asyncio.CancelledError):
        await b
    await a
    await asyncio.wait_for(_hold(gate, log, "c"), 1)
