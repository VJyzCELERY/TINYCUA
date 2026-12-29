"""The assembled TinyCUA runtime for one data directory.

``Runtime.open`` wires the store, event bus, LLM gate, agent host (with VCC
compaction), approvals, ask_user questions, change log, virtual displays and
screen frames, workers and the session conductor, and
recovers state left by a previous process. Servers and scripts use it as the
single entry point.

Example:
    >>> rt = await Runtime.open(Path("~/.local/share/tinycua").expanduser())
    >>> session = await rt.sessions.create(title="demo")
    >>> reply = await rt.conductor.send(session["id"], "Hello")
    >>> await rt.close()
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tinycua.cua.display import DisplayManager
from tinycua.cua.frames import FrameStore
from tinycua.roles import RoleContext
from tinycua.runtime.agents import (
    DEFAULT_MAX_ITERATIONS,
    AgentFactory,
    AgentHost,
    default_agent_factory,
)
from tinycua.runtime.approvals import Approvals
from tinycua.runtime.changes import ChangeLog
from tinycua.runtime.compaction import Compactor
from tinycua.runtime.conductor import Conductor
from tinycua.runtime.control import SessionControl
from tinycua.runtime.events import EventBus
from tinycua.runtime.gate import LLMGate
from tinycua.runtime.questions import Questions
from tinycua.runtime.sessions import Sessions
from tinycua.runtime.work import WorkStore
from tinycua.runtime.worker import DEFAULT_MAX_FIX_ROUNDS, Workers
from tinycua.store.db import Database
from tinycua.tools.browser import ManagedBrowser
from tinycua.tools.python import ManagedPython
from tinycua.tools.shell import probe_sandbox

DEFAULT_MAX_CONTEXT = 131072


@dataclass
class Runtime:
    """Every runtime component of one data directory.

    Attributes:
        sandbox_unavailable: Why sandboxed roles cannot run, or ``None``.
        python: TinyCUA's agent interpreter (installing in the background;
            ``python.status`` says whether agents got it).
        browser: TinyCUA's agent Chromium (installing in the background; its
            shims share the Python shim directory).
    """

    data_dir: Path
    db: Database
    bus: EventBus
    gate: LLMGate
    sessions: Sessions
    host: AgentHost
    approvals: Approvals
    questions: Questions
    changes: ChangeLog
    workers: Workers
    control: SessionControl
    conductor: Conductor
    sandbox_unavailable: str | None
    displays: DisplayManager
    frames: FrameStore
    python: ManagedPython
    browser: ManagedBrowser

    @classmethod
    async def open(
        cls, data_dir: Path, *, agent_factory: AgentFactory = default_agent_factory
    ) -> Runtime:
        """Open (creating if needed) the runtime stored in ``data_dir``.

        Agents left active by a previous process become ``interrupted`` (held)
        and pending approvals are denied. The managed agent Python starts
        installing in the background.

        Args:
            data_dir: Directory holding the database, blobs and sandboxes.
            agent_factory: Builds SDK agents (tests pass a scripted one).

        Returns:
            The ready runtime.
        """
        data_dir.mkdir(parents=True, exist_ok=True)
        db = await Database.open(data_dir / "tinycua.db")
        bus = EventBus(db)
        gate = LLMGate(await db.get_setting("max_parallel_llm", 1))
        sessions = Sessions(db, data_dir)
        host = AgentHost(db, bus, gate, sessions.resolve_model, agent_factory)

        def max_context(agent_run_id: str) -> int:
            run = host.live(agent_run_id)
            if run is None:
                return DEFAULT_MAX_CONTEXT
            return run.agent.config.llm_model.max_context

        host.view_builder = Compactor(db, max_context).view
        approvals = Approvals(db, host)
        await host.recover()
        await approvals.recover()
        control = SessionControl(host)
        python = ManagedPython(data_dir)
        python.start()
        browser = ManagedBrowser(data_dir, python.bin_dir)
        browser.start()
        rt = cls(
            data_dir=data_dir,
            db=db,
            bus=bus,
            gate=gate,
            sessions=sessions,
            host=host,
            approvals=approvals,
            questions=Questions(host),
            changes=ChangeLog(db, data_dir / "blobs"),
            workers=None,  # type: ignore[arg-type]
            control=control,
            conductor=None,  # type: ignore[arg-type]
            sandbox_unavailable=await probe_sandbox(data_dir / "probe"),
            displays=DisplayManager(data_dir, python=python),
            frames=FrameStore(data_dir, bus),
            python=python,
            browser=browser,
        )
        rt.workers = Workers(host, rt.context, WorkStore(db))
        rt.conductor = Conductor(host, rt.workers, control, questions=rt.questions)
        await rt.apply_settings()
        return rt

    async def context(self, session_id: str) -> RoleContext:
        """Return the role context (shared tool pieces) of a session."""
        return RoleContext(
            db=self.db,
            session=await self.sessions.get(session_id),
            data_dir=self.data_dir,
            approvals=self.approvals,
            changes=self.changes,
            searxng_url=await self.db.get_setting("searxng_url"),
            allow_private=bool(await self.db.get_setting("allow_private_fetch")),
            sandbox_unavailable=self.sandbox_unavailable,
            displays=self.displays,
            frames=self.frames,
            python=self.python,
            questions=self.questions,
        )

    async def apply_settings(self) -> None:
        """Apply live-updatable settings.

        ``max_parallel_llm`` resizes the LLM gate; ``max_iterations`` (``0`` =
        no limit) caps the LLM turns of agent runs started from now on;
        ``max_fix_rounds`` (``0`` = no limit) caps review fix rounds per task.
        """
        self.gate.set_limit(int(await self.db.get_setting("max_parallel_llm", 1)))
        self.host.max_iterations = int(
            await self.db.get_setting("max_iterations", DEFAULT_MAX_ITERATIONS)
        )
        self.workers.max_fix_rounds = int(
            await self.db.get_setting("max_fix_rounds", DEFAULT_MAX_FIX_ROUNDS)
        )

    async def close(self) -> None:
        """Stop agents' processes, displays and a running install; close the db."""
        await self.host.end_all()
        self.displays.stop_all()
        await self.python.close()
        await self.browser.close()
        await self.db.close()
