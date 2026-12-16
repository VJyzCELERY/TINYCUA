"""Shared fixtures: a scripted agent factory, an in-process app and a live server."""

import threading

import httpx
import pytest
import uvicorn
from tinycua.tools.browser import ManagedBrowser
from tinycua.tools.python import ManagedPython
from tinycua_sdk.testing import scripted_agent

from tinycua_backend.app import create_app


class Script:
    """Per-role scripted turns shared by all agents a test starts.

    ``queue[role]`` holds one script per start, used before ``turns[role]``.
    """

    def __init__(self):
        self.turns = {}
        self.queue = {}

    def factory(self, spec, model):
        queued = self.queue.get(spec.role)
        return scripted_agent(
            queued.pop(0) if queued else self.turns.get(spec.role, [{"content": "ok"}]),
            name=spec.role,
            instructions=spec.instructions,
            tools=spec.tools,
        )


def call(name, **arguments):
    """Return a scripted turn that calls one tool."""
    return {"content": "", "tool_calls": [{"name": name, "arguments": arguments}]}


PROFILE = {"name": "local", "base_url": "http://127.0.0.1:9/v1", "model": "m"}


@pytest.fixture(autouse=True)
def no_python_install(monkeypatch):
    """Never download TinyCUA's managed Python or browser in API tests."""
    monkeypatch.setattr(ManagedPython, "start", lambda self: None)
    monkeypatch.setattr(ManagedBrowser, "start", lambda self: None)


@pytest.fixture
def script():
    return Script()


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "data"


@pytest.fixture
async def app(data_dir, script, tmp_path):
    app = create_app(data_dir, agent_factory=script.factory, web_dist=tmp_path / "no")
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


@pytest.fixture
async def session(client, tmp_path):
    """A session in ``tmp_path`` with a model profile configured."""
    (await client.post("/api/model-profiles", json=PROFILE)).raise_for_status()
    response = await client.post(
        "/api/sessions", json={"title": "s", "workdir": str(tmp_path)}
    )
    return response.json()


@pytest.fixture
def live_url(data_dir, script, tmp_path):
    """Serve the app with uvicorn on a free loopback port in a thread."""
    app = create_app(data_dir, agent_factory=script.factory, web_dist=tmp_path / "no")
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        threading.Event().wait(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def live_session(url, tmp_path):
    """Create a profile and a session on a live server; return the session."""
    with httpx.Client(base_url=url) as c:
        c.post("/api/model-profiles", json=PROFILE).raise_for_status()
        response = c.post("/api/sessions", json={"workdir": str(tmp_path)})
        response.raise_for_status()
        return response.json()


__all__ = ["PROFILE", "call", "live_session"]
