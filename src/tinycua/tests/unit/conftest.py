import os
import shutil
from pathlib import Path

import pytest

from tinycua.store.db import Database
from tinycua.tools.python import ManagedPython


@pytest.fixture
async def db(tmp_path):
    database = await Database.open(tmp_path / "tinycua.db")
    yield database
    await database.close()


@pytest.fixture
def fake_uv(tmp_path, monkeypatch):
    """Put a fake ``uv`` first on PATH; return a factory taking ``rc``/``delay``.

    ``python install`` sleeps ``delay`` and exits ``rc``; ``python find`` prints
    a real base interpreter; anything else runs the real uv. Calls are logged
    as ``UV_PYTHON_INSTALL_DIR|VIRTUAL_ENV|args``.
    """
    real_uv = shutil.which("uv") or "false"
    target = os.path.realpath(shutil.which("python3") or "")
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    log = tmp_path / "uv.log"

    def make(rc=0, delay=0):
        script = bin_dir / "uv"
        script.write_text(
            "#!/bin/sh\n"
            f'(echo "$UV_PYTHON_INSTALL_DIR|${{VIRTUAL_ENV-}}|$*" >> {log})'
            " 2>/dev/null\n"
            'case "$1 $2" in\n'
            f'  "python install") sleep {delay}; echo boom >&2; exit {rc} ;;\n'
            f'  "python find") echo {target} ;;\n'
            f'  *) exec {real_uv} "$@" ;;\n'
            "esac\n"
        )
        script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
        return log

    make.python = Path(target)
    return make


@pytest.fixture
async def ready_python(tmp_path, fake_uv):
    """A managed Python installed through the fake uv."""
    fake_uv()
    python = ManagedPython(tmp_path / "data")
    assert await python.install()
    return python
