import pytest

from tinycua.runtime.changes import ChangeError, ChangeLog
from tinycua.tools.workspace import Workspace


@pytest.fixture
def log(runtime, tmp_path):
    return ChangeLog(runtime["db"], tmp_path / "blobs")


async def test_workspace_write_recorded_and_reverted(runtime, log, tmp_path):
    """Condition: hooked write then revert. Expected: diff stored, file restored."""
    sid = runtime["session"]["id"]
    root = tmp_path / "w"
    root.mkdir()
    (root / "a.txt").write_text("one\n")
    ws = Workspace(root, on_change=log.hook(sid, None))
    ws.read_bytes("a.txt")
    await ws.write_bytes("a.txt", b"two\n")
    change = (await log.list(sid))[0]
    assert "-one" in change["diff"]
    assert "+two" in change["diff"]
    await log.revert(change["id"], root)
    assert (root / "a.txt").read_text() == "one\n"
    with pytest.raises(ChangeError):
        await log.revert(change["id"], root)


async def test_revert_refuses_when_file_changed_since(runtime, log, tmp_path):
    """Condition: file edited after the change. Expected: ChangeError."""
    sid = runtime["session"]["id"]
    cid = await log.record(sid, None, "b.txt", None, b"x")
    (tmp_path / "b.txt").write_text("later")
    with pytest.raises(ChangeError, match="changed since"):
        await log.revert(cid, tmp_path)


async def test_snapshot_diff_records_created_modified_deleted(runtime, log, tmp_path):
    """Condition: tree mutated between snapshots. Expected: three changes, .git skip."""
    sid = runtime["session"]["id"]
    root = tmp_path / "w"
    (root / ".git").mkdir(parents=True)
    (root / "mod.txt").write_text("a")
    (root / "del.txt").write_text("d")
    before = log.snapshot(root)
    (root / "mod.txt").write_text("b")
    (root / "del.txt").unlink()
    (root / "new.txt").write_text("n")
    (root / ".git" / "HEAD").write_text("ref")
    assert await log.record_snapshot_diff(sid, None, root, before) == 3
    created = next(c for c in await log.list(sid) if c["path"] == "new.txt")
    await log.revert(created["id"], root)
    assert not (root / "new.txt").exists()
