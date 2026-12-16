"""Attachment upload and delete routes (BE-FR-014 to BE-FR-018, BE-FR-029)."""

import pytest

LIMIT = 10 * 1024 * 1024


def _url(session):
    return f"/api/sessions/{session['id']}/attachments"


async def _put(client, session, name, body=b"hello", content_type=None):
    headers = {"Content-Type": content_type} if content_type else {}
    return await client.put(
        _url(session), params={"name": name}, content=body, headers=headers
    )


def _stored(tmp_path):
    folder = tmp_path / ".tinycua" / "attachments"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


async def test_upload_stores_body_under_attachments_folder(client, session, tmp_path):
    """Condition: a small text file is uploaded.

    Expected: 201 with a workdir-relative path; the file holds the body.
    """
    response = await _put(client, session, "notes.md", b"# hi", "text/markdown")

    assert response.status_code == 201
    body = response.json()
    assert body["path"].startswith(".tinycua/attachments/")
    assert body["path"].endswith("-notes.md")
    assert body["name"] == "notes.md"
    assert body["size"] == 4
    assert body["content_type"] == "text/markdown"
    assert body["is_image"] is False
    assert (tmp_path / body["path"]).read_bytes() == b"# hi"


@pytest.mark.parametrize(
    ("name", "is_image"),
    [("shot.png", True), ("a.JPEG", True), ("x.gif", True), ("doc.pdf", False)],
)
async def test_upload_flags_images_by_extension(client, session, name, is_image):
    """Condition: files with image and non-image extensions.

    Expected: ``is_image`` follows the extension only.
    """
    response = await _put(client, session, name)

    assert response.json()["is_image"] is is_image


async def test_upload_same_name_twice_gives_distinct_files(client, session, tmp_path):
    """Condition: the same name is uploaded twice in a row.

    Expected: two different stored paths, both kept.
    """
    first = (await _put(client, session, "a.txt", b"1")).json()["path"]
    second = (await _put(client, session, "a.txt", b"2")).json()["path"]

    assert first != second
    assert (tmp_path / first).read_bytes() == b"1"
    assert (tmp_path / second).read_bytes() == b"2"


async def test_upload_sanitises_unusual_characters(client, session):
    """Condition: a name with spaces and non-ASCII letters.

    Expected: stored with those characters replaced by ``_``.
    """
    response = await _put(client, session, "my file é.txt")

    assert response.status_code == 201
    assert response.json()["path"].endswith("-my_file__.txt")


@pytest.mark.parametrize(
    "name", ["../evil.txt", "a/b.txt", "a\\b.txt", "..", "...", "bad\x00.txt", "\x07x"]
)
async def test_upload_rejects_unsafe_names(client, session, tmp_path, name):
    """Condition: names with traversal, separators, control characters or only dots.

    Expected: 422 and nothing stored.
    """
    response = await _put(client, session, name)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    assert _stored(tmp_path) == []
    assert not (tmp_path.parent / "evil.txt").exists()


async def test_upload_rejects_empty_body(client, session, tmp_path):
    """Condition: an empty body. Expected: 422 and nothing stored."""
    response = await _put(client, session, "a.txt", b"")

    assert response.status_code == 422
    assert _stored(tmp_path) == []


async def test_upload_over_limit_leaves_no_file(client, session, tmp_path):
    """Condition: a body one byte over 10 MB.

    Expected: 413 too_large and no partial file left.
    """
    response = await _put(client, session, "big.bin", b"x" * (LIMIT + 1))

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"
    assert _stored(tmp_path) == []


async def test_upload_unknown_session_is_404(client):
    """Condition: no such session. Expected: 404 not_found."""
    response = await client.put(
        "/api/sessions/nope/attachments", params={"name": "a.txt"}, content=b"x"
    )

    assert response.status_code == 404


async def test_upload_refuses_symlinked_attachments_folder(client, session, tmp_path):
    """Condition: ``.tinycua/attachments`` is a symlink to a folder outside.

    Expected: 409 workdir_unavailable and nothing written outside.
    """
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (tmp_path / ".tinycua").mkdir()
    (tmp_path / ".tinycua" / "attachments").symlink_to(outside)

    response = await _put(client, session, "a.txt")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "workdir_unavailable"
    assert list(outside.iterdir()) == []


async def test_upload_refuses_file_in_place_of_folder(client, session, tmp_path):
    """Condition: ``.tinycua/attachments`` is a regular file. Expected: 409."""
    (tmp_path / ".tinycua").mkdir()
    (tmp_path / ".tinycua" / "attachments").write_text("x")

    response = await _put(client, session, "a.txt")

    assert response.status_code == 409


async def test_delete_removes_uploaded_file(client, session, tmp_path):
    """Condition: delete a path that upload returned.

    Expected: 204 and the file is gone; a second delete gives 404.
    """
    path = (await _put(client, session, "a.txt")).json()["path"]

    response = await client.delete(_url(session), params={"path": path})
    again = await client.delete(_url(session), params={"path": path})

    assert response.status_code == 204
    assert not (tmp_path / path).exists()
    assert again.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "",
        "notes.txt",
        ".tinycua/attachments/../../notes.txt",
        ".tinycua/attachments/..",
        ".tinycua/attachments/sub/a.txt",
        ".tinycua/attachments\\a.txt",
        "/etc/passwd",
    ],
)
async def test_delete_rejects_paths_outside_folder(client, session, tmp_path, path):
    """Condition: paths that are not exactly one file in the attachments folder.

    Expected: 422 invalid_input and the user's file survives.
    """
    (tmp_path / "notes.txt").write_text("keep")

    response = await client.delete(_url(session), params={"path": path})

    assert response.status_code == 422
    assert (tmp_path / "notes.txt").read_text() == "keep"


async def test_delete_leaves_planted_symlink_and_folder(client, session, tmp_path):
    """Condition: a symlink and a folder sit inside the attachments folder.

    Expected: 422 for both, and both (and the symlink target) remain.
    """
    await _put(client, session, "seed.txt")
    folder = tmp_path / ".tinycua" / "attachments"
    (tmp_path / "notes.txt").write_text("keep")
    (folder / "link.txt").symlink_to(tmp_path / "notes.txt")
    (folder / "dir").mkdir()

    for name in ("link.txt", "dir"):
        response = await client.delete(
            _url(session), params={"path": f".tinycua/attachments/{name}"}
        )
        assert response.status_code == 422

    assert (folder / "link.txt").is_symlink()
    assert (folder / "dir").is_dir()
    assert (tmp_path / "notes.txt").read_text() == "keep"


async def test_delete_refuses_symlinked_folder(client, session, tmp_path):
    """Condition: the attachments folder is a symlink. Expected: 409, target kept."""
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "a.txt").write_text("keep")
    (tmp_path / ".tinycua").mkdir()
    (tmp_path / ".tinycua" / "attachments").symlink_to(outside)

    response = await client.delete(
        _url(session), params={"path": ".tinycua/attachments/a.txt"}
    )

    assert response.status_code == 409
    assert (outside / "a.txt").exists()


async def test_upload_refuses_missing_workdir(client, session, tmp_path):
    """Condition: the session's workdir was removed. Expected: 409, nothing made."""
    workdir = tmp_path / "gone"
    workdir.mkdir()
    created = await client.post(
        "/api/sessions", json={"title": "g", "workdir": str(workdir)}
    )
    workdir.rmdir()

    response = await _put(client, created.json(), "a.txt")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "workdir_unavailable"
    assert not workdir.exists()
