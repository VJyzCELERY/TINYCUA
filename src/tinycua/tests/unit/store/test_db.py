import pytest

from tinycua.store.db import Database


async def test_open_applies_migrations_once(tmp_path):
    """Condition: open the same file twice. Expected: schema present, version stable."""
    path = tmp_path / "t.db"
    first = await Database.open(path)
    version = await first.schema_version()
    await first.close()
    second = await Database.open(path)
    assert await second.schema_version() == version > 0
    tables = {
        r["name"]
        for r in await second.fetch_all(
            "SELECT name FROM sqlite_master WHERE type IN ('table')"
        )
    }
    assert {"sessions", "agent_runs", "messages", "events", "settings"} <= tables
    await second.close()


async def test_insert_fetch_and_json_roundtrip(db):
    """Condition: write a setting as JSON. Expected: read back the same value."""
    await db.set_setting("max_parallel_llm", 2)
    assert await db.get_setting("max_parallel_llm") == 2
    assert await db.get_setting("missing", "dflt") == "dflt"


async def test_message_text_is_searchable(db):
    """Condition: messages inserted. Expected: FTS search returns matching row only."""
    await db.execute(
        "INSERT INTO sessions(id, title, workdir, approval_mode, created_at,"
        " updated_at) VALUES ('s', 't', '/w', 'ask', 0, 0)"
    )
    await db.execute(
        "INSERT INTO agent_runs(id, session_id, role, status, created_at, updated_at)"
        " VALUES ('a', 's', 'main', 'done', 0, 0)"
    )
    for seq, text in enumerate(["the quick brown fox", "lazy dogs sleep"]):
        await db.execute(
            "INSERT INTO messages(agent_run_id, seq, role, content_json, text,"
            " created_at) VALUES ('a', ?, 'user', '{}', ?, 0)",
            (seq, text),
        )
    rows = await db.fetch_all(
        "SELECT m.seq FROM messages_fts f JOIN messages m ON m.id = f.rowid"
        " WHERE messages_fts MATCH ?",
        ("fox",),
    )
    assert [r["seq"] for r in rows] == [0]


async def test_open_rejects_newer_schema(tmp_path):
    """Condition: DB from a newer app version. Expected: clear error, not silent use."""
    path = tmp_path / "t.db"
    database = await Database.open(path)
    await database.execute("PRAGMA user_version = 999")
    await database.close()
    with pytest.raises(RuntimeError, match="newer"):
        await Database.open(path)


async def test_open_renames_old_role_names(tmp_path):
    """Condition: a version-2 DB holds rows with the old beta role names.

    Expected: reopening renames each role to its canonical name and keeps ids.
    """
    path = tmp_path / "t.db"
    database = await Database.open(path)
    await database.execute(
        "INSERT INTO sessions(id, title, workdir, approval_mode, created_at,"
        " updated_at) VALUES ('s', 't', '/w', 'ask', 0, 0)"
    )
    old = ["main", "digester", "fact_finder", "drafter", "assessor", "executor"]
    old.append("reviewer")
    for role in old:
        await database.execute(
            "INSERT INTO agent_runs(id, session_id, role, status, created_at,"
            " updated_at) VALUES (?, 's', ?, 'done', 0, 0)",
            (f"{role}-1", role),
        )
    await database.execute("ALTER TABLE agent_runs DROP COLUMN task_id")
    await database.execute("ALTER TABLE worker_goals DROP COLUMN summary")
    await database.execute("PRAGMA user_version = 2")
    await database.close()
    migrated = await Database.open(path)
    rows = await migrated.fetch_all("SELECT id, role FROM agent_runs ORDER BY id")
    assert {r["id"]: r["role"] for r in rows} == {
        "main-1": "main",
        "digester-1": "information_digester",
        "fact_finder-1": "fact_finder",
        "drafter-1": "task_analyzer",
        "assessor-1": "task_assessor",
        "executor-1": "task_executor",
        "reviewer-1": "result_reviewer",
    }
    await migrated.close()


async def test_open_adds_task_id_to_existing_agent_runs(tmp_path):
    """Condition: a version-3 DB whose agent_runs has no task_id column.

    Expected: reopening adds a nullable task_id and keeps existing rows.
    """
    path = tmp_path / "t.db"
    database = await Database.open(path)
    await database.execute(
        "INSERT INTO sessions(id, title, workdir, approval_mode, created_at,"
        " updated_at) VALUES ('s', 't', '/w', 'ask', 0, 0)"
    )
    await database.execute(
        "INSERT INTO agent_runs(id, session_id, role, status, created_at,"
        " updated_at) VALUES ('main-1', 's', 'main', 'done', 0, 0)"
    )
    await database.execute("ALTER TABLE agent_runs DROP COLUMN task_id")
    await database.execute("ALTER TABLE worker_goals DROP COLUMN summary")
    await database.execute("PRAGMA user_version = 3")
    await database.close()
    migrated = await Database.open(path)
    rows = await migrated.fetch_all("SELECT id, task_id FROM agent_runs")
    assert rows == [{"id": "main-1", "task_id": None}]
    assert await migrated.schema_version() >= 4
    await migrated.close()


async def test_open_adds_summary_to_existing_worker_goals(tmp_path):
    """Condition: a version-4 DB whose worker_goals has no summary column.

    Expected: reopening adds an empty summary and keeps existing goal rows.
    """
    path = tmp_path / "t.db"
    database = await Database.open(path)
    await database.execute(
        "INSERT INTO worker_goals(worker_id, version, content, created_at)"
        " VALUES ('w1', 1, 'Build X. Check UI.', 0)"
    )
    await database.execute("ALTER TABLE worker_goals DROP COLUMN summary")
    await database.execute("PRAGMA user_version = 4")
    await database.close()
    migrated = await Database.open(path)
    rows = await migrated.fetch_all(
        "SELECT worker_id, content, summary FROM worker_goals"
    )
    assert rows == [{"worker_id": "w1", "content": "Build X. Check UI.", "summary": ""}]
    assert await migrated.schema_version() == 5
    await migrated.close()
