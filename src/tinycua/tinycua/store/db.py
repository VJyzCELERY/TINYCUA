"""Async SQLite database with numbered SQL migrations.

Example:
    >>> db = await Database.open(Path("tinycua.db"))
    >>> await db.set_setting("max_parallel_llm", 1)
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

import aiosqlite

_SCHEMA_PACKAGE = "tinycua.store.schema"


def _migrations() -> list[tuple[int, str]]:
    files = resources.files(_SCHEMA_PACKAGE).iterdir()
    found = [
        (int(f.name.split("_", 1)[0]), f.read_text())
        for f in files
        if f.name.endswith(".sql")
    ]
    return sorted(found)


class Database:
    """Thin async wrapper over one SQLite connection (WAL, foreign keys on)."""

    def __init__(self, connection: aiosqlite.Connection) -> None:
        self._conn = connection

    @classmethod
    async def open(cls, path: Path) -> Database:
        """Open (creating if needed) and migrate the database at ``path``.

        Args:
            path: Database file path; parent directories are created.

        Returns:
            The migrated database.

        Raises:
            RuntimeError: If the file was written by a newer schema version.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.execute("PRAGMA foreign_keys = ON")
        database = cls(conn)
        try:
            await database._migrate()
        except Exception:
            await conn.close()
            raise
        return database

    async def _migrate(self) -> None:
        current = await self.schema_version()
        migrations = _migrations()
        latest = migrations[-1][0]
        if current > latest:
            msg = f"database schema {current} is newer than this app ({latest})"
            raise RuntimeError(msg)
        for version, sql in migrations:
            if version > current:
                await self._conn.executescript(
                    f"BEGIN;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;"
                )

    async def schema_version(self) -> int:
        """Return the applied migration number (``PRAGMA user_version``)."""
        row = await self.fetch_one("PRAGMA user_version")
        return int(row[0]) if row else 0

    async def close(self) -> None:
        """Close the connection."""
        await self._conn.close()

    async def execute(self, sql: str, params: tuple | dict = ()) -> int:
        """Run one statement and commit.

        Args:
            sql: Parameterized SQL.
            params: Bound parameters.

        Returns:
            ``lastrowid`` of the statement.
        """
        cursor = await self._conn.execute(sql, params)
        await self._conn.commit()
        return cursor.lastrowid or 0

    async def fetch_all(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        """Return all rows as dicts."""
        async with self._conn.execute(sql, params) as cursor:
            return [dict(row) for row in await cursor.fetchall()]

    async def fetch_one(self, sql: str, params: tuple | dict = ()) -> Any:
        """Return the first row (as ``aiosqlite.Row``) or ``None``."""
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def set_setting(self, key: str, value: Any) -> None:
        """Store a JSON-serializable setting."""
        await self.execute(
            "INSERT INTO settings(key, value_json) VALUES (?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
            (key, json.dumps(value)),
        )

    async def get_setting(self, key: str, default: Any = None) -> Any:
        """Read a setting, returning ``default`` when unset."""
        row = await self.fetch_one(
            "SELECT value_json FROM settings WHERE key = ?", (key,)
        )
        return default if row is None else json.loads(row[0])
