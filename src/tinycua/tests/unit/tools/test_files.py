"""Tests for the file tools in tinycua/tools/files.py."""

import asyncio

import pytest
from tinycua_sdk.models.attachment import ContentPart, FileAttachment

from tinycua.tools.files import file_tools
from tinycua.tools.workspace import Workspace


@pytest.fixture
def ws(tmp_path):
    """Return a workspace with a three-line text file."""
    root = tmp_path / "w"
    root.mkdir()
    (root / "notes.txt").write_text("line one\nline two\nline three\n")
    return Workspace(root)


async def _invoke(ws: Workspace, name: str, **kwargs):
    """Invoke the named tool, awaiting the result when it is a coroutine."""
    tool = next(t for t in file_tools(ws) if t.name == name)
    result = tool.invoke(**kwargs)
    return result if not asyncio.iscoroutine(result) else await result


async def test_tools_expose_all_six_tools(ws):
    """Condition: file_tools over a workspace. Expected: six tools by name."""
    names = sorted(t.name for t in file_tools(ws))
    assert names == ["edit", "find", "grep", "ls", "read", "write"]


async def test_read_with_offset_limit_and_hint(ws):
    """Condition: read offset=2, limit=1 of a 3-line file.
    Expected: one line plus hint."""
    result = await _invoke(ws, "read", path="notes.txt", offset=2, limit=1)
    assert result == "2\tline two\n[... 1 more lines; use offset=3]"


async def test_read_default_offset_and_limit(ws):
    """Condition: read with defaults. Expected: all lines, no hint."""
    result = await _invoke(ws, "read", path="notes.txt")
    assert result == "1\tline one\n2\tline two\n3\tline three"


async def test_read_missing_file_returns_error(ws):
    """Condition: read a missing file. Expected: error dict with workspace message."""
    result = await _invoke(ws, "read", path="nope.txt")
    assert result == {"error": "file not found: nope.txt"}


async def test_read_image_returns_content_parts(ws):
    """Condition: read a small PNG. Expected: text part plus file attachment part."""
    (ws.root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)
    result = await _invoke(ws, "read", path="logo.png")
    assert result["content"][0] == ContentPart(type="text", text="Image logo.png")
    part = result["content"][1]
    assert part.type == "file"
    assert isinstance(part.file, FileAttachment)
    assert part.file.mime_type == "image/png"
    assert part.file.filename == "logo.png"
    assert part.file.data is not None


async def test_read_binary_file_returns_error(ws):
    """Condition: read a file with a NUL byte in the first 8 KB.
    Expected: binary error."""
    (ws.root / "data.bin").write_bytes(b"abc\x00def")
    result = await _invoke(ws, "read", path="data.bin")
    assert result == {"error": "binary file"}


async def test_write_creates_new_file(ws):
    """Condition: write a new file.
    Expected: created=True, diff present, bytes stored."""
    result = await _invoke(ws, "write", path="new.txt", content="hello\n")
    assert result["path"] == "new.txt"
    assert result["created"] is True
    assert result.get("error") is None
    assert result["diff"]
    assert "sandbox" not in result
    assert ws.read_bytes("new.txt") == b"hello\n"


async def test_write_replace_requires_prior_read(ws):
    """Condition: write an unread existing file.
    Expected: error, then success after read."""
    result = await _invoke(ws, "write", path="notes.txt", content="x\n")
    assert "read notes.txt first" in result["error"]
    ws.read_bytes("notes.txt")
    result = await _invoke(ws, "write", path="notes.txt", content="x\n")
    assert result["created"] is False
    assert result.get("error") is None
    assert ws.read_bytes("notes.txt") == b"x\n"


async def test_edit_exact_match(ws):
    """Condition: edit with an exact single-line match.
    Expected: replaced, diff returned."""
    result = await _invoke(
        ws, "edit", path="notes.txt", old_text="line two", new_text="LINE TWO"
    )
    assert result["path"] == "notes.txt"
    assert result["replacements"] == 1
    assert result.get("error") is None
    assert result["diff"]
    assert ws.read_bytes("notes.txt") == b"line one\nLINE TWO\nline three\n"


async def test_edit_whitespace_tolerant(ws):
    """Condition: edit with different indentation.
    Expected: match via stripped lines."""
    result = await _invoke(
        ws, "edit", path="notes.txt", old_text="  line two", new_text="line two!"
    )
    assert result["replacements"] == 1
    assert result.get("error") is None
    assert ws.read_bytes("notes.txt") == b"line one\nline two!\nline three\n"


async def test_edit_not_found(ws):
    """Condition: edit with text absent from the file.
    Expected: 'old_text not found'."""
    result = await _invoke(
        ws, "edit", path="notes.txt", old_text="nope", new_text="yep"
    )
    assert result["error"] == "old_text not found"
    assert result["replacements"] == 0


async def test_edit_multiple_matches(ws):
    """Condition: edit with two matches and replace_all off.
    Expected: count listed in error."""
    (ws.root / "dup.txt").write_text("a\na\n")
    result = await _invoke(ws, "edit", path="dup.txt", old_text="a", new_text="b")
    assert result["error"] is not None
    assert "2" in result["error"]
    assert result["replacements"] == 0
    result = await _invoke(
        ws, "edit", path="dup.txt", old_text="a", new_text="b", replace_all=True
    )
    assert result["replacements"] == 2
    assert result.get("error") is None
    assert ws.read_bytes("dup.txt") == b"b\nb\n"


async def test_ls_lists_entries(ws):
    """Condition: ls the workspace root. Expected: one entry per line, dirs get '/'."""
    (ws.root / "src").mkdir()
    (ws.root / "src" / "a.py").write_text("a")
    result = await _invoke(ws, "ls", path=".")
    assert result.split("\n") == ["notes.txt", "src/"]


async def test_ls_missing_dir_returns_error(ws):
    """Condition: ls a missing directory. Expected: error dict."""
    result = await _invoke(ws, "ls", path="nope")
    assert result == {"error": "not a directory: nope"}


async def test_find_by_glob(ws):
    """Condition: find '*.py'. Expected: matching relative paths, skip dirs ignored."""
    (ws.root / "src").mkdir()
    (ws.root / "src" / "a.py").write_text("a")
    (ws.root / "src" / "b.txt").write_text("b")
    (ws.root / ".git").mkdir()
    (ws.root / ".git" / "a.py").write_text("g")
    result = await _invoke(ws, "find", pattern="*.py", path=".")
    assert result.split("\n") == ["src/a.py"]


async def test_grep_matches_with_line_numbers(ws):
    """Condition: grep 'line' across the workspace.
    Expected: rel:lineno:line per match."""
    result = await _invoke(ws, "grep", pattern="line", path=".")
    assert result.split("\n") == [
        "notes.txt:1:line one",
        "notes.txt:2:line two",
        "notes.txt:3:line three",
    ]


async def test_grep_ignore_case_and_glob(ws):
    """Condition: grep 'LINE' with ignore_case and a *.txt glob.
    Expected: same matches."""
    (ws.root / "other.py").write_text("line one\n")
    result = await _invoke(
        ws, "grep", pattern="line", path=".", glob="*.txt", ignore_case=True
    )
    assert result.split("\n") == [
        "notes.txt:1:line one",
        "notes.txt:2:line two",
        "notes.txt:3:line three",
    ]


async def test_grep_skips_binary_and_large_files(ws):
    """Condition: grep with a binary and a > 2 MB file present.
    Expected: they are skipped."""
    (ws.root / "data.bin").write_bytes(b"\x00" * 1000)
    (ws.root / "big.txt").write_text("line one\n" * 300_000)
    result = await _invoke(ws, "grep", pattern="line", path=".")
    assert result.split("\n") == [
        "notes.txt:1:line one",
        "notes.txt:2:line two",
        "notes.txt:3:line three",
    ]


async def test_grep_invalid_regex(ws):
    """Condition: grep with an invalid regex. Expected: error dict."""
    result = await _invoke(ws, "grep", pattern="[", path=".")
    assert isinstance(result, dict)
    assert "invalid regex" in result["error"]


async def test_grep_no_matches(ws):
    """Condition: grep a pattern absent from all files. Expected: 'no matches'."""
    result = await _invoke(ws, "grep", pattern="zulu", path=".")
    assert result == "no matches"


async def test_sandboxed_write_keeps_root_untouched(tmp_path):
    """Condition: write through a sandboxed workspace.
    Expected: root unchanged, upper holds it, and write and edit results say
    that only a private copy changed."""
    root = tmp_path / "w"
    root.mkdir()
    (root / "notes.txt").write_text("orig\n")
    upper = tmp_path / "upper"
    ws = Workspace(root, upper=upper)
    ws.read_bytes("notes.txt")
    result = await _invoke(ws, "write", path="notes.txt", content="new\n")
    assert result.get("error") is None
    assert result["created"] is False
    assert "user's files did not change" in result["sandbox"]
    assert (root / "notes.txt").read_text() == "orig\n"
    assert ws.read_bytes("notes.txt") == b"new\n"
    edited = await _invoke(ws, "edit", path="notes.txt", old_text="new", new_text="x")
    assert "user's files did not change" in edited["sandbox"]


async def test_sandboxed_read_sees_root_and_upper(ws, tmp_path):
    """Condition: read in a sandboxed workspace.
    Expected: no root write needed for read."""
    upper = tmp_path / "upper"
    ws2 = Workspace(ws.root, upper=upper)
    result = await _invoke(ws2, "read", path="notes.txt")
    assert result == "1\tline one\n2\tline two\n3\tline three"
    assert (ws.root / "notes.txt").read_text() == "line one\nline two\nline three\n"


async def test_write_new_file_in_sandbox_does_not_touch_root(tmp_path):
    """Condition: create a new file in a sandboxed workspace.
    Expected: only upper changes."""
    root = tmp_path / "w"
    root.mkdir()
    upper = tmp_path / "upper"
    ws = Workspace(root, upper=upper)
    result = await _invoke(ws, "write", path="made.txt", content="m\n")
    assert result["created"] is True
    assert result.get("error") is None
    assert not (root / "made.txt").exists()
    assert ws.read_bytes("made.txt") == b"m\n"


async def test_read_error_message_matches_workspace_error(ws):
    """Condition: path leaves the workspace.
    Expected: WorkspaceError message surfaced."""
    result = await _invoke(ws, "read", path="../x")
    assert result == {"error": "path is outside the workspace: ../x"}


async def test_write_refuses_file_changed_since_read(ws):
    """Condition: agent reads, someone else changes the file, agent writes.
    Expected: refused; the other change survives."""
    await _invoke(ws, "read", path="notes.txt")
    (ws.root / "notes.txt").write_text("changed by user\n")
    result = await _invoke(ws, "write", path="notes.txt", content="agent\n")
    assert "read notes.txt first" in result["error"]
    assert (ws.root / "notes.txt").read_text() == "changed by user\n"


async def test_grep_does_not_count_as_reading(ws):
    """Condition: grep touches a file, then write without read. Expected: refused."""
    assert "notes.txt:1:" in await _invoke(ws, "grep", pattern="one")
    result = await _invoke(ws, "write", path="notes.txt", content="x\n")
    assert "read notes.txt first" in result["error"]


async def test_write_outside_workspace_returns_error(ws):
    """Condition: path escapes the workspace. Expected: error dict, no raise."""
    result = await _invoke(ws, "write", path="../escape.txt", content="x")
    assert "outside the workspace" in result["error"]


async def test_read_empty_file_returns_empty_text(ws):
    """Condition: empty file. Expected: empty string, not an error."""
    (ws.root / "empty.txt").write_text("")
    assert await _invoke(ws, "read", path="empty.txt") == ""


async def test_edit_rejects_empty_old_text(ws):
    """Condition: old_text is empty. Expected: error; file unchanged."""
    result = await _invoke(ws, "edit", path="notes.txt", old_text="", new_text="x")
    assert "old_text must not be empty" in result["error"]
    assert (ws.root / "notes.txt").read_text().startswith("line one")


@pytest.mark.parametrize("name", ["shot.v2.png", "SHOT.PNG"])
async def test_read_detects_images_by_last_suffix_any_case(ws, name):
    """Condition: multi-dot or upper-case image name. Expected: image content."""
    (ws.root / name).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    result = await _invoke(ws, "read", path=name)
    assert result["content"][1].type == "file"
