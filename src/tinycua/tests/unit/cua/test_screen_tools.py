"""Tests for the screen tools against a real Xvfb (tinycua/cua/tools.py)."""

import base64
import io

import pytest
from PIL import Image
from xhelpers import (
    call,
    client_command,
    launch_client,
    log_lines,
    make_tools,
    needs_xvfb,
    typed,
    wait_for,
)

from tinycua.cua.display import DisplayManager
from tinycua.cua.tools import ACT_TOOLS, VIEW_TOOLS
from tinycua.runtime.approvals import GATED_TOOLS

pytestmark = needs_xvfb


def _image(result):
    """Return (text, PIL image) from an image tool result."""
    text, part = result["content"]
    data = base64.b64decode(part.file.data)
    return text.text, Image.open(io.BytesIO(data))


async def _settled(log, prefix, count):
    async def enough():
        return len(log_lines(log, prefix)) >= count

    await wait_for(enough)
    return log_lines(log, prefix)


def test_tool_sets_follow_can_act(manager, frames, workdir):
    """Condition: build with and without can_act. Expected: view tools only,
    or view plus act tools; every act tool except screen_close (own screen
    only) is approval-gated."""
    view = make_tools(manager, frames, workdir, can_act=False)
    act = make_tools(manager, frames, workdir, can_act=True)
    assert set(view) == VIEW_TOOLS == {"screen_capture", "screen_windows"}
    assert set(act) == VIEW_TOOLS | ACT_TOOLS
    assert ACT_TOOLS - {"screen_close"} <= GATED_TOOLS
    assert "screen_close" not in GATED_TOOLS
    assert not VIEW_TOOLS & GATED_TOOLS


async def test_launch_runs_app_on_virtual_display_in_workdir(tools, manager, workdir):
    """Condition: user DISPLAY/WAYLAND_DISPLAY set; launch the test client.
    Expected: it runs on the agent's display with cwd=workdir, no Wayland,
    and screen_windows reports its title and geometry."""
    result, log, win = await launch_client(tools, workdir)

    name = manager.get("a1").name
    assert result == {"pid": result["pid"], "display": name}
    assert log.read_text().splitlines()[0] == f"env {name} None cwd={workdir}"
    assert (win["x"], win["y"], win["width"], win["height"]) == (50, 60, 300, 200)
    assert isinstance(win["id"], int)


async def test_capture_returns_png_and_stores_frame(tools, frames, bus, workdir):
    """Condition: a white 300x200 window at (50, 60) on a black screen.
    Expected: a 1280x800 PNG showing it, a stored frame and a screen.frame event."""
    await launch_client(tools, workdir)

    text, img = _image(await call(tools, "screen_capture"))

    assert img.size == (1280, 800)
    assert img.getpixel((60, 70))[:3] == (255, 255, 255)
    assert img.getpixel((10, 10))[:3] == (0, 0, 0)
    assert "1280x800" in text
    assert "image pixels" in text
    frame_id = bus.events[-1][2]["frame_id"]
    assert bus.events[-1] == (
        "s1",
        "screen.frame",
        {"frame_id": frame_id, "width": 1280, "height": 800},
        "a1",
    )
    assert frames.latest("s1") == frames.path(frame_id)


async def test_capture_of_a_window_is_a_zoomed_crop_with_offset(tools, workdir):
    """Condition: capture by window id; then an unknown id.
    Expected: the 300x200 window zoomed 4x to 1200x800, text states the (50, 60)
    offset and the zoom; an error for the unknown id."""
    _, _, win = await launch_client(tools, workdir)

    text, img = _image(await call(tools, "screen_capture", window_id=win["id"]))
    missing = await call(tools, "screen_capture", window_id=0x7FFFFFF)

    assert img.size == (1200, 800)
    assert img.getpixel((600, 400))[:3] == (255, 255, 255)
    assert "(50, 60)" in text
    assert "zoomed 4x" in text
    assert "error" in missing


async def test_capture_of_a_region_is_zoomed_for_detail(tools, workdir):
    """Condition: capture a 100x100 region at (40, 50) holding the window corner.
    Expected: a 400x400 image (zoom 4x): black outside the window, white inside;
    text states the offset and zoom."""
    await launch_client(tools, workdir)

    text, img = _image(
        await call(tools, "screen_capture", x=40, y=50, width=100, height=100)
    )

    assert img.size == (400, 400)
    assert img.getpixel((10, 10))[:3] == (0, 0, 0)
    assert img.getpixel((200, 200))[:3] == (255, 255, 255)
    assert "(40, 50)" in text
    assert "zoomed 4x" in text


@pytest.mark.parametrize(
    "args",
    [
        {"x": 10},
        {"x": 0, "y": 0, "width": 0, "height": 10},
        {"x": 1270, "y": 0, "width": 100, "height": 10},
        {"window_id": 1, "x": 0, "y": 0, "width": 10, "height": 10},
    ],
)
async def test_capture_region_rejects_bad_input(tools, workdir, args):
    """Condition: partial region, empty size, off-screen region, window plus region.
    Expected: an error result, no image."""
    await launch_client(tools, workdir)

    result = await call(tools, "screen_capture", **args)

    assert "error" in result


async def test_click_reaches_app_and_returns_frame(tools, workdir):
    """Condition: single left click, then a double right click.
    Expected: button presses at those coordinates and an image result."""
    _, log, _ = await launch_client(tools, workdir)

    result = await call(tools, "screen_click", x=100, y=120)
    await call(tools, "screen_click", x=110, y=130, button=3, double=True)

    assert _image(result)[1].size == (1280, 800)
    assert await _settled(log, "button ", 3) == [
        ["1", "100", "120"],
        ["3", "110", "130"],
        ["3", "110", "130"],
    ]


async def test_type_and_key_reach_focused_app(tools, workdir):
    """Condition: click into the window, type text (shifted and non-ASCII
    chars), then ctrl+s and Return. Expected: the app receives each key."""
    _, log, _ = await launch_client(tools, workdir)
    await call(tools, "screen_click", x=100, y=120)

    await call(tools, "screen_type", text="Hi there!é")
    await call(tools, "screen_key", combo="ctrl+s")
    await call(tools, "screen_key", combo="Return")

    keys = await _settled(log, "key ", 12)
    assert typed(log).startswith("Hi there!é")
    assert keys[-2][0] == str(ord("s"))
    assert int(keys[-2][1]) & 4
    assert keys[-1][0] == str(0xFF0D)


async def test_scroll_sends_wheel_buttons(tools, workdir):
    """Condition: scroll down 2, then up 1. Expected: buttons 5, 5, 4."""
    _, log, _ = await launch_client(tools, workdir)

    await call(tools, "screen_scroll", x=100, y=120, dy=2)
    await call(tools, "screen_scroll", x=100, y=120, dy=-1)

    presses = await _settled(log, "button ", 3)
    assert [p[0] for p in presses] == ["5", "5", "4"]


@pytest.mark.parametrize(
    ("name", "kwargs"),
    [
        ("screen_click", {"x": 5000, "y": 10}),
        ("screen_click", {"x": 10, "y": 10, "button": 9}),
        ("screen_key", {"combo": "ctrl+nosuchkey"}),
        ("screen_launch", {"command": "  "}),
    ],
)
async def test_invalid_input_returns_error(tools, name, kwargs):
    """Condition: out-of-bounds click, bad button, unknown key, empty command.
    Expected: an error result, no exception."""
    assert "error" in await call(tools, name, **kwargs)


async def test_downscaled_capture_maps_clicks_to_screen(tmp_path, frames, workdir):
    """Condition: a 2560x1600 display. Expected: 1280x800 images, and a click
    at image (100, 120) lands at screen (200, 240)."""
    manager = DisplayManager(tmp_path / "big", size=(2560, 1600))
    try:
        tools = make_tools(manager, frames, workdir)
        _, log, _ = await launch_client(tools, workdir)

        text, img = _image(await call(tools, "screen_capture"))
        await call(tools, "screen_click", x=100, y=120)

        assert img.size == (1280, 800)
        assert "2560x1600" in text
        assert await _settled(log, "button ", 1) == [["1", "200", "240"]]
    finally:
        manager.stop_all()


async def test_tools_report_display_failure(tmp_path, frames, workdir):
    """Condition: Xvfb cannot start. Expected: tools return an error."""
    manager = DisplayManager(tmp_path / "data", xvfb="false")
    tools = make_tools(manager, frames, workdir)
    assert "could not start" in (await call(tools, "screen_capture"))["error"]
    assert "error" in await call(tools, "screen_windows")


async def test_type_empty_text_explains_how_to_clear_a_field(tools):
    """Condition: screen_type with empty text (an agent trying to clear a field).
    Expected: an error that names the key combo that clears a field."""
    result = await call(tools, "screen_type", text="")
    assert "ctrl+a" in result["error"]


async def test_each_agent_has_its_own_screen(manager, frames, workdir, bus):
    """Condition: agent a1 launches an app; agent a2 of the same session lists
    windows and captures. Expected: a2 does not see a1's window, the displays
    differ, and a2's frame event is tagged with a2."""
    one = make_tools(manager, frames, workdir, agent_id="a1")
    two = make_tools(manager, frames, workdir, agent_id="a2")
    await launch_client(one, workdir, title="Only A1")

    names = [w["name"] for w in (await call(two, "screen_windows"))["windows"]]
    await call(two, "screen_capture")

    assert "Only A1" not in names
    assert manager.get("a1").name != manager.get("a2").name
    assert bus.events[-1][3] == "a2"


async def test_windows_past_the_screen_edge_are_moved_on_screen(tools, workdir):
    """Condition: an app opens a 600x300 window at (1000, 700) on the 1280x800
    screen. Expected: screen_windows reports it moved fully on screen, same size."""
    command = f"X_CLIENT_GEOMETRY=1000,700,600,300 {client_command('Edge App')}"
    await call(tools, "screen_launch", command=command)

    async def edge():
        listed = (await call(tools, "screen_windows"))["windows"]
        win = next((w for w in listed if w["name"] == "Edge App"), None)
        return win if win and win["x"] == 680 else None

    win = await wait_for(edge)
    assert (win["x"], win["y"], win["width"], win["height"]) == (680, 500, 600, 300)


async def test_screen_close_removes_the_window(tools, workdir):
    """Condition: an app window is open; screen_close it.
    Expected: the window is gone from screen_windows; an unknown id is an error."""
    _, _, win = await launch_client(tools, workdir, title="Closable")

    await call(tools, "screen_close", window_id=win["id"])

    async def gone():
        names = [w["name"] for w in (await call(tools, "screen_windows"))["windows"]]
        return "Closable" not in names

    await wait_for(gone)
    assert "error" in await call(tools, "screen_close", window_id=999999)
