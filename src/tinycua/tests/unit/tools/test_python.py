"""Tests for TinyCUA's managed agent Python (tinycua/tools/python.py)."""

import logging
import shutil

import pytest

from tinycua.tools.python import ManagedPython
from tinycua.tools.shell import bash_tool, run_command
from tinycua.tools.workspace import Workspace

needs_bwrap = pytest.mark.skipif(
    shutil.which("bwrap") is None, reason="bubblewrap (bwrap) not installed"
)
BASE = {"PATH": "/srv/venv/bin:/usr/bin", "VIRTUAL_ENV": "/srv/venv", "HOME": "/h"}


def test_env_puts_managed_python_first(ready_python):
    """Condition: managed Python ready; base env from a server running in a venv.

    Expected: shim dir first on PATH, the server venv gone, Python/uv/pip vars
    set, and a uv cache in the private sandbox /tmp or under the data dir.
    """
    host = ready_python.env(BASE, sandboxed=False)
    sandboxed = ready_python.env(BASE, sandboxed=True)

    bin_dir = str(ready_python.bin_dir)
    assert host["PATH"] == f"{bin_dir}:/usr/bin"
    assert "VIRTUAL_ENV" not in host
    assert host["UV_PYTHON"] == f"{bin_dir}/python3"
    assert host["UV_PYTHON_DOWNLOADS"] == "never"
    assert host["PIP_REQUIRE_VIRTUALENV"] == "1"
    assert host["PYTHONNOUSERSITE"] == "1"
    assert host["HOME"] == "/h"
    assert host["UV_CACHE_DIR"].startswith(str(ready_python.root))
    assert sandboxed["UV_CACHE_DIR"].startswith("/tmp/")  # noqa: S108 - sandbox tmpfs


def test_env_falls_back_when_not_installed(tmp_path):
    """Condition: install never ran. Expected: the inherited env, unchanged."""
    assert ManagedPython(tmp_path).env(BASE, sandboxed=True) == BASE


async def test_install_links_managed_interpreter(tmp_path, fake_uv, monkeypatch):
    """Condition: uv installs and finds the interpreter; server runs in a venv.

    Expected: ready; python/python3/pip/pip3/uv shims point at the found
    interpreter and uv; uv ran with the data-dir install dir, no VIRTUAL_ENV.
    """
    monkeypatch.setenv("VIRTUAL_ENV", "/srv/venv")
    log = fake_uv()
    python = ManagedPython(tmp_path)

    assert await python.install() is True

    assert python.status == "ready"
    names = {p.name for p in python.bin_dir.iterdir()}
    assert names == {"python", "python3", "pip", "pip3", "uv"}
    assert (python.bin_dir / "python3").resolve() == fake_uv.python.resolve()
    calls = log.read_text().splitlines()
    assert calls[0] == f"{python.root / 'install'}||python install 3.12 --no-bin"
    assert calls[1].startswith(f"{python.root / 'install'}||python find 3.12")


@pytest.mark.parametrize("broken", ["missing", "fails"])
async def test_install_failure_falls_back_with_warning(
    tmp_path, fake_uv, monkeypatch, caplog, broken
):
    """Condition: uv not on PATH, or ``uv python install`` fails.

    Expected: False, status says why, one WARNING, env falls back.
    """
    if broken == "missing":
        monkeypatch.setenv("PATH", str(tmp_path))
    else:
        fake_uv(rc=1)
    python = ManagedPython(tmp_path)

    with caplog.at_level(logging.WARNING):
        assert await python.install() is False

    assert python.status.startswith("unavailable: ")
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert python.env(BASE, sandboxed=False) == BASE


async def test_command_waits_for_install(tmp_path, fake_uv):
    """Condition: a command runs while the install is still in progress.

    Expected: it waits and runs with the managed interpreter.
    """
    fake_uv(delay=1)
    python = ManagedPython(tmp_path / "data")
    python.start()

    result = await run_command(
        Workspace(tmp_path),
        "python3 -c 'import sys; print(sys.executable)'",
        python=python,
    )

    assert result["output"].strip() == str(python.bin_dir / "python3")
    await python.close()


@needs_bwrap
async def test_sandboxed_command_uses_managed_python(tmp_path, ready_python):
    """Condition: sandboxed ``python3`` and ``uv venv`` with a server-venv PATH.

    Expected: python3 is the shim; uv creates a venv from the managed interpreter
    without network; a bare ``pip install`` is refused.
    """
    root = tmp_path / "w"
    root.mkdir()
    ws = Workspace(root, upper=tmp_path / "sb" / "upper")
    command = (
        "python3 -c 'import sys; print(sys.executable)' && "
        "uv venv -q v && v/bin/python -c 'import sys; print(sys.base_prefix)' && "
        "python3 -m pip install nothing-here; echo pip=$?"
    )

    result = await run_command(ws, command, python=ready_python)

    lines = result["output"].strip().splitlines()
    assert lines[0] == str(ready_python.bin_dir / "python3"), result
    real = ready_python.bin_dir.joinpath("python3").resolve()
    assert real.is_relative_to(lines[1])
    assert "virtualenv" in result["output"]
    assert lines[-1] != "pip=0"


def test_bash_description_says_to_use_a_venv(tmp_path):
    """Condition: the bash tool. Expected: its description has the Python hint."""
    assert "never system-wide" in bash_tool(Workspace(tmp_path)).description
