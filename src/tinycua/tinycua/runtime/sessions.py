"""Sessions (each with its own working directory) and model profiles."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from tinycua_sdk import LanguageModel

from tinycua.store.db import Database

_PROFILE_PUBLIC = "id, name, base_url, model, supports_vision, max_context, created_at"


class SessionError(ValueError):
    """Invalid session input or missing configuration (safe to show users)."""


class Sessions:
    """Create, read, update and delete sessions and model profiles."""

    def __init__(self, db: Database, data_dir: Path) -> None:
        self._db = db
        self.data_dir = data_dir

    async def create(
        self,
        *,
        title: str,
        workdir: str | None = None,
        model_profile_id: str | None = None,
        approval_mode: str = "ask",
    ) -> dict[str, Any]:
        """Create a session; without ``workdir`` one is made under the data dir.

        Args:
            title: Display title.
            workdir: Absolute existing directory, or ``None`` for a fresh one.
            model_profile_id: Profile to use; defaults to the first profile.
            approval_mode: ``ask`` or ``yolo``.

        Returns:
            The session row.

        Raises:
            SessionError: On an invalid workdir or approval mode.
        """
        session_id = uuid.uuid4().hex[:12]
        path = self._workdir(workdir, session_id)
        if approval_mode not in ("ask", "yolo"):
            raise SessionError("approval_mode must be 'ask' or 'yolo'")
        if model_profile_id is None:
            row = await self._db.fetch_one(
                "SELECT id FROM model_profiles ORDER BY created_at"
            )
            model_profile_id = row["id"] if row else None
        now = time.time()
        await self._db.execute(
            "INSERT INTO sessions(id, title, workdir, model_profile_id, approval_mode,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, title, str(path), model_profile_id, approval_mode, now, now),
        )
        return await self.get(session_id)

    def _workdir(self, workdir: str | None, session_id: str) -> Path:
        if workdir is None:
            path = self.data_dir / "workspaces" / session_id
            path.mkdir(parents=True, exist_ok=True)
            return path
        path = Path(workdir).expanduser()
        if not path.is_absolute():
            raise SessionError("workdir must be an absolute path")
        if not path.is_dir():
            raise SessionError("workdir must be an existing directory")
        return path.resolve()

    async def get(self, session_id: str) -> dict[str, Any]:
        """Return one session.

        Raises:
            SessionError: If it does not exist.
        """
        row = await self._db.fetch_one(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        )
        if row is None:
            raise SessionError("session not found")
        return dict(row)

    async def list(self) -> list[dict[str, Any]]:
        """Return all sessions, most recently updated first."""
        return await self._db.fetch_all(
            "SELECT * FROM sessions ORDER BY updated_at DESC"
        )

    async def update(self, session_id: str, **fields: Any) -> dict[str, Any]:
        """Update title, model profile or approval mode.

        Raises:
            SessionError: On unknown fields or an invalid approval mode.
        """
        allowed = {"title", "model_profile_id", "approval_mode"}
        if not set(fields) <= allowed:
            raise SessionError(f"cannot update {sorted(set(fields) - allowed)}")
        if fields.get("approval_mode", "ask") not in ("ask", "yolo"):
            raise SessionError("approval_mode must be 'ask' or 'yolo'")
        await self.get(session_id)
        for key, value in fields.items():
            await self._db.execute(
                f"UPDATE sessions SET {key} = ?, updated_at = ? WHERE id = ?",  # noqa: S608
                (value, time.time(), session_id),
            )
        return await self.get(session_id)

    async def delete(self, session_id: str) -> None:
        """Delete a session and everything recorded for it (workdir is kept)."""
        await self._db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    async def touch(self, session_id: str) -> None:
        """Mark a session as recently active."""
        await self._db.execute(
            "UPDATE sessions SET updated_at = ? WHERE id = ?", (time.time(), session_id)
        )

    async def save_profile(
        self,
        *,
        name: str,
        base_url: str,
        model: str,
        api_key: str = "",
        supports_vision: bool = False,
        max_context: int = 131072,
        profile_id: str | None = None,
    ) -> str:
        """Create or replace a model profile (OpenAI-compatible endpoint).

        Returns:
            The profile id.
        """
        profile_id = profile_id or uuid.uuid4().hex[:12]
        await self._db.execute(
            "INSERT INTO model_profiles(id, name, base_url, api_key, model,"
            " supports_vision, max_context, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET name=excluded.name,"
            " base_url=excluded.base_url,"
            " api_key=CASE WHEN excluded.api_key = '' THEN model_profiles.api_key"
            " ELSE excluded.api_key END, model=excluded.model,"
            " supports_vision=excluded.supports_vision,"
            " max_context=excluded.max_context",
            (
                profile_id,
                name,
                base_url,
                api_key,
                model,
                int(supports_vision),
                max_context,
                time.time(),
            ),
        )
        return profile_id

    async def list_profiles(self) -> list[dict[str, Any]]:
        """Return profiles without their API keys."""
        return await self._db.fetch_all(
            f"SELECT {_PROFILE_PUBLIC} FROM model_profiles ORDER BY created_at"  # noqa: S608
        )

    async def delete_profile(self, profile_id: str) -> None:
        """Delete a profile; sessions using it fall back to none."""
        await self._db.execute("DELETE FROM model_profiles WHERE id = ?", (profile_id,))

    async def profile_for(self, session_id: str) -> dict[str, Any]:
        """Return the full profile row (including key) used by a session.

        Raises:
            SessionError: If the session has no usable profile.
        """
        row = await self._db.fetch_one(
            "SELECT p.* FROM sessions s JOIN model_profiles p"
            " ON p.id = s.model_profile_id WHERE s.id = ?",
            (session_id,),
        )
        if row is None:
            raise SessionError("no model profile configured; add one in Settings")
        return dict(row)

    async def resolve_model(self, session_id: str) -> LanguageModel:
        """Build the SDK ``LanguageModel`` for a session's profile."""
        profile = await self.profile_for(session_id)
        return LanguageModel(
            provider="openai-chat-completions",
            model_name=profile["model"],
            base_url=profile["base_url"],
            api_key=profile["api_key"] or "none",
            max_context=profile["max_context"],
        )
