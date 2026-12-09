"""Tests for the screen routes and per-session display cleanup."""

import os

from tinycua.runtime.app import Runtime

from tinycua_backend.app import _sweep_once

PNG = b"\x89PNG\r\n\x1a\nfake"


async def test_screen_png_serves_latest_frame(client, session, app):
    """Condition: no frame yet, then frames of two agents.

    Expected: 404 with the error body, then the session's newest frame, or one
    agent's newest with ``?agent=``; each frame is also served by id, and an
    unknown id is 404.
    """
    sid = session["id"]
    missing = await client.get(f"/api/sessions/{sid}/screen.png")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    frames = app.state.runtime.frames
    first = await frames.save(sid, "a1", PNG + b"1", 1, 1)
    await frames.save(sid, "a2", PNG + b"2", 1, 1)

    latest = await client.get(f"/api/sessions/{sid}/screen.png")
    assert (latest.status_code, latest.content) == (200, PNG + b"2")
    assert latest.headers["content-type"] == "image/png"
    one = await client.get(f"/api/sessions/{sid}/screen.png", params={"agent": "a1"})
    assert one.content == PNG + b"1"
    by_id = await client.get(f"/api/frames/{first}.png")
    assert by_id.content == PNG + b"1"
    assert (await client.get("/api/frames/frm-nope.png")).status_code == 404


async def test_delete_session_stops_its_displays(client, session, app):
    """Condition: a session is deleted.

    Expected: the runtime is asked to stop every display of that session.
    """
    stopped = []
    app.state.runtime.displays.stop_session = stopped.append

    response = await client.delete(f"/api/sessions/{session['id']}")

    assert response.status_code == 204
    assert stopped == [session["id"]]


async def test_retention_sweeps_old_frames(tmp_path):
    """Condition: an expired frames directory and display log of a past session.

    Expected: the sweep removes both (a recent log stays). Uses its own
    runtime so the app's startup sweep cannot race with this one.
    """
    rt = await Runtime.open(tmp_path / "data")
    try:
        old = rt.data_dir / "frames" / "gone-session"
        old.mkdir(parents=True)
        (old / "frm-1.png").write_bytes(PNG)
        os.utime(old / "frm-1.png", (0, 0))
        os.utime(old, (0, 0))

        logs = rt.data_dir / "displays"
        logs.mkdir(parents=True, exist_ok=True)
        stale_log, fresh_log = logs / "gone-session.log", logs / "new-session.log"
        for log in (stale_log, fresh_log):
            log.write_text("xvfb")
        os.utime(stale_log, (0, 0))

        await _sweep_once(rt)

        assert not old.exists()
        assert not stale_log.exists()
        assert fresh_log.exists()
    finally:
        await rt.close()
