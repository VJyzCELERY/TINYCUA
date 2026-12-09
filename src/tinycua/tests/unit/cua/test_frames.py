"""Tests for stored screen frames (tinycua/cua/frames.py)."""

from tinycua.cua.frames import FrameStore


async def test_save_stores_png_and_publishes_frame_event(frames, bus):
    """Condition: frames saved by two agents of a session. Expected: files under
    frames/<session>/<agent>/, latest per session and per agent, and
    screen.frame events tagged with the agent."""
    first = await frames.save("s1", "a1", b"png-1", 10, 20)
    second = await frames.save("s1", "a2", b"png-2", 30, 40)

    assert frames.path(first).read_bytes() == b"png-1"
    assert frames.path(second).parent.name == "a2"
    assert frames.path(second).parent.parent.name == "s1"
    assert frames.latest("s1") == frames.path(second)
    assert frames.latest("s1", "a1") == frames.path(first)
    assert bus.events == [
        ("s1", "screen.frame", {"frame_id": first, "width": 10, "height": 20}, "a1"),
        ("s1", "screen.frame", {"frame_id": second, "width": 30, "height": 40}, "a2"),
    ]


async def test_lookup_of_missing_or_unsafe_frames_is_none(tmp_path):
    """Condition: no frames, unknown and path-like ids, no bus.
    Expected: None for every lookup; saving without a bus still stores."""
    store = FrameStore(tmp_path)
    assert store.latest("s1") is None
    assert store.latest("s1", "../x") is None
    assert store.path("frm-0") is None
    assert store.path("../../etc/passwd") is None
    frame_id = await store.save("s1", "a1", b"x", 1, 1)
    assert store.path(frame_id).exists()
