"""Settings, model profiles and sessions routes (tinycua_backend/app.py)."""

import httpx
import pytest
from conftest import PROFILE

from tinycua_backend.app import create_app


async def test_settings_defaults_then_partial_update_applies_live(client, app):
    """Condition: read defaults, then PUT a subset.

    Expected: defaults match the contract (``max_iterations`` 0 = no limit,
    ``max_fix_rounds`` 3); the update returns full settings, the LLM gate
    follows ``max_parallel_llm``, new agent runs follow ``max_iterations`` and
    review chains follow ``max_fix_rounds``.
    """
    defaults = (await client.get("/api/settings")).json()
    assert defaults == {
        "max_parallel_llm": 1,
        "searxng_url": None,
        "allow_private_fetch": False,
        "retention_days": 7,
        "retention_max_gb": 2,
        "max_iterations": 0,
        "max_fix_rounds": 3,
        "default_approval_mode": "ask",
    }

    response = await client.put(
        "/api/settings",
        json={
            "max_parallel_llm": 3,
            "searxng_url": "http://127.0.0.1:18080",
            "max_iterations": 40,
            "max_fix_rounds": 0,
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        **defaults,
        "max_parallel_llm": 3,
        "searxng_url": "http://127.0.0.1:18080",
        "max_iterations": 40,
        "max_fix_rounds": 0,
    }
    assert app.state.runtime.gate.limit == 3
    assert app.state.runtime.workers.max_fix_rounds == 0
    assert app.state.runtime.host.max_iterations == 40


@pytest.mark.parametrize(
    "body",
    [
        {"max_parallel_llm": 0},
        {"max_parallel_llm": 17},
        {"searxng_url": "ftp://host"},
        {"retention_days": 0},
        {"max_iterations": -1},
        {"max_iterations": 1.5},
        {"max_iterations": "many"},
        {"max_fix_rounds": -1},
        {"max_fix_rounds": 1.5},
        {"default_approval_mode": "maybe"},
    ],
)
async def test_settings_invalid_values_are_rejected(client, body):
    """Condition: out-of-range or malformed setting values.

    Expected: 422 with the contract error body; nothing stored.
    """
    response = await client.put("/api/settings", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_input"
    settings = (await client.get("/api/settings")).json()
    assert (settings["max_parallel_llm"], settings["max_iterations"]) == (1, 0)


async def test_profiles_crud_never_returns_the_key(client):
    """Condition: create with a key, update without one, list, delete.

    Expected: responses carry ``has_api_key`` but never the key; an empty
    key on update keeps the old one; delete removes the profile.
    """
    created = await client.post(
        "/api/model-profiles", json={**PROFILE, "api_key": "sk-zz9"}
    )
    assert created.status_code == 201
    profile = created.json()
    assert "api_key" not in profile
    assert profile["has_api_key"] is True
    assert profile["supports_vision"] is False

    updated = await client.put(
        f"/api/model-profiles/{profile['id']}", json={**PROFILE, "model": "m2"}
    )
    assert updated.json()["model"] == "m2"
    assert updated.json()["has_api_key"] is True
    listed = (await client.get("/api/model-profiles")).json()
    assert [p["id"] for p in listed] == [profile["id"]]
    assert "sk-zz9" not in str(listed)

    assert (
        await client.delete(f"/api/model-profiles/{profile['id']}")
    ).status_code == 204
    assert (await client.get("/api/model-profiles")).json() == []
    missing = await client.delete(f"/api/model-profiles/{profile['id']}")
    assert missing.json()["error"]["code"] == "not_found"


async def test_profile_models_proxies_upstream(client, app):
    """Condition: upstream ``/models`` answers, then fails.

    Expected: model ids are returned with the bearer key; failure is 502
    ``upstream_error``.
    """
    seen = {}

    def upstream(request):
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})

    app.state.upstream_transport = httpx.MockTransport(upstream)
    body = {**PROFILE, "api_key": "secret"}
    pid = (await client.post("/api/model-profiles", json=body)).json()["id"]

    response = await client.get(f"/api/model-profiles/{pid}/models")

    assert response.json() == {"models": ["a", "b"]}
    assert seen["auth"] == "Bearer secret"
    app.state.upstream_transport = httpx.MockTransport(
        lambda _r: httpx.Response(500, text="boom")
    )
    failed = await client.get(f"/api/model-profiles/{pid}/models")
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "upstream_error"


async def test_sessions_crud(client, tmp_path):
    """Condition: create two sessions, get, patch, list, delete.

    Expected: newest first; patch changes title and mode; delete is 204 and
    the session is then 404.
    """
    first = (await client.post("/api/sessions", json={})).json()
    second = await client.post(
        "/api/sessions", json={"title": "two", "workdir": str(tmp_path)}
    )
    assert second.status_code == 201
    sid = second.json()["id"]
    assert second.json()["workdir"] == str(tmp_path.resolve())

    patched = await client.patch(
        f"/api/sessions/{first['id']}",
        json={"title": "renamed", "approval_mode": "yolo"},
    )
    assert patched.json()["title"] == "renamed"
    assert patched.json()["approval_mode"] == "yolo"
    listed = [s["id"] for s in (await client.get("/api/sessions")).json()]
    assert listed == [first["id"], sid]
    assert (await client.get(f"/api/sessions/{sid}")).json()["title"] == "two"

    assert (await client.delete(f"/api/sessions/{sid}")).status_code == 204
    gone = await client.get(f"/api/sessions/{sid}")
    assert gone.status_code == 404
    assert gone.json() == {
        "error": {"code": "not_found", "message": "session not found"}
    }


async def test_session_create_uses_the_global_approval_mode(client):
    """Condition: the approval mode is set to YOLO.

    Expected: a session created without a mode is YOLO.
    """
    stored = await client.put("/api/settings", json={"default_approval_mode": "yolo"})
    assert stored.json()["default_approval_mode"] == "yolo"

    implicit = (await client.post("/api/sessions", json={})).json()

    assert implicit["approval_mode"] == "yolo"


async def test_approval_mode_setting_applies_to_every_session(client):
    """Condition: two sessions exist, then the mode is saved twice.

    Expected: every existing session takes the saved mode, as do new ones.
    """
    first = (await client.post("/api/sessions", json={})).json()
    second = (await client.post("/api/sessions", json={})).json()

    await client.put("/api/settings", json={"default_approval_mode": "yolo"})
    after_yolo = {
        s["id"]: s["approval_mode"] for s in (await client.get("/api/sessions")).json()
    }
    await client.put("/api/settings", json={"default_approval_mode": "ask"})
    after_ask = (await client.get(f"/api/sessions/{second['id']}")).json()
    created = (await client.post("/api/sessions", json={})).json()

    assert after_yolo[first["id"]] == after_yolo[second["id"]] == "yolo"
    assert after_ask["approval_mode"] == "ask"
    assert created["approval_mode"] == "ask"


@pytest.mark.parametrize("via", ["create", "patch"])
async def test_a_session_mode_change_switches_every_session(client, via):
    """Condition: one session's mode is set to YOLO on create or patch.

    Expected: the global setting and every session become YOLO; no two differ.
    """
    other = (await client.post("/api/sessions", json={})).json()
    if via == "create":
        await client.post("/api/sessions", json={"approval_mode": "yolo"})
    else:
        await client.patch(
            f"/api/sessions/{other['id']}", json={"approval_mode": "yolo"}
        )

    modes = {s["approval_mode"] for s in (await client.get("/api/sessions")).json()}
    setting = (await client.get("/api/settings")).json()["default_approval_mode"]

    assert modes == {"yolo"}
    assert setting == "yolo"


async def test_startup_aligns_sessions_left_in_another_mode(
    app, data_dir, script, tmp_path
):
    """Condition: a stored session differs from the setting (older data).

    Expected: after the next start every session uses the global mode.
    """
    rt = app.state.runtime
    made = await rt.sessions.create(title="old", workdir=None, approval_mode="yolo")
    await rt.db.set_setting("default_approval_mode", "ask")

    again = create_app(data_dir, agent_factory=script.factory, web_dist=tmp_path / "no")
    async with again.router.lifespan_context(again):
        row = await again.state.runtime.sessions.get(made["id"])

    assert row["approval_mode"] == "ask"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"workdir": "relative/dir"}, "workdir must be an absolute path"),
        ({"workdir": "/no/such/dir/xyz"}, "workdir must be an existing directory"),
        ({"model_profile_id": "nope"}, "unknown model profile"),
    ],
)
async def test_session_create_bad_input_returns_error_body(client, body, message):
    """Condition: an invalid workdir or profile.

    Expected: 422 ``invalid_input`` with the safe message only.
    """
    response = await client.post("/api/sessions", json=body)

    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_input", "message": message}}


async def test_session_patch_rejects_workdir_change(client, tmp_path):
    """Condition: PATCH a different workdir.

    Expected: 422; the same workdir is accepted (round-tripped objects).
    """
    s = (await client.post("/api/sessions", json={})).json()
    same = await client.patch(
        f"/api/sessions/{s['id']}", json={"workdir": s["workdir"]}
    )
    other = await client.patch(
        f"/api/sessions/{s['id']}", json={"workdir": str(tmp_path)}
    )

    assert same.status_code == 200
    assert other.status_code == 422


async def test_unknown_routes_and_bad_json_use_error_body(client):
    """Condition: unknown API path, unknown agent, malformed body.

    Expected: 404 ``not_found`` / 422 ``invalid_input`` contract bodies.
    """
    for path in ("/api/nope", "/api/agents/main-x/messages"):
        response = await client.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
    bad = await client.post(
        "/api/sessions", content=b"{", headers={"content-type": "application/json"}
    )
    assert bad.status_code == 422
    assert set(bad.json()["error"]) == {"code", "message"}


async def test_server_info_without_host_workspace_has_no_mount(client, monkeypatch):
    """Condition: ``TINYCUA_HOST_WORKSPACE`` is unset (the server runs natively).

    Expected: ``workspace_mount`` is null, so paths are already host paths.
    """
    monkeypatch.delenv("TINYCUA_HOST_WORKSPACE", raising=False)

    response = await client.get("/api/server")

    assert response.status_code == 200
    assert response.json() == {"workspace_mount": None}


async def test_server_info_reports_host_folder_behind_workspace(client, monkeypatch):
    """Condition: Docker sets ``TINYCUA_HOST_WORKSPACE`` to the host folder.

    Expected: ``/workspace`` maps to that folder, without a trailing slash.
    """
    monkeypatch.setenv("TINYCUA_HOST_WORKSPACE", "/Users/me/Exp/")
    monkeypatch.delenv("TINYCUA_SERVER_WORKSPACE", raising=False)

    response = await client.get("/api/server")

    assert response.json() == {
        "workspace_mount": {"server_path": "/workspace", "host_path": "/Users/me/Exp"}
    }


@pytest.mark.parametrize(
    ("server", "expected"),
    [
        ("/Users/me/Exp/", "/Users/me/Exp"),  # mounted under its host path
        ("relative/dir", "/workspace"),  # not absolute: the default is kept
    ],
)
async def test_server_info_reports_where_the_workspace_is_mounted(
    client, monkeypatch, server, expected
):
    """Condition: Docker mounts the host folder at ``TINYCUA_SERVER_WORKSPACE``.

    Expected: that absolute path is the mount's ``server_path``; any other value
    leaves ``/workspace``.
    """
    monkeypatch.setenv("TINYCUA_HOST_WORKSPACE", "/Users/me/Exp")
    monkeypatch.setenv("TINYCUA_SERVER_WORKSPACE", server)

    response = await client.get("/api/server")

    assert response.json() == {
        "workspace_mount": {"server_path": expected, "host_path": "/Users/me/Exp"}
    }


@pytest.mark.parametrize("value", ["", "relative/dir", "~/Exp"])
async def test_server_info_ignores_invalid_host_workspace(client, monkeypatch, value):
    """Condition: ``TINYCUA_HOST_WORKSPACE`` is empty or not absolute.

    Expected: no mount is reported rather than an unusable one.
    """
    monkeypatch.setenv("TINYCUA_HOST_WORKSPACE", value)

    response = await client.get("/api/server")

    assert response.json() == {"workspace_mount": None}
