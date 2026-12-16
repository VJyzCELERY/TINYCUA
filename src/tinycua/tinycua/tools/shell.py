"""``bash`` tool: run shell commands in the workspace, sandboxed when needed.

Sandboxed workspaces run under bubblewrap with an overlay mount: the session
directory appears writable, but changes land in the sandbox ``upper`` dir and
the rest of the filesystem (``$HOME`` included) is read-only.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import signal
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from tinycua_sdk import Tool, tool

from tinycua.tools.browser import BROWSER_HINT
from tinycua.tools.python import PYTHON_HINT, ManagedPython
from tinycua.tools.results import OutputStore
from tinycua.tools.workspace import Workspace, remove_tree

MAX_TIMEOUT = 600
PROCESS_HINT = (
    "Start servers and other long-running programs with process_start, "
    "not with `&` or nohup in bash; stop them with process_stop when done."
)
MAX_OUTPUT = 50_000
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_BLOCKED = [
    re.compile(p)
    for p in (
        r"\brm\s+-[a-z]*r[a-z]*f?\s+/(\s|$)",
        r"\bmkfs\b",
        r"\bdd\b.*\bof=/dev/",
        r":\(\)\s*\{\s*:\|:&\s*\};:",
        r"\bsudo\b",
        r"\bshutdown\b",
        r"\breboot\b",
    )
]
# Variables agent commands inherit from the server; everything else (API keys,
# tokens, the server's virtualenv, the user's session bus) is dropped.
_ENV_KEEP = frozenset(
    (
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LANGUAGE",
        "TZ",
        "http_proxy",
        "https_proxy",
        "no_proxy",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    )
)
# Inside the sandbox's private tmpfs: the real $HOME is read-only there.
SANDBOX_HOME = "/tmp/home"  # noqa: S108


def agent_env(*, sandboxed: bool) -> dict[str, str]:
    """Return the environment for agent commands: an allowlist of the server's.

    Keeps :data:`_ENV_KEEP` and ``LC_*``, minus the server's own virtualenv on
    ``PATH``. Sandboxed commands get a writable ``HOME`` (and XDG dirs) in
    their private ``/tmp`` so browsers, npm and pip caches work, and
    ``TINYCUA_SANDBOXED=1`` (the browser shim then skips Chrome's sandbox).

    Args:
        sandboxed: The command runs under bubblewrap.
    """
    env = {k: v for k, v in os.environ.items() if k in _ENV_KEEP or k.startswith("LC_")}
    venv = os.environ.get("VIRTUAL_ENV")
    if venv:
        path = env.get("PATH", "").split(os.pathsep)
        env["PATH"] = os.pathsep.join(p for p in path if p != f"{venv}/bin")
    if sandboxed:
        env.update(
            HOME=SANDBOX_HOME,
            XDG_CACHE_HOME=f"{SANDBOX_HOME}/.cache",
            XDG_CONFIG_HOME=f"{SANDBOX_HOME}/.config",
            XDG_DATA_HOME=f"{SANDBOX_HOME}/.local/share",
            TINYCUA_SANDBOXED="1",
        )
    return env


def sandbox_argv(ws: Workspace, command: str, extra: Sequence[str] = ()) -> list[str]:
    """Build the bubblewrap argv that runs ``command`` over the overlay.

    Args:
        ws: Sandboxed workspace (its ``upper`` receives every write).
        command: Shell command for ``/bin/bash -c``.
        extra: More bwrap mount options, applied after the private ``/tmp``
            (for example the read-only X display socket).

    Raises:
        RuntimeError: If bubblewrap is not installed.
    """
    if shutil.which("bwrap") is None:
        raise RuntimeError("bubblewrap (bwrap) is required for sandboxed commands")
    assert ws.upper is not None  # noqa: S101 - caller checks ws.sandboxed
    work = ws.upper.parent / "work"
    ws.upper.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    root = str(ws.root)
    return [
        "bwrap",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",  # noqa: S108 - private tmpfs inside the sandbox
        "--dir",
        SANDBOX_HOME,
        *extra,
        "--overlay-src",
        root,
        "--overlay",
        str(ws.upper),
        str(work),
        root,
        "--chdir",
        root,
        "--die-with-parent",
        "/bin/bash",
        "-c",
        command,
    ]


def _clip(text: str, store: OutputStore | None) -> dict:
    """Keep head and tail of long output; save the full text when possible."""
    text = _ANSI.sub("", text)
    if len(text) <= MAX_OUTPUT:
        return {"output": text}
    head, tail = text[: MAX_OUTPUT // 2], text[-(MAX_OUTPUT // 2) :]
    omitted = f"{len(text) - MAX_OUTPUT} chars omitted"
    if store is None:
        return {"output": f"{head}\n[... {omitted} ...]\n{tail}"}
    handle = store.save(text)
    hint = f"full output: read_output(handle='{handle}')"
    return {
        "output": f"{head}\n[... {omitted}; {hint} ...]\n{tail}",
        "full_output": handle,
    }


async def run_command(
    ws: Workspace,
    command: str,
    timeout: int = 120,
    store: OutputStore | None = None,
    *,
    python: ManagedPython | None = None,
    env: dict[str, str] | None = None,
) -> dict:
    """Run ``command`` and return its exit code and combined output.

    Args:
        ws: Workspace (sandboxed workspaces run under bubblewrap).
        command: Shell command.
        timeout: Seconds before the process group is killed (max 600).
        store: Where to save the full text when output is clipped.
        python: TinyCUA's interpreter; the command waits for its install and
            runs with it first on ``PATH`` (inherited env when unavailable).
        env: Full environment to use instead (e.g. ``AgentProcesses.env``).

    Returns:
        ``{"exit_code", "output"}``, plus ``timed_out``, ``error``,
        ``full_output`` (a ``read_output`` handle) or ``sandbox`` (a note that
        only the private sandbox copy changed) when relevant.
    """
    if any(p.search(command) for p in _BLOCKED):
        return {"error": "command blocked by safety policy"}
    timeout = max(1, min(int(timeout), MAX_TIMEOUT))
    argv = sandbox_argv(ws, command) if ws.sandboxed else ["/bin/bash", "-c", command]
    if env is None:
        env = {**agent_env(sandboxed=ws.sandboxed), "TERM": "dumb"}
    if python is not None:
        await python.wait()
        env = python.env(env, sandboxed=ws.sandboxed)
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=ws.root,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
        env=env,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError) as exc:
        _kill_group(proc)
        with contextlib.suppress(Exception):
            await proc.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        return {
            "exit_code": None,
            "timed_out": True,
            "output": f"command timed out after {timeout}s",
        }
    clipped = _clip(out.decode(errors="replace"), store)
    return ws.mark({"exit_code": proc.returncode, **clipped})


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


async def probe_sandbox(scratch: Path) -> str | None:
    """Check that sandboxed commands work; return why not, or ``None``.

    Runs one command over a throwaway overlay in ``scratch`` (removed after).
    """
    if shutil.which("bwrap") is None:
        return "bubblewrap (bwrap) is not installed; sandboxed agents are unavailable"
    lower = scratch / "lower"
    lower.mkdir(parents=True, exist_ok=True)
    try:
        ws = Workspace(lower, upper=scratch / "sandbox" / "upper")
        result = await run_command(ws, "echo ok > probe", timeout=30)
        isolated = (scratch / "sandbox" / "upper" / "probe").is_file() and not (
            lower / "probe"
        ).exists()
        if result.get("exit_code") == 0 and isolated:
            return None
        return f"sandbox overlay unavailable: {result.get('output', '').strip()}"
    finally:
        remove_tree(scratch)


def bash_tool(
    ws: Workspace,
    store: OutputStore | None = None,
    python: ManagedPython | None = None,
    env: Callable[[], Awaitable[dict[str, str]]] | None = None,
) -> Tool:
    """Return the ``bash`` tool bound to ``ws``, spilling long output to ``store``.

    Args:
        ws: Workspace the commands run in.
        store: Where clipped output is saved.
        python: TinyCUA's interpreter (used when ``env`` is not given).
        env: Builds each command's environment (e.g. ``AgentProcesses.env``).
    """

    @tool(name="bash")
    async def bash(command: str, timeout: int = 120) -> dict:
        """Run a bash command in the session directory.

        Args:
            command: Command line to run.
            timeout: Seconds before it is killed (max 600).
        """
        if env is not None:
            return await run_command(ws, command, timeout, store, env=await env())
        return await run_command(ws, command, timeout, store, python=python)

    bash.description = f"{bash.description} {PYTHON_HINT} {PROCESS_HINT} {BROWSER_HINT}"
    return bash
