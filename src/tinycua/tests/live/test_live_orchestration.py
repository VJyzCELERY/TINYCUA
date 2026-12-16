"""Live smoke: main agent, worker and subagents wired to a real model."""

import asyncio

import pytest

from tinycua.roles import RoleContext
from tinycua.runtime.agents import AgentHost
from tinycua.runtime.approvals import Approvals
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.conductor import Conductor
from tinycua.runtime.control import SessionControl
from tinycua.runtime.events import EventBus
from tinycua.runtime.gate import LLMGate
from tinycua.runtime.sessions import Sessions
from tinycua.runtime.work import WorkStore
from tinycua.runtime.worker import Workers
from tinycua.store.db import Database
from tinycua.tools.shell import probe_sandbox

WORKER_TIMEOUT = 900


@pytest.fixture
async def live_runtime(tmp_path, live_model):
    db = await Database.open(tmp_path / "tinycua.db")
    data = tmp_path / "data"
    workdir = tmp_path / "work"
    workdir.mkdir()
    session = await Sessions(db, data).create(
        title="live", workdir=str(workdir), approval_mode="yolo"
    )

    async def resolve(_session_id):
        return live_model

    host = AgentHost(db, EventBus(db), LLMGate(1), resolve)
    ctx = RoleContext(
        db=db,
        session=session,
        data_dir=data,
        approvals=Approvals(db, host),
        changes=ChangeLog(db, data / "blobs"),
        sandbox_unavailable=await probe_sandbox(tmp_path / "probe"),
    )

    async def contexts(_session_id):
        return ctx

    workers = Workers(host, contexts, WorkStore(db))
    yield {
        "conductor": Conductor(host, workers, SessionControl(host)),
        "host": host,
        "session": session,
        "workdir": workdir,
    }
    await db.close()


async def _tree(host, session_id):
    rows = await host.list(session_id)
    return [(r["role"], r["status"]) for r in rows]


@pytest.mark.live_llm
async def test_live_greeting_is_answered_directly(live_runtime):
    """Condition: the user greets. Expected: a reply and no worker started."""
    conductor, sid = live_runtime["conductor"], live_runtime["session"]["id"]

    reply = await conductor.send(sid, "Hi! How are you?")
    await conductor.drain()

    tree = await _tree(live_runtime["host"], sid)
    assert reply, tree
    assert [role for role, _ in tree] == ["main"], tree


@pytest.mark.live_llm
async def test_live_file_request_runs_through_worker(live_runtime):
    """Condition: the user asks for a file in the session dir.

    Expected: main starts a worker, a Task Executor runs, and the file exists.
    """
    conductor, sid = live_runtime["conductor"], live_runtime["session"]["id"]

    await conductor.send(
        sid, "Create a file named hello.txt containing exactly: Hello, world"
    )
    await asyncio.wait_for(conductor.drain(), WORKER_TIMEOUT)

    tree = await _tree(live_runtime["host"], sid)
    roles = [role for role, _ in tree]
    assert "information_digester" in roles, tree
    assert "task_executor" in roles, tree
    assert (live_runtime["workdir"] / "hello.txt").is_file(), tree
