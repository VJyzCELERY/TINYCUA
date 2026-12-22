"""FastAPI app: REST + SSE over one TinyCUA runtime, plus the web build.

Example:
    >>> app = create_app(Path("~/.local/share/tinycua").expanduser())
    >>> uvicorn.run(app, host="127.0.0.1", port=48765)
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException
from tinycua.roles import RoleError
from tinycua.runtime import export, retention
from tinycua.runtime.agents import AgentFactory, default_agent_factory
from tinycua.runtime.app import Runtime
from tinycua.runtime.changes import ChangeError
from tinycua.runtime.questions import AnswerError
from tinycua.runtime.rewind import RewindError
from tinycua.runtime.sessions import SessionError
from tinycua.runtime.work import WorkStore

from tinycua_backend.attachments import (
    MAX_BYTES,
    AttachmentError,
    delete_attachment,
    store_attachment,
)
from tinycua_backend.models import (
    DEFAULT_SETTINGS,
    AnswerIn,
    ControlIn,
    DecideIn,
    FolderCreate,
    MessageIn,
    ProfileIn,
    RewindIn,
    SessionCreate,
    SessionPatch,
    SettingsUpdate,
)

logger = logging.getLogger(__name__)

KEEPALIVE_SECONDS = 15.0
RETENTION_SECONDS = 3600.0
_TERMINAL = frozenset({"done", "failed", "cancelled"})
_STOPPED = frozenset({"interrupted", "paused"})
_AGENT_KEYS = (
    "id",
    "parent_id",
    "worker_id",
    "role",
    "status",
    "hold",
    "title",
    "result",
    "error",
    "created_at",
    "ended_at",
    "sandbox_dir",
    "task_id",
)
_CHANGE_KEYS = ("id", "agent_run_id", "path", "diff", "created_at", "reverted_at")
_PROFILES_SQL = (
    "SELECT id, name, base_url, model, supports_vision, max_context, created_at,"
    " api_key != '' AS has_api_key FROM model_profiles"
)


class ApiError(Exception):
    """An error returned to clients as ``{"error": {"code", "message"}}``."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message}}, status_code=status
    )


def _not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def default_data_dir() -> Path:
    """Return ``$TINYCUA_DATA_DIR`` or ``~/.local/share/tinycua``."""
    env = os.environ.get("TINYCUA_DATA_DIR")
    return Path(env) if env else Path.home() / ".local" / "share" / "tinycua"


def default_web_dist() -> Path:
    """Return ``$TINYCUA_WEB_DIST`` or the sibling ``tinycua-web/dist`` build."""
    env = os.environ.get("TINYCUA_WEB_DIST")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "tinycua-web" / "dist"


def _rt(request: Request) -> Runtime:
    return request.app.state.runtime


MAX_FOLDERS = 500


def _is_folder(entry: os.DirEntry[str]) -> bool:
    try:
        return entry.is_dir()
    except OSError:
        return False


def _list_folders(raw: str | None) -> dict[str, Any]:
    """List a folder's visible sub-folders, by name, for the folder picker.

    Raises:
        ApiError: 422 for a relative path or a NUL character, 404 for a missing
            path or a non-folder, 403 for a folder the server cannot read.
    """
    if raw is not None and ("\x00" in raw or not Path(raw).is_absolute()):
        raise ApiError(422, "invalid_input", "path must be an absolute path")
    try:
        folder = (Path(raw) if raw is not None else Path.home()).resolve(strict=True)
        if not folder.is_dir():
            raise _not_found("folder")
        with os.scandir(folder) as entries:
            found = [e for e in entries if not e.name.startswith(".") and _is_folder(e)]
    except PermissionError:
        raise ApiError(403, "forbidden", "cannot read this folder") from None
    except OSError:
        raise _not_found("folder") from None
    found.sort(key=lambda e: e.name.casefold())
    return {
        "path": str(folder),
        "parent": str(folder.parent) if folder.parent != folder else None,
        "writable": os.access(folder, os.W_OK),
        "folders": [_folder_entry(folder, e) for e in found[:MAX_FOLDERS]],
        "truncated": len(found) > MAX_FOLDERS,
    }


MAX_FOLDER_NAME_BYTES = 255


def _folder_name(raw: str) -> str:
    """Return the trimmed name, or raise 422 unless it is one visible folder name."""
    name = raw.strip()
    bad = (
        not name
        or name.startswith(".")
        or any(c in name for c in "/\\")
        or any(ord(c) < 32 or ord(c) == 127 for c in name)
        or len(name.encode()) > MAX_FOLDER_NAME_BYTES
    )
    if bad:
        raise ApiError(
            422,
            "invalid_input",
            "name must be one folder name: not empty, not starting with a dot,"
            " without slashes or control characters, at most 255 bytes",
        )
    return name


def _create_folder(raw_parent: str, raw_name: str) -> dict[str, Any]:
    """Make one new folder inside an existing folder, never its parents.

    Raises:
        ApiError: 422 for a relative parent, a NUL character or a bad name;
            404 for a missing parent or a non-folder; 409 when the name is
            taken; 403 when the server cannot write there.
    """
    if "\x00" in raw_parent or not Path(raw_parent).is_absolute():
        raise ApiError(422, "invalid_input", "parent must be an absolute path")
    name = _folder_name(raw_name)
    try:
        parent = Path(raw_parent).resolve(strict=True)
    except OSError:
        raise _not_found("folder") from None
    if not parent.is_dir():
        raise _not_found("folder")
    path = parent / name
    try:
        path.mkdir()
    except FileExistsError:
        raise ApiError(
            409, "conflict", "a file or folder with this name exists"
        ) from None
    except FileNotFoundError:
        raise _not_found("folder") from None
    except OSError:
        raise ApiError(403, "forbidden", "cannot create a folder here") from None
    logger.info("folder created path=%s", path)
    return {
        "name": name,
        "path": str(path),
        "modified": path.stat().st_mtime,
        "writable": os.access(path, os.W_OK),
    }


def _folder_entry(folder: Path, entry: os.DirEntry[str]) -> dict[str, Any]:
    """One listed sub-folder: name, path, mtime (null if unreadable), writability."""
    path = folder / entry.name
    try:
        modified: float | None = entry.stat().st_mtime
    except OSError:
        modified = None
    return {
        "name": entry.name,
        "path": str(path),
        "modified": modified,
        "writable": os.access(path, os.W_OK),
    }


def _agent_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {**{k: row[k] for k in _AGENT_KEYS}, "hold": bool(row["hold"])}


def _approval(row: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "agent_run_id", "tool_name", "status", "created_at")
    return {**{k: row[k] for k in keys}, "args": json.loads(row["args_json"])}


async def _session(rt: Runtime, session_id: str) -> dict[str, Any]:
    try:
        return await rt.sessions.get(session_id)
    except SessionError:
        raise _not_found("session") from None


async def _agent(rt: Runtime, agent_id: str) -> dict[str, Any]:
    try:
        return await rt.host.get(agent_id)
    except KeyError:
        raise _not_found("agent") from None


async def _profile(rt: Runtime, profile_id: str) -> dict[str, Any]:
    row = await rt.db.fetch_one(f"{_PROFILES_SQL} WHERE id = ?", (profile_id,))
    if row is None:
        raise _not_found("model profile")
    return _profile_out(dict(row))


def _profile_out(row: dict[str, Any]) -> dict[str, Any]:
    flags = ("supports_vision", "has_api_key")
    return {**row, **{k: bool(row[k]) for k in flags}}


async def _check_profile_ref(rt: Runtime, profile_id: str | None) -> None:
    if profile_id is not None:
        row = await rt.db.fetch_one(
            "SELECT id FROM model_profiles WHERE id = ?", (profile_id,)
        )
        if row is None:
            raise ApiError(422, "invalid_input", "unknown model profile")


async def _set_approval_mode(rt: Runtime, mode: str) -> None:
    """Store the one global approval mode and apply it to every session."""
    await rt.db.set_setting("default_approval_mode", mode)
    await rt.db.execute("UPDATE sessions SET approval_mode = ?", (mode,))


async def _settings(rt: Runtime) -> dict[str, Any]:
    return {k: await rt.db.get_setting(k, v) for k, v in DEFAULT_SETTINGS.items()}


# --- settings and model profiles -------------------------------------------

config = APIRouter(prefix="/api")

CONTAINER_WORKSPACE = "/workspace"


def _workspace_mount() -> dict[str, str] | None:
    """Return the host folder Docker mounts as the workspace, if one is set.

    ``$TINYCUA_HOST_WORKSPACE`` is set by compose; an empty or relative value is
    ignored, since the browser could not open files at it.
    ``$TINYCUA_SERVER_WORKSPACE`` is where the folder is mounted in the
    container; it defaults to ``/workspace`` when unset or not absolute.

    Returns:
        ``server_path`` and ``host_path`` of the mount, or None without one.
    """
    raw = os.environ.get("TINYCUA_HOST_WORKSPACE", "")
    host = raw.rstrip("/") or raw
    if not host.startswith("/"):
        if raw:
            logger.warning("ignoring TINYCUA_HOST_WORKSPACE: not an absolute path")
        return None
    server = os.environ.get("TINYCUA_SERVER_WORKSPACE", "")
    server = server.rstrip("/") if server.startswith("/") else ""
    return {"server_path": server or CONTAINER_WORKSPACE, "host_path": host}


@config.get("/server")
async def server_info() -> dict[str, Any]:
    """Describe where the server runs, for links the browser opens on the host."""
    return {"workspace_mount": _workspace_mount()}


@config.get("/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    """Return every runtime setting."""
    return await _settings(_rt(request))


@config.put("/settings")
async def put_settings(body: SettingsUpdate, request: Request) -> dict[str, Any]:
    """Store a subset of settings and apply them live.

    The approval mode is one global choice: saving it also switches every
    existing session, so running agents follow it from their next gated call.
    """
    rt = _rt(request)
    for key, value in body.model_dump(exclude_unset=True).items():
        if key == "default_approval_mode":
            await _set_approval_mode(rt, value)
        else:
            await rt.db.set_setting(key, value)
    await rt.apply_settings()
    return await _settings(rt)


@config.get("/folders")
async def list_folders(path: str | None = None) -> dict[str, Any]:
    """List the visible sub-folders of ``path`` (the home folder when omitted)."""
    return await asyncio.to_thread(_list_folders, path)


@config.post("/folders", status_code=201)
async def create_folder(body: FolderCreate) -> dict[str, Any]:
    """Make the folder ``name`` inside ``parent`` for the workdir picker."""
    return await asyncio.to_thread(_create_folder, body.parent, body.name)


@config.get("/model-profiles")
async def list_profiles(request: Request) -> list[dict[str, Any]]:
    """List model profiles without their API keys."""
    rt = _rt(request)
    rows = await rt.db.fetch_all(f"{_PROFILES_SQL} ORDER BY created_at")
    return [_profile_out(row) for row in rows]


async def _save_profile(rt: Runtime, body: ProfileIn, profile_id: str | None) -> str:
    fields = body.model_dump()
    fields["api_key"] = fields["api_key"] or ""
    return await rt.sessions.save_profile(**fields, profile_id=profile_id)


@config.post("/model-profiles", status_code=201)
async def create_profile(body: ProfileIn, request: Request) -> dict[str, Any]:
    """Create a model profile."""
    rt = _rt(request)
    return await _profile(rt, await _save_profile(rt, body, None))


@config.put("/model-profiles/{profile_id}")
async def update_profile(
    profile_id: str, body: ProfileIn, request: Request
) -> dict[str, Any]:
    """Replace a profile; an empty or missing API key keeps the stored one."""
    rt = _rt(request)
    await _profile(rt, profile_id)
    return await _profile(rt, await _save_profile(rt, body, profile_id))


@config.delete("/model-profiles/{profile_id}", status_code=204)
async def delete_profile(profile_id: str, request: Request) -> Response:
    """Delete a profile."""
    rt = _rt(request)
    await _profile(rt, profile_id)
    await rt.sessions.delete_profile(profile_id)
    return Response(status_code=204)


@config.get("/model-profiles/{profile_id}/models")
async def profile_models(profile_id: str, request: Request) -> dict[str, list[str]]:
    """Proxy the endpoint's ``/models`` list."""
    rt = _rt(request)
    await _profile(rt, profile_id)
    row = await rt.db.fetch_one(
        "SELECT base_url, api_key FROM model_profiles WHERE id = ?", (profile_id,)
    )
    headers = {"Authorization": f"Bearer {row['api_key']}"} if row["api_key"] else {}
    transport = getattr(request.app.state, "upstream_transport", None)
    try:
        async with httpx.AsyncClient(transport=transport, timeout=10) as client:
            response = await client.get(
                f"{row['base_url'].rstrip('/')}/models", headers=headers
            )
            response.raise_for_status()
            return {"models": [m["id"] for m in response.json()["data"]]}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ApiError(
            502, "upstream_error", "could not list models from the endpoint"
        ) from None


# --- sessions ---------------------------------------------------------------

sessions = APIRouter(prefix="/api/sessions")


@sessions.get("")
async def list_sessions(request: Request) -> list[dict[str, Any]]:
    """List sessions, most recently updated first."""
    return await _rt(request).sessions.list()


@sessions.post("", status_code=201)
async def create_session(body: SessionCreate, request: Request) -> dict[str, Any]:
    """Create a session (validates workdir and profile).

    A mode given here becomes the global mode for every session.
    """
    rt = _rt(request)
    await _check_profile_ref(rt, body.model_profile_id)
    if body.approval_mode:
        await _set_approval_mode(rt, body.approval_mode)
    mode = await rt.db.get_setting("default_approval_mode", "ask")
    return await rt.sessions.create(
        title=body.title or "New session",
        workdir=body.workdir,
        model_profile_id=body.model_profile_id,
        approval_mode=mode,
    )


@sessions.get("/{session_id}")
async def get_session(session_id: str, request: Request) -> dict[str, Any]:
    """Return one session."""
    return await _session(_rt(request), session_id)


@sessions.patch("/{session_id}")
async def patch_session(
    session_id: str, body: SessionPatch, request: Request
) -> dict[str, Any]:
    """Update title or model profile; a mode change applies to every session."""
    rt = _rt(request)
    current = await _session(rt, session_id)
    fields = body.model_dump(exclude_unset=True)
    workdir = fields.pop("workdir", None)
    if workdir is not None and workdir != current["workdir"]:
        raise ApiError(422, "invalid_input", "workdir cannot be changed")
    if "model_profile_id" in fields:
        await _check_profile_ref(rt, fields["model_profile_id"])
    mode = fields.pop("approval_mode", None)
    if mode is not None:
        await _set_approval_mode(rt, mode)
    if not fields:
        return await _session(rt, session_id)
    return await rt.sessions.update(session_id, **fields)


@sessions.delete("/{session_id}", status_code=204)
async def delete_session(session_id: str, request: Request) -> Response:
    """Cancel the session's workers and live agents, then delete it.

    Workers are cancelled through the conductor so their ``worker.finished``
    events are written before the rows go; other stored rows are removed by
    the cascade.
    """
    rt = _rt(request)
    await _session(rt, session_id)
    for row in await rt.host.list(session_id):
        if row["role"] == "information_digester" and rt.host.live(row["id"]):
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(rt.conductor.cancel_worker(row["id"]), 10)
    live = [r["id"] for r in await rt.host.list(session_id) if rt.host.live(r["id"])]
    for aid in live:
        await rt.host.cancel(aid)
    for aid in live:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(rt.host.wait(aid), 10)
    rt.displays.stop_session(session_id)
    await rt.sessions.delete(session_id)
    return Response(status_code=204)


# --- screen -----------------------------------------------------------------


def _png(path: Path | None, what: str) -> FileResponse:
    if path is None:
        raise ApiError(404, "not_found", f"no {what}")
    return FileResponse(path, media_type="image/png")


@sessions.get("/{session_id}/screen.png")
async def screen_png(
    session_id: str, request: Request, agent: str | None = None
) -> FileResponse:
    """Return the session's latest screen frame, or one agent's with ``agent``."""
    rt = _rt(request)
    await _session(rt, session_id)
    return _png(rt.frames.latest(session_id, agent), "screen frame yet")


# --- attachments ------------------------------------------------------------


@sessions.put("/{session_id}/attachments", status_code=201)
async def upload_attachment(
    session_id: str,
    request: Request,
    name: Annotated[str, Query(min_length=1, max_length=255)],
) -> dict[str, Any]:
    """Store the raw body as a new file in the session's attachments folder."""
    session = await _session(_rt(request), session_id)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise ApiError(413, "too_large", "Attachments are limited to 10 MB")
    content_type = request.headers.get("content-type")
    workdir = Path(session["workdir"])
    return await asyncio.to_thread(
        store_attachment, workdir, name, bytes(data), content_type
    )


@sessions.delete("/{session_id}/attachments", status_code=204)
async def remove_attachment(session_id: str, request: Request, path: str) -> Response:
    """Delete one stored attachment; any other path is refused."""
    session = await _session(_rt(request), session_id)
    await asyncio.to_thread(delete_attachment, Path(session["workdir"]), path)
    return Response(status_code=204)


# --- chat and control -------------------------------------------------------


@sessions.post("/{session_id}/messages")
async def send_message(
    session_id: str,
    body: MessageIn,
    request: Request,
    wait: bool = False,
    timeout: Annotated[float, Query(gt=0)] = 1800,
) -> dict[str, Any]:
    """Run one main turn; with ``wait`` also wait for workers to settle."""
    rt = _rt(request)
    await _sendable(rt, session_id)
    await rt.sessions.touch(session_id)
    try:
        reply = await rt.conductor.send(session_id, body.text)
    except AnswerError as exc:  # the text does not fit main's pending question
        raise ApiError(422, "invalid_input", str(exc)) from None
    main_id = await rt.conductor.main_id(session_id)
    if not wait:
        return {"reply": reply, "main_id": main_id}
    status = "settled"
    try:
        await asyncio.wait_for(asyncio.shield(rt.conductor.drain()), timeout)
    except TimeoutError:
        status = "timeout"
    rows = await rt.host.list(session_id)
    return {
        "reply": (await rt.host.get(main_id))["result"],
        "main_id": main_id,
        "agents": [_agent_summary(r) for r in rows],
        "status": status,
    }


async def _sendable(rt: Runtime, session_id: str) -> None:
    """Raise unless the session exists and has a model profile to answer with."""
    await _session(rt, session_id)
    try:
        await rt.sessions.profile_for(session_id)
    except SessionError as exc:
        raise ApiError(409, "no_model_profile", str(exc)) from None


@sessions.post("/{session_id}/rewind")
async def rewind(session_id: str, body: RewindIn, request: Request) -> dict[str, Any]:
    """Rewind to just before the user's message ``seq``, then send ``text``.

    The main turn and the workers main started since are stopped, the files
    they changed since are restored, and the message and everything after it
    are deleted before ``text`` runs as a new main turn.
    """
    rt = _rt(request)
    await _sendable(rt, session_id)
    try:
        restored = await rt.conductor.rewind(session_id, body.seq)
    except RewindError as exc:
        raise ApiError(409, "rewind_refused", str(exc)) from None
    await rt.sessions.touch(session_id)
    reply = await rt.conductor.send(session_id, body.text)
    main_id = await rt.conductor.main_id(session_id)
    return {"reply": reply, "main_id": main_id, "restored": restored}


@sessions.post("/{session_id}/interrupt")
async def interrupt(session_id: str, request: Request) -> dict[str, bool]:
    """Stop the live main turn (workers are not touched)."""
    rt = _rt(request)
    await _session(rt, session_id)
    for row in await rt.host.list(session_id):
        if row["role"] == "main" and rt.host.live(row["id"]):
            await rt.host.cancel(row["id"])
            await rt.host.wait(row["id"])
            return {"stopped": True}
    return {"stopped": False}


@sessions.get("/{session_id}/agents")
async def list_agents(session_id: str, request: Request) -> list[dict[str, Any]]:
    """List the session's agents in creation order."""
    rt = _rt(request)
    await _session(rt, session_id)
    return [_agent_summary(r) for r in await rt.host.list(session_id)]


async def _worker_work(store: WorkStore, row: dict[str, Any]) -> dict[str, Any]:
    wid = row["id"]
    return {
        "worker_id": wid,
        "title": row["title"],
        "status": row["status"],
        "goal": await store.current_goal(wid),
        "goal_version": await store.goal_version(wid),
        "goal_summary": await store.current_goal_summary(wid),
        "tasks": await store.list_tasks(wid),
        "facts": await store.list_facts(wid),
    }


@sessions.get("/{session_id}/work")
async def session_work(session_id: str, request: Request) -> list[dict[str, Any]]:
    """Return each worker's goal, task list and facts, in creation order."""
    rt = _rt(request)
    await _session(rt, session_id)
    return [
        await _worker_work(rt.workers.store, row)
        for row in await rt.host.list(session_id)
        if row["role"] == "information_digester"
    ]


agents = APIRouter(prefix="/api")


@agents.post("/agents/{agent_id}/control")
async def control_agent(
    agent_id: str, body: ControlIn, request: Request
) -> dict[str, Any]:
    """Pause (hold), resume (release) or cancel one agent."""
    rt = _rt(request)
    row = await _agent(rt, agent_id)
    if row["status"] in _TERMINAL and not rt.host.live(agent_id):
        raise ApiError(409, "conflict", "agent has ended")
    if body.action == "pause":
        await rt.control.hold(agent_id)
    elif body.action == "resume":
        await _resume(rt, row, body.message)
    elif row["role"] == "information_digester":
        await rt.conductor.cancel_worker(agent_id, report=True)
    else:
        await rt.host.cancel(agent_id)
    return _agent_summary(await rt.host.get(agent_id))


async def _resume(rt: Runtime, row: dict[str, Any], message: str | None) -> None:
    """Release a live or held agent; continue a worker a restart stopped.

    Raises:
        ApiError: 409 for a stopped subagent (only its worker can redo its
            work) or a worker that cannot be rebuilt.
    """
    aid = row["id"]
    stopped = row["status"] in _STOPPED and rt.host.live(aid) is None
    if not stopped or row["role"] == "main":
        await rt.control.release(aid, message)
    elif row["role"] != "information_digester":
        raise ApiError(
            409,
            "conflict",
            f"{aid} cannot be resumed on its own; resume its worker"
            f" {row['worker_id']}, which delegates the work again",
        )
    else:
        try:
            await rt.conductor.continue_worker(row["session_id"], aid, message)
        except RoleError as exc:
            raise ApiError(409, "conflict", str(exc)) from None


@agents.get("/agents/{agent_id}/messages")
async def agent_messages(agent_id: str, request: Request) -> list[dict[str, Any]]:
    """Return an agent's full stored transcript with ``seq`` and ``created_at``."""
    rt = _rt(request)
    await _agent(rt, agent_id)
    rows = await rt.db.fetch_all(
        "SELECT seq, content_json, created_at FROM messages"
        " WHERE agent_run_id = ? ORDER BY seq",
        (agent_id,),
    )
    return [
        {
            **json.loads(r["content_json"]),
            "seq": r["seq"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


# --- trace, changes, approvals ---------------------------------------------


@sessions.get("/{session_id}/export")
async def export_session(
    session_id: str, request: Request, format: Literal["json", "jsonl"] = "json"
) -> Response:
    """Download the session's agent tree and transcripts."""
    rt = _rt(request)
    await _session(rt, session_id)
    text = await export.export_session(rt.db, session_id, format)
    media = "application/json" if format == "json" else "application/x-ndjson"
    name = f"session-{session_id}.{format}"
    return Response(
        text,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@sessions.get("/{session_id}/changes")
async def list_changes(session_id: str, request: Request) -> list[dict[str, Any]]:
    """List the session's recorded file changes, newest first."""
    rt = _rt(request)
    await _session(rt, session_id)
    return [{k: c[k] for k in _CHANGE_KEYS} for c in await rt.changes.list(session_id)]


@agents.post("/changes/{change_id}/revert")
async def revert_change(change_id: int, request: Request) -> dict[str, Any]:
    """Restore a file to its version before the change."""
    rt = _rt(request)
    sql = "SELECT * FROM file_changes WHERE id = ?"
    row = await rt.db.fetch_one(sql, (change_id,))
    if row is None:
        raise _not_found("change")
    session = await rt.sessions.get(row["session_id"])
    try:
        await rt.changes.revert(change_id, Path(session["workdir"]))
    except ChangeError as exc:
        raise ApiError(409, "conflict", str(exc)) from None
    return {k: (await rt.db.fetch_one(sql, (change_id,)))[k] for k in _CHANGE_KEYS}


@sessions.get("/{session_id}/approvals")
async def list_approvals(
    session_id: str,
    request: Request,
    status: Literal["pending", "approved", "denied"] | None = None,
) -> list[dict[str, Any]]:
    """List the session's approvals, oldest first."""
    rt = _rt(request)
    await _session(rt, session_id)
    return [_approval(r) for r in await rt.approvals.list(session_id, status)]


@agents.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: str, body: DecideIn, request: Request
) -> dict[str, Any]:
    """Approve or deny a pending approval."""
    rt = _rt(request)
    if await rt.approvals.get(approval_id) is None:
        raise _not_found("approval")
    if not await rt.approvals.decide(approval_id, approve=body.approve):
        raise ApiError(409, "conflict", "approval already decided")
    return _approval(await rt.approvals.get(approval_id))


@sessions.get("/{session_id}/questions")
async def list_questions(session_id: str, request: Request) -> list[dict[str, Any]]:
    """List the session's pending ``ask_user`` calls, oldest first."""
    rt = _rt(request)
    await _session(rt, session_id)
    return rt.questions.list(session_id)


@agents.post("/questions/{call_id}/answer")
async def answer_question(
    call_id: str, body: AnswerIn, request: Request
) -> dict[str, Any]:
    """Answer or decline a pending ``ask_user`` call; the asking agent gets it."""
    questions = _rt(request).questions
    try:
        if body.answers is not None:
            answers = [a.model_dump() for a in body.answers]
            answered = await questions.answer(call_id, answers)
        elif body.reply is not None:
            answered = await questions.answer_text(call_id, body.reply)
        else:
            answered = await questions.decline(call_id)
    except AnswerError as exc:
        raise ApiError(422, "invalid_input", str(exc)) from None
    if not answered:
        raise _not_found("question")
    status = "declined" if body.declined else "answered"
    return {"call_id": call_id, "status": status, **body.model_dump(exclude_none=True)}


# --- event stream -----------------------------------------------------------


def _sse(event: dict[str, Any]) -> str:
    data = json.dumps(event, default=str)
    head = "" if event["seq"] is None else f"id: {event['seq']}\n"
    return f"{head}event: {event['type']}\ndata: {data}\n\n"


async def _event_stream(
    request: Request, rt: Runtime, session_id: str, since: int
) -> AsyncIterator[str]:
    """Pump bus events into SSE frames with keep-alives until disconnect."""
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    async def pump() -> None:
        async for event in rt.bus.subscribe(session_id, since):
            queue.put_nowait(event)

    task = asyncio.create_task(pump())
    try:
        await asyncio.sleep(0)  # let the pump register its subscription
        yield ": connected\n\n"
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), KEEPALIVE_SECONDS)
            except TimeoutError:
                if await request.is_disconnected():
                    return
                yield ": keep-alive\n\n"
                continue
            yield _sse(event)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


@sessions.get("/{session_id}/events")
async def events(
    session_id: str,
    request: Request,
    since: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """Stream session events as SSE; replay after ``Last-Event-ID``/``since``."""
    rt = _rt(request)
    await _session(rt, session_id)
    if last_event_id and last_event_id.isdigit():
        since = int(last_event_id)
    return StreamingResponse(
        _event_stream(request, rt, session_id, since),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@agents.get("/frames/{frame_id}.png")
async def frame_png(frame_id: str, request: Request) -> FileResponse:
    """Return one stored screen frame."""
    return _png(_rt(request).frames.path(frame_id), "such frame")


# --- app assembly -----------------------------------------------------------


async def _sweep_once(rt: Runtime) -> None:
    days = float(await rt.db.get_setting("retention_days", 7))
    max_bytes = int(float(await rt.db.get_setting("retention_max_gb", 2)) * 1024**3)
    for name in ("sandboxes", "outputs", "frames"):
        base = rt.data_dir / name
        if not base.is_dir():
            continue
        shown = rt.displays.sessions()
        active = {
            p.name for p in base.iterdir() if rt.host.live(p.name) or p.name in shown
        }
        await asyncio.to_thread(retention.sweep, base, days, max_bytes, active)
    logs = rt.data_dir / "displays"
    live = {p.stem for p in logs.glob("*.log") if rt.displays.get(p.stem)}
    await asyncio.to_thread(retention.expire_files, logs, "*.log", days, live)


async def _retention_loop(rt: Runtime) -> None:
    """Sweep sandboxes, outputs, frames and display logs, then every hour."""
    while True:
        try:
            await _sweep_once(rt)
        except Exception:
            logger.exception("retention sweep failed")
        await asyncio.sleep(RETENTION_SECONDS)


def _install_errors(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(AttachmentError)
    async def attachment_error(_request: Request, exc: AttachmentError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(SessionError)
    async def session_error(_request: Request, exc: SessionError) -> JSONResponse:
        return _error(422, "invalid_input", str(exc))

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        message = first.get("msg", "invalid request")
        return _error(422, "invalid_input", f"{loc}: {message}" if loc else message)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error(404, "not_found", "not found")
        return _error(exc.status_code, "invalid_input", str(exc.detail))

    @app.exception_handler(Exception)
    async def internal(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error type=%s", type(exc).__name__, exc_info=exc)
        return _error(500, "internal", "internal server error")


def _install_static(app: FastAPI, dist: Path) -> None:
    """Serve the web build with SPA fallback; ``/api`` misses stay JSON 404s.

    The app page is sent with ``Cache-Control: no-cache`` so browsers revalidate it
    on every load and pick up a rebuilt bundle; hashed assets keep default caching.
    """
    root = dist.resolve()
    page_headers = {"Cache-Control": "no-cache"}

    @app.get("/{path:path}", include_in_schema=False)
    async def static(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise _not_found("route")
        index = root / "index.html"
        if not index.is_file():
            raise _not_found("web build")
        target = (root / path).resolve()
        asset = target != index.resolve() and target.is_relative_to(root)
        if path and asset and target.is_file():
            return FileResponse(target)
        return FileResponse(index, headers=page_headers)


def create_app(
    data_dir: Path | None = None,
    *,
    agent_factory: AgentFactory | None = None,
    web_dist: Path | None = None,
) -> FastAPI:
    """Build the API app; its lifespan opens and closes the runtime.

    Args:
        data_dir: Runtime data directory (default :func:`default_data_dir`).
        agent_factory: Builds SDK agents; tests pass a scripted one.
        web_dist: Web build to serve (default :func:`default_web_dist`).

    Returns:
        The FastAPI application.
    """
    data_dir = data_dir or default_data_dir()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        rt = await Runtime.open(
            data_dir, agent_factory=agent_factory or default_agent_factory
        )
        app.state.runtime = rt
        # Older data may hold sessions in different modes; one mode applies to all.
        await _set_approval_mode(
            rt, await rt.db.get_setting("default_approval_mode", "ask")
        )
        sweeper = asyncio.create_task(_retention_loop(rt))
        try:
            yield
        finally:
            sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sweeper
            await rt.close()

    app = FastAPI(title="TinyCUA", version="0.2.0b0", lifespan=lifespan)
    _install_errors(app)
    for router in (config, sessions, agents):
        app.include_router(router)
    _install_static(app, web_dist or default_web_dist())
    return app
