import pytest
from tinycua_sdk import LanguageModel
from tinycua_sdk.testing import ScriptedLLMClient, scripted_agent

from tinycua.runtime.agents import AgentHost
from tinycua.runtime.events import EventBus
from tinycua.runtime.gate import LLMGate
from tinycua.runtime.sessions import Sessions
from tinycua.tools.browser import ManagedBrowser
from tinycua.tools.python import ManagedPython


class Script:
    """Per-role scripted turns shared by all agents a test starts.

    ``queue[role]`` holds one script per start, used before ``turns[role]``.
    """

    def __init__(self):
        self.turns = {}
        self.queue = {}
        self.clients = []
        self.roles = []
        self.client_type = ScriptedLLMClient

    def factory(self, spec, model):
        queued = self.queue.get(spec.role)
        agent = scripted_agent(
            queued.pop(0) if queued else self.turns.get(spec.role, [{"content": "ok"}]),
            name=spec.role,
            instructions=spec.instructions,
            tools=spec.tools,
        )
        if self.client_type is not ScriptedLLMClient:
            agent._llm_client = self.client_type(agent._llm_client._turns)
        self.clients.append(agent._llm_client)
        self.roles.append(spec.role)
        return agent

    def llm_turns(self, role):
        """LLM calls made by each start of ``role``, in start order."""
        return [
            len(c.calls)
            for c, r in zip(self.clients, self.roles, strict=True)
            if r == role
        ]


@pytest.fixture(autouse=True)
def no_python_install(monkeypatch):
    """Never download TinyCUA's managed Python or browser in runtime tests."""
    monkeypatch.setattr(ManagedPython, "start", lambda self: None)
    monkeypatch.setattr(ManagedBrowser, "start", lambda self: None)


@pytest.fixture
def script():
    return Script()


@pytest.fixture
async def runtime(db, tmp_path, script):
    bus = EventBus(db)
    sessions = Sessions(db, tmp_path / "data")

    async def resolve(_session_id):
        return LanguageModel(provider="openai-chat-completions", model_name="fake")

    host = AgentHost(db, bus, LLMGate(1), resolve, script.factory)
    session = await sessions.create(title="t", workdir=str(tmp_path))
    return {
        "db": db,
        "bus": bus,
        "sessions": sessions,
        "host": host,
        "session": session,
    }


__all__ = ["ScriptedLLMClient"]
