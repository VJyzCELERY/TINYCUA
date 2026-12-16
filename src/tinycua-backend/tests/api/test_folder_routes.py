"""Folder listing route for the web UI's folder picker (tinycua_backend/app.py)."""

import os
from pathlib import Path

import pytest


@pytest.fixture
def tree(tmp_path):
    """A folder with visible, hidden and nested sub-folders and a file."""
    root = tmp_path / "root"
    for name in ("beta", "Alpha", ".hidden", "beta/inner"):
        (root / name).mkdir(parents=True)
    (root / "notes.txt").write_text("x")
    return root


async def test_folders_lists_visible_subfolders_sorted(client, tree):
    """Condition: a folder with sub-folders, a hidden folder and a file.

    Expected: only visible sub-folders, sorted case-insensitively, each with its
    full path; the parent, writability and no truncation are reported.
    """
    response = await client.get("/api/folders", params={"path": str(tree)})

    assert response.status_code == 200
    root = str(tree.resolve())
    body = response.json()
    for folder in body["folders"]:
        assert isinstance(folder.pop("modified"), float)
    assert body == {
        "path": root,
        "parent": str(tree.resolve().parent),
        "writable": True,
        "folders": [
            {"name": "Alpha", "path": str(Path(root) / "Alpha"), "writable": True},
            {"name": "beta", "path": str(Path(root) / "beta"), "writable": True},
        ],
        "truncated": False,
    }


async def test_folders_report_modified_time_and_writability(client, tree):
    """Condition: Alpha has a known modification time and beta is read-only.

    Expected: each folder carries its mtime in epoch seconds and whether the
    server can write to it.
    """
    os.utime(tree / "Alpha", (1_700_000_000, 1_700_000_000))
    (tree / "beta").chmod(0o555)
    try:
        response = await client.get("/api/folders", params={"path": str(tree)})
    finally:
        (tree / "beta").chmod(0o755)

    folders = {f["name"]: f for f in response.json()["folders"]}
    assert folders["Alpha"]["modified"] == 1_700_000_000.0
    assert folders["Alpha"]["writable"] is True
    assert folders["beta"]["writable"] is (os.geteuid() == 0)


async def test_folders_defaults_to_home(client, tree, monkeypatch):
    """Condition: no path, with the home folder pointing at the test tree.

    Expected: the home folder is listed.
    """
    monkeypatch.setenv("HOME", str(tree))

    response = await client.get("/api/folders")

    assert response.json()["path"] == str(tree.resolve())


async def test_folders_root_has_no_parent(client):
    """Condition: the filesystem root.

    Expected: ``parent`` is null.
    """
    response = await client.get("/api/folders", params={"path": "/"})

    assert response.status_code == 200
    assert response.json()["parent"] is None


async def test_folders_caps_long_listings(client, tmp_path):
    """Condition: a folder with 501 sub-folders.

    Expected: the first 500 by name are listed and ``truncated`` is true.
    """
    for i in range(501):
        (tmp_path / "many" / f"d{i:03d}").mkdir(parents=True)

    many = str(tmp_path / "many")
    body = (await client.get("/api/folders", params={"path": many})).json()

    assert len(body["folders"]) == 500
    assert body["folders"][-1]["name"] == "d499"
    assert body["truncated"] is True


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("relative/dir", 422, "invalid_input"),
        ("/bad\x00path", 422, "invalid_input"),
        ("/no/such/folder/xyz", 404, "not_found"),
    ],
)
async def test_folders_rejects_bad_paths(client, path, status, code):
    """Condition: a relative path, a NUL character or a missing folder.

    Expected: the matching status with the contract error body.
    """
    response = await client.get("/api/folders", params={"path": path})

    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_folders_rejects_a_file(client, tree):
    """Condition: the path names a file.

    Expected: 404 ``not_found``.
    """
    file_path = str(tree / "notes.txt")
    response = await client.get("/api/folders", params={"path": file_path})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any folder")
async def test_folders_unreadable_is_forbidden(client, tmp_path):
    """Condition: a folder without read permission.

    Expected: 403 ``forbidden``.
    """
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        response = await client.get("/api/folders", params={"path": str(locked)})
    finally:
        locked.chmod(0o755)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


async def test_create_folder_makes_one_visible_subfolder(client, tree):
    """Condition: a new folder name inside a writable folder.

    Expected: 201 with the new entry, and the folder exists on disk.
    """
    response = await client.post(
        "/api/folders", json={"parent": str(tree), "name": "  New Work  "}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "New Work"
    assert body["path"] == str((tree / "New Work").resolve())
    assert body["writable"] is True
    assert isinstance(body["modified"], float)
    assert (tree / "New Work").is_dir()


async def test_create_folder_refuses_an_existing_name(client, tree):
    """Condition: the name is already taken by a folder or a file.

    Expected: 409 ``conflict`` and nothing on disk changes.
    """
    for name in ("Alpha", "notes.txt"):
        response = await client.post(
            "/api/folders", json={"parent": str(tree), "name": name}
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "conflict"
    assert (tree / "notes.txt").read_text() == "x"


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        ".",
        "..",
        ".hidden2",
        "a/b",
        "../escape",
        "a\\b",
        "bad\x00",
        "x" * 256,
    ],
)
async def test_create_folder_rejects_bad_names(client, tree, name):
    """Condition: empty, dot, hidden, separator, NUL or over-long names.

    Expected: 422 ``invalid_input`` and no new entry anywhere.
    """
    before = sorted(p.name for p in tree.parent.rglob("*"))
    response = await client.post(
        "/api/folders", json={"parent": str(tree), "name": name}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    assert sorted(p.name for p in tree.parent.rglob("*")) == before


@pytest.mark.parametrize(
    ("parent", "status", "code"),
    [
        ("relative/dir", 422, "invalid_input"),
        ("/bad\x00path", 422, "invalid_input"),
        ("/no/such/folder/xyz", 404, "not_found"),
    ],
)
async def test_create_folder_rejects_bad_parents(client, parent, status, code):
    """Condition: a relative parent, a NUL character or a missing parent.

    Expected: the matching status; missing parents are never created.
    """
    response = await client.post("/api/folders", json={"parent": parent, "name": "new"})

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert not Path("/no/such/folder/xyz").exists()


async def test_create_folder_in_a_file_is_not_found(client, tree):
    """Condition: the parent names a file.

    Expected: 404 ``not_found``.
    """
    response = await client.post(
        "/api/folders", json={"parent": str(tree / "notes.txt"), "name": "new"}
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write any folder")
async def test_create_folder_in_a_read_only_folder_is_forbidden(client, tmp_path):
    """Condition: the parent folder has no write permission.

    Expected: 403 ``forbidden`` and no folder is made.
    """
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        response = await client.post(
            "/api/folders", json={"parent": str(locked), "name": "new"}
        )
        made = (locked / "new").exists()
    finally:
        locked.chmod(0o755)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert not made
