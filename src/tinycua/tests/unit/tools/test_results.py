"""Tests for spilled tool output (tinycua/tools/results.py) and bash spilling."""

import pytest

from tinycua.tools import shell
from tinycua.tools.results import OutputStore, read_output_tool
from tinycua.tools.shell import run_command
from tinycua.tools.workspace import Workspace


async def test_bash_spills_clipped_output_and_pages_it_back(tmp_path, monkeypatch):
    """Condition: command output exceeds MAX_OUTPUT with a store attached.
    Expected: clipped output names a handle; read_output pages the full text."""
    monkeypatch.setattr(shell, "MAX_OUTPUT", 20)
    store = OutputStore(tmp_path / "outputs")
    ws_root = tmp_path / "w"
    ws_root.mkdir()
    result = await run_command(
        Workspace(ws_root), "printf 'x%.0s' $(seq 1 100)", store=store
    )
    handle = result["full_output"]
    assert f"read_output(handle='{handle}')" in result["output"]

    read = read_output_tool(store)
    first = await read.invoke(handle=handle, offset=0, limit=60)
    assert (first["content"], first["next_offset"], first["total_chars"]) == (
        "x" * 60,
        60,
        100,
    )
    last = await read.invoke(handle=handle, offset=60, limit=60)
    assert (len(last["content"]), last["next_offset"]) == (40, None)


async def test_bash_output_under_cap_is_not_spilled(tmp_path):
    """Condition: short output with a store. Expected: no handle, nothing saved."""
    store = OutputStore(tmp_path / "outputs")
    result = await run_command(Workspace(tmp_path), "echo hi", store=store)
    assert result == {"exit_code": 0, "output": "hi\n"}
    assert not (tmp_path / "outputs").exists()


@pytest.mark.parametrize("handle", ["../secret", "out-zz", "out-" + "a" * 31, ""])
async def test_read_output_rejects_unknown_or_malformed_handles(tmp_path, handle):
    """Condition: traversal, bad hex, wrong length, empty handle.
    Expected: error, no file access outside the store."""
    (tmp_path / "secret.txt").write_text("nope")
    store = OutputStore(tmp_path / "outputs")
    result = await read_output_tool(store).invoke(handle=handle)
    assert result == {"error": f"unknown output handle: {handle}"}


async def test_stores_are_isolated_per_agent(tmp_path):
    """Condition: handle saved in agent A's store, read via agent B's store.
    Expected: unknown handle."""
    handle = OutputStore(tmp_path / "a").save("data")
    result = await read_output_tool(OutputStore(tmp_path / "b")).invoke(handle=handle)
    assert "unknown output handle" in result["error"]
