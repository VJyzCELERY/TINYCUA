"""Tests for rewinding a session to before one of the user's messages."""

import asyncio

import pytest

from tinycua.roles import RoleContext
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.conductor import Conductor
from tinycua.runtime.control import SessionControl
from tinycua.runtime.rewind import RewindError
from tinycua.runtime.work import WorkStore
from tinycua.runtime.worker import Workers


class AllowAll:
    """Approvals stand-in whose guard never blocks."""

    def guard(self, session_id, *, sandboxed):
        async def before_tool(ctx, call):
            return None

        return before_tool


@pytest.fixture
def changes(runtime, tmp_path):
    return ChangeLog(runtime["db"], tmp_path / "data" / "blobs")


@pytest.fixture
async def conductor(runtime, tmp_path, changes):
    ctx = RoleContext(
        db=runtime["db"],
        session=runtime["session"],
        data_dir=tmp_path / "data",
        approvals=AllowAll(),
        changes=changes,
    )

    async def contexts(_session_id):
        return ctx

    workers = Workers(runtime["host"], contexts, WorkStore(runtime["db"]))
    return Conductor(runtime["host"], workers, SessionControl(runtime["host"]))


async def _user_seq(host, mid, text):
    rows = await host.db.fetch_all(
        "SELECT seq, content_json FROM messages"
        " WHERE agent_run_id = ? AND role = 'user'",
        (mid,),
    )
    return next(r["seq"] for r in rows if text in r["content_json"])


async def _two_turns(runtime, script, conductor):
    script.queue["main"] = [[{"content": "A"}], [{"content": "B"}]]
    sid = runtime["session"]["id"]
    await conductor.send(sid, "first")
    await conductor.send(sid, "second")
    mid = await conductor.main_id(sid)
    return sid, mid, await _user_seq(runtime["host"], mid, "second")


async def test_rewind_drops_the_message_and_everything_after_it(
    runtime, script, conductor
):
    """Condition: two finished turns; rewind to the second user message.

    Expected: main's history ends with the first reply, a ``session.rewound``
    event is published, and the next send continues from there.
    """
    sid, mid, seq = await _two_turns(runtime, script, conductor)

    await conductor.rewind(sid, seq)

    texts = [m["content"] for m in await runtime["host"].messages(mid)]
    assert texts == ["first", "A"]
    events = await runtime["bus"].replay(sid)
    assert events[-1]["type"] == "session.rewound"
    assert events[-1]["payload"] == {"seq": seq}
    script.turns["main"] = [{"content": "C"}]
    assert await conductor.send(sid, "second, edited") == "C"
    texts = [m["content"] for m in await runtime["host"].messages(mid)]
    assert texts == ["first", "A", "second, edited", "C"]


async def test_rewind_restores_files_and_removes_later_agents(
    runtime, script, conductor, changes, tmp_path
):
    """Condition: after the message, main edited a file and a worker was started.

    Expected: the file is restored, the worker, its events and its work rows
    are gone, and a change made before the message stays.
    """
    host, db = runtime["host"], runtime["db"]
    script.queue["main"] = [[{"content": "A"}]]
    sid = runtime["session"]["id"]
    await conductor.send(sid, "first")
    mid = await conductor.main_id(sid)
    kept = tmp_path / "kept.txt"
    kept.write_text("kept")
    await changes.record(sid, mid, "kept.txt", None, b"kept")
    script.queue["main"] = [[{"content": "B"}]]
    await conductor.send(sid, "second")
    seq = await _user_seq(host, mid, "second")
    target = tmp_path / "notes.txt"
    target.write_text("v1")
    target.write_text("v2")
    await changes.record(sid, mid, "notes.txt", b"v1", b"v2")
    created = tmp_path / "new.txt"
    created.write_text("new")
    wid = await host.create(sid, "information_digester", parent_id=mid)
    await changes.record(sid, wid, "new.txt", None, b"new")
    await db.execute(
        "INSERT INTO tasks(worker_id, title, created_at, updated_at)"
        " VALUES (?, 't', 0, 0)",
        (wid,),
    )

    await conductor.rewind(sid, seq)

    assert target.read_text() == "v1"
    assert not created.exists()
    assert kept.read_text() == "kept"
    assert [r["id"] for r in await host.list(sid)] == [mid]
    assert await db.fetch_all("SELECT id FROM tasks WHERE worker_id = ?", (wid,)) == []
    events = await runtime["bus"].replay(sid)
    assert all(e["agent_run_id"] != wid for e in events)


async def test_rewind_refuses_when_a_file_changed_outside(
    runtime, script, conductor, changes, tmp_path
):
    """Condition: a file main changed after the message was edited by hand since.

    Expected: ``RewindError`` names the file; history and the file are untouched.
    """
    sid, mid, seq = await _two_turns(runtime, script, conductor)
    target = tmp_path / "notes.txt"
    await changes.record(sid, mid, "notes.txt", b"v1", b"v2")
    target.write_text("edited by hand")

    with pytest.raises(RewindError, match=r"notes\.txt"):
        await conductor.rewind(sid, seq)

    assert target.read_text() == "edited by hand"
    texts = [m["content"] for m in await runtime["host"].messages(mid)]
    assert texts == ["first", "A", "second", "B"]


async def test_rewind_refuses_a_message_that_is_not_the_users(
    runtime, script, conductor
):
    """Condition: the seq points at an assistant reply, or at nothing.

    Expected: ``RewindError`` and the history is unchanged.
    """
    sid, mid, seq = await _two_turns(runtime, script, conductor)

    with pytest.raises(RewindError, match="not a message you sent"):
        await conductor.rewind(sid, seq + 1)
    with pytest.raises(RewindError, match="not a message you sent"):
        await conductor.rewind(sid, 999)

    assert len(await runtime["host"].messages(mid)) == 4


async def test_rewind_stops_a_running_turn(runtime, script, conductor):
    """Condition: the main turn answering the message is still streaming.

    Expected: the turn is stopped and its message removed; the session can
    take a new message.
    """
    host = runtime["host"]
    script.queue["main"] = [
        [{"content": "A"}],
        [{"content": "word " * 200, "chunk_delay": 0.02}],
    ]
    sid = runtime["session"]["id"]
    await conductor.send(sid, "first")
    mid = await conductor.main_id(sid)
    turn = asyncio.create_task(conductor.send(sid, "second"))
    while host.live(mid) is None:
        await asyncio.sleep(0.01)
    seq = await _user_seq(host, mid, "second")

    await conductor.rewind(sid, seq)
    await turn

    texts = [m["content"] for m in await host.messages(mid)]
    assert texts == ["first", "A"]
    script.turns["main"] = [{"content": "C"}]
    assert await conductor.send(sid, "again") == "C"
