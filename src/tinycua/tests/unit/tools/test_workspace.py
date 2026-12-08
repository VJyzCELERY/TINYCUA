import os

import pytest

from tinycua.tools.workspace import Workspace, WorkspaceError


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "w"
    (r / "src").mkdir(parents=True)
    (r / "src" / "a.py").write_text("a")
    return r


@pytest.mark.parametrize("bad", ["../x", "/etc/passwd", "src/../../x"])
def test_rel_rejects_paths_outside(root, bad):
    """Condition: escaping path. Expected: WorkspaceError."""
    with pytest.raises(WorkspaceError):
        Workspace(root).rel(bad)


def test_rel_rejects_symlink_escape(root, tmp_path):
    """Condition: symlink inside pointing outside. Expected: WorkspaceError."""
    (root / "link").symlink_to(tmp_path)
    with pytest.raises(WorkspaceError):
        Workspace(root).rel("link/x")


def test_rel_accepts_absolute_inside(root):
    """Condition: absolute path inside root. Expected: relative form."""
    assert Workspace(root).rel(str(root / "src/a.py")) == "src/a.py"


async def test_write_existing_requires_fresh_read(root):
    """Condition: write unread, then read, then external change. Expected: rules hold."""
    ws = Workspace(root)
    with pytest.raises(WorkspaceError, match="read"):
        await ws.write_bytes("src/a.py", b"b")
    ws.read_bytes("src/a.py")
    (root / "src/a.py").write_text("changed")
    with pytest.raises(WorkspaceError, match="changed"):
        await ws.write_bytes("src/a.py", b"b")
    ws.read_bytes("src/a.py")
    await ws.write_bytes("src/a.py", b"b")
    assert (root / "src/a.py").read_text() == "b"


async def test_write_new_file_needs_parent_and_reports_change(root):
    """Condition: new files. Expected: missing parent refused; hook sees before=None."""
    seen = []

    async def hook(rel, before, after):
        seen.append((rel, before, after))

    ws = Workspace(root, on_change=hook)
    with pytest.raises(WorkspaceError, match="parent"):
        await ws.write_bytes("nope/x.txt", b"x")
    await ws.write_bytes("src/b.py", b"x", create_only=True)
    assert seen == [("src/b.py", None, b"x")]


async def test_sandbox_writes_to_upper_and_merges_view(root, tmp_path):
    """Condition: sandboxed write and whiteout. Expected: root untouched, view merged."""
    upper = tmp_path / "upper"
    ws = Workspace(root, upper=upper)
    ws.read_bytes("src/a.py")
    await ws.write_bytes("src/a.py", b"sandboxed")
    await ws.write_bytes("src/new.py", b"n")
    assert (root / "src/a.py").read_text() == "a"
    assert ws.read_bytes("src/a.py") == b"sandboxed"
    assert sorted(ws.walk()) == ["src/a.py", "src/new.py"]
    (root / "src" / "gone.py").write_text("g")
    os.mknod(
        upper / "src" / "gone.py", 0o600 | 0o020000, 0
    ) if os.geteuid() == 0 else None
    assert ws.sandbox_changes()["changed"] == ["src/a.py", "src/new.py"]
