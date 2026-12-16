import asyncio

from tinycua.runtime.events import EventBus


async def _seed(db):
    await db.execute(
        "INSERT INTO sessions(id, title, workdir, approval_mode, created_at,"
        " updated_at) VALUES ('s', 't', '/w', 'ask', 0, 0)"
    )


async def test_publish_persists_and_replays_from_since(db):
    """Condition: 3 events then subscribe since=1. Expected: replay of seq 2..3."""
    await _seed(db)
    bus = EventBus(db)
    for i in range(3):
        await bus.publish("s", "x", {"i": i})
    sub = bus.subscribe("s", since=1)
    got = [await anext(sub), await anext(sub)]
    assert [e["payload"]["i"] for e in got] == [1, 2]
    assert [e["seq"] for e in got] == [2, 3]
    await sub.aclose()


async def test_live_events_follow_replay_without_duplicates(db):
    """Condition: subscriber attached, new event published. Expected: delivered once."""
    await _seed(db)
    bus = EventBus(db)
    await bus.publish("s", "x", {"i": 0})
    sub = bus.subscribe("s", since=0)
    assert (await anext(sub))["payload"] == {"i": 0}
    await bus.publish("s", "x", {"i": 1})
    nxt = await asyncio.wait_for(anext(sub), 1)
    assert nxt["payload"] == {"i": 1}
    await sub.aclose()


async def test_ephemeral_events_are_broadcast_not_persisted(db):
    """Condition: ephemeral delta published.

    Expected: live subscriber sees it, DB doesn't.
    """
    await _seed(db)
    bus = EventBus(db)
    sub = bus.subscribe("s", since=0)
    waiter = asyncio.ensure_future(anext(sub))
    await asyncio.sleep(0)
    await bus.publish("s", "llm.delta", {"d": "hi"}, ephemeral=True)
    event = await asyncio.wait_for(waiter, 1)
    assert event["seq"] is None
    assert await db.fetch_all("SELECT * FROM events") == []
    await sub.aclose()
