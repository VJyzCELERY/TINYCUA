"""SSE stream, static web build, retention task and the server entry point."""

import asyncio
import json
import os
import time

import httpx
import pytest
from conftest import live_session

from tinycua_backend import app as app_module
from tinycua_backend import server
from tinycua_backend.app import create_app


def read_events(response, count):
    """Parse up to ``count`` SSE events (and comments) from a stream."""
    events, comments, current = [], [], {}
    for line in response.iter_lines():
        if line.startswith(":"):
            comments.append(line)
        elif line:
            field, _, value = line.partition(": ")
            current[field] = value
        elif current:
            events.append({**current, "data": json.loads(current["data"])})
            current = {}
            if len(events) == count:
                break
    return events, comments


def test_sse_replays_since_and_last_event_id(live_url, script, tmp_path):
    """Condition: a finished turn, then streams with ``since`` and the header.

    Expected: events carry ``id``/``event``/``data``; ``since`` and
    ``Last-Event-ID`` (which overrides ``since``) skip what the client has.
    """
    script.turns["main"] = [{"content": "hi"}]
    session = live_session(live_url, tmp_path)
    url = f"/api/sessions/{session['id']}/events"
    with httpx.Client(base_url=live_url, timeout=10) as c:
        c.post(f"/api/sessions/{session['id']}/messages", json={"text": "x"})
        with c.stream("GET", url, params={"since": 0}) as r:
            assert r.headers["content-type"].startswith("text/event-stream")
            first, comments = read_events(r, 3)
        with c.stream("GET", url, params={"since": first[0]["id"]}) as r:
            after_since, _ = read_events(r, 1)
        headers = {"Last-Event-ID": first[1]["id"]}
        with c.stream("GET", url, params={"since": 0}, headers=headers) as r:
            after_header, _ = read_events(r, 1)

    assert comments[0] == ": connected"
    assert first[0]["event"] == "agent.created"
    assert first[0]["data"]["type"] == "agent.created"
    assert int(first[0]["id"]) == first[0]["data"]["seq"]
    assert after_since[0]["id"] == first[1]["id"]
    assert after_header[0]["id"] == first[2]["id"]
    missing = httpx.get(f"{live_url}/api/sessions/nope/events")
    assert missing.status_code == 404


def test_sse_sends_keep_alive_comments(live_url, tmp_path, monkeypatch):
    """Condition: an idle stream with a short keep-alive interval.

    Expected: a keep-alive comment arrives.
    """
    monkeypatch.setattr(app_module, "KEEPALIVE_SECONDS", 0.05)
    session = live_session(live_url, tmp_path)
    url = f"{live_url}/api/sessions/{session['id']}/events"
    with httpx.stream("GET", url, timeout=10) as r:
        lines = r.iter_lines()
        assert next(lines) == ": connected"
        assert next(lines) == ""
        assert next(lines) == ": keep-alive"


@pytest.fixture
def web_dist(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "assets" / "app.js").write_text("js")
    (tmp_path / "secret.txt").write_text("secret")
    return dist


async def test_static_build_with_spa_fallback(data_dir, web_dist):
    """Condition: a web build exists.

    Expected: files are served, unknown paths fall back to index.html, no
    traversal outside the build, ``/api`` misses stay JSON 404.
    """
    app = create_app(data_dir, web_dist=web_dist)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://t") as c,
    ):
        assert (await c.get("/")).text == "<html>app</html>"
        assert (await c.get("/assets/app.js")).text == "js"
        assert (await c.get("/sessions/abc")).text == "<html>app</html>"
        assert "secret" not in (await c.get("/..%2Fsecret.txt")).text
        api = await c.get("/api/unknown")
        assert api.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("path", ["/", "/index.html", "/sessions/abc"])
async def test_app_page_is_revalidated_on_every_load(data_dir, web_dist, path):
    """Condition: the app page is requested, directly or by SPA fallback.

    Expected: ``Cache-Control: no-cache``, so a reload after a rebuild loads the
    new build instead of a cached page that runs the old scripts.
    """
    app = create_app(data_dir, web_dist=web_dist)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        response = await c.get(path)

    assert response.headers["cache-control"] == "no-cache"


async def test_build_assets_keep_default_caching(data_dir, web_dist):
    """Condition: a hashed build asset is requested.

    Expected: no ``no-cache`` header; its name changes with every build.
    """
    app = create_app(data_dir, web_dist=web_dist)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        response = await c.get("/assets/app.js")

    assert "cache-control" not in response.headers


async def test_missing_web_build_is_not_found(client):
    """Condition: no web build. Expected: ``/`` is a JSON 404, app still runs."""
    response = await client.get("/")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_lifespan_sweeps_expired_agent_dirs(data_dir, tmp_path):
    """Condition: an expired sandbox dir exists when the app starts.

    Expected: the retention task removes it; a fresh outputs dir stays.
    """
    old = data_dir / "sandboxes" / "task_executor-old"
    fresh = data_dir / "outputs" / "task_executor-new"
    old.mkdir(parents=True)
    fresh.mkdir(parents=True)
    os.utime(old, (time.time() - 30 * 86400,) * 2)
    app = create_app(data_dir, web_dist=tmp_path / "no")

    async with app.router.lifespan_context(app):
        for _ in range(200):
            if not old.exists():
                break
            await asyncio.sleep(0.01)

    assert not old.exists()
    assert fresh.exists()


def test_server_main_binds_loopback_by_default(monkeypatch, tmp_path):
    """Condition: run ``tinycua-server`` with only a data dir.

    Expected: uvicorn serves on 127.0.0.1:48765 with an app for that dir.
    """
    seen = {}
    monkeypatch.setattr(server.uvicorn, "run", lambda app, **kw: seen.update(kw))

    server.main(["--data-dir", str(tmp_path / "d")])

    assert (seen["host"], seen["port"]) == ("127.0.0.1", 48765)
