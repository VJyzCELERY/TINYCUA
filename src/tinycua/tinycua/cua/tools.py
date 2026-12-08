"""Agent tools for a session's virtual display.

View tools (``screen_capture``, ``screen_windows``) are for every role; act
tools (``screen_launch`` and XTEST input) are for the Task Executor and need
approval in ``ask`` sessions. Captures are at most 1280 pixels wide and all
coordinates the model sends are pixels of that image. Every full-screen
capture, including the one returned after each input action, is stored as a
frame.

Example:
    >>> tools = screen_tools(displays, session_id, workdir, frames, can_act=True)
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Awaitable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image
from tinycua_sdk import ContentPart, FileAttachment, Tool, tool
from Xlib import error as xerror

from tinycua.cua import screen
from tinycua.cua.display import DisplayError, DisplayManager
from tinycua.cua.frames import FrameStore

VIEW_TOOLS = frozenset({"screen_capture", "screen_windows"})
ACT_TOOLS = frozenset(
    {"screen_launch", "screen_click", "screen_type", "screen_key", "screen_scroll"}
)
_SETTLE = 0.3
_MAX_TEXT = 2000
_MAX_SCROLL = 50


@dataclass
class _Screen:
    """One session's display, as seen by its tools."""

    manager: DisplayManager
    session_id: str
    workdir: Path
    frames: FrameStore

    async def run(self, work: Awaitable[dict]) -> dict:
        """Await a tool body, turning expected failures into error results."""
        try:
            return await work
        except (DisplayError, ValueError, xerror.XError) as exc:
            return {"error": str(exc)}

    async def capture(self, window_id: int | None = None) -> dict:
        """Capture the screen (stored as a frame) or crop one window."""
        conn = (await self.manager.ensure(self.session_id)).conn
        img = screen.grab(conn)
        if window_id is not None:
            return self._window(conn, img, window_id)
        frame_id = await self.frames.save(self.session_id, _png(img), *img.size)
        full = conn.screen()
        text = (
            f"Screen {full.width_in_pixels}x{full.height_in_pixels} shown as a"
            f" {img.width}x{img.height} image (frame {frame_id}). Coordinates for"
            " screen_click and screen_scroll are image pixels of this image."
        )
        return _image_result(text, img, f"{frame_id}.png")

    def _window(self, conn: Any, img: Image.Image, window_id: int) -> dict:
        """Crop the downscaled screen image to one window."""
        scale = screen.scale_of(conn)
        x, y, w, h = screen.window_rect(conn, window_id)
        box = [round(x / scale), round(y / scale)]
        box += [round((x + w) / scale), round((y + h) / scale)]
        box = [max(0, min(v, lim)) for v, lim in zip(box, img.size * 2, strict=True)]
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError(f"window {window_id} is off screen")
        crop = img.crop(tuple(box))
        text = (
            f"Window {window_id} as a {crop.width}x{crop.height} image at offset"
            f" ({box[0]}, {box[1]}) of the {img.width}x{img.height} screen image."
            " Add the offset for screen_click and screen_scroll coordinates."
        )
        return _image_result(text, crop, f"window-{window_id}.png")

    async def windows(self) -> dict:
        """List top-level windows."""
        conn = (await self.manager.ensure(self.session_id)).conn
        return {"windows": screen.windows(conn)}

    async def launch(self, command: str) -> dict:
        """Start an app on the display."""
        if not command.strip():
            raise ValueError("command is empty")
        disp = await self.manager.ensure(self.session_id)
        return {"pid": disp.launch(command, self.workdir), "display": disp.name}

    async def point(self, x: int, y: int) -> tuple[Any, int, int]:
        """Return the connection and screen pixels of image pixel ``(x, y)``."""
        conn = (await self.manager.ensure(self.session_id)).conn
        scale = screen.scale_of(conn)
        full = conn.screen()
        width, height = full.width_in_pixels, full.height_in_pixels
        if not (0 <= x < round(width / scale) and 0 <= y < round(height / scale)):
            raise ValueError(f"({x}, {y}) is outside the screen image")
        return conn, min(int(x * scale), width - 1), min(int(y * scale), height - 1)

    async def click(self, x: int, y: int, button: int, double: bool) -> dict:
        """Click ``button`` (once or twice) at image pixel ``(x, y)``."""
        if button not in (1, 2, 3):
            raise ValueError("button must be 1, 2 or 3")
        conn, sx, sy = await self.point(x, y)
        screen.click(conn, sx, sy, button, 2 if double else 1)
        return await self.after_input()

    async def type(self, text: str) -> dict:
        """Type ``text`` into the focused window."""
        if not text or len(text) > _MAX_TEXT:
            raise ValueError(f"text must be 1-{_MAX_TEXT} characters")
        screen.type_text((await self.manager.ensure(self.session_id)).conn, text)
        return await self.after_input()

    async def key(self, combo: str) -> dict:
        """Press a key combo."""
        screen.key_combo((await self.manager.ensure(self.session_id)).conn, combo)
        return await self.after_input()

    async def scroll(self, x: int, y: int, dy: int) -> dict:
        """Turn the wheel ``dy`` steps (positive is down) at image pixel ``(x, y)``."""
        if not 0 < abs(dy) <= _MAX_SCROLL:
            raise ValueError(f"dy must be 1-{_MAX_SCROLL} steps up or down")
        conn, sx, sy = await self.point(x, y)
        screen.click(conn, sx, sy, 5 if dy > 0 else 4, abs(dy))
        return await self.after_input()

    async def after_input(self) -> dict:
        """Let the app react, then return a fresh capture."""
        await asyncio.sleep(_SETTLE)
        return await self.capture()


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _image_result(text: str, img: Image.Image, name: str) -> dict:
    """Build the text + PNG content parts the SDK sends to the model."""
    attachment = FileAttachment.from_bytes(_png(img), "image/png", name)
    return {
        "content": [
            ContentPart(type="text", text=text),
            ContentPart(type="file", file=attachment),
        ]
    }


def screen_tools(
    manager: DisplayManager,
    session_id: str,
    workdir: Path,
    frames: FrameStore,
    *,
    can_act: bool,
) -> list[Tool]:
    """Return the screen tools of one session.

    Args:
        manager: Display manager (displays start lazily on first use).
        session_id: Session whose display the tools use.
        workdir: Working directory of launched apps.
        frames: Store for captured frames.
        can_act: Include ``screen_launch`` and the input tools.

    Returns:
        ``screen_capture`` and ``screen_windows``, plus the act tools.
    """
    s = _Screen(manager, session_id, Path(workdir), frames)
    view = _view_tools(s)
    return [*view, *_act_tools(s)] if can_act else view


def _view_tools(s: _Screen) -> list[Tool]:
    @tool(name="screen_capture")
    async def screen_capture(window_id: int | None = None) -> dict:
        """Take a screenshot of the virtual display (PNG, max 1280 px wide).

        Args:
            window_id: Crop to this window id from screen_windows; omit for
                the whole screen.
        """
        return await s.run(s.capture(window_id))

    @tool(name="screen_windows")
    async def screen_windows() -> dict:
        """List visible top-level windows: id, name, x, y, width, height.

        Geometry is in screen pixels (equal to image pixels unless the
        screenshot says it was scaled).
        """
        return await s.run(s.windows())

    return [screen_capture, screen_windows]


def _act_tools(s: _Screen) -> list[Tool]:
    @tool(name="screen_launch")
    async def screen_launch(command: str) -> dict:
        """Start a GUI app on the virtual display (detached, in the session dir).

        Args:
            command: Shell command line, e.g. ``gedit notes.txt``.
        """
        return await s.run(s.launch(command))

    @tool(name="screen_click")
    async def screen_click(x: int, y: int, button: int = 1, double: bool = False):
        """Click at image pixel (x, y) and return a new screenshot.

        Args:
            x: Horizontal pixel in the screenshot.
            y: Vertical pixel in the screenshot.
            button: 1 left, 2 middle, 3 right.
            double: Double-click.
        """
        return await s.run(s.click(x, y, button, double))

    @tool(name="screen_type")
    async def screen_type(text: str) -> dict:
        """Type text into the focused window and return a new screenshot.

        Args:
            text: Text to type (max 2000 characters; newline presses Return).
        """
        return await s.run(s.type(text))

    @tool(name="screen_key")
    async def screen_key(combo: str) -> dict:
        """Press a key or combo and return a new screenshot.

        Args:
            combo: Key names joined by ``+``, e.g. ``ctrl+s``, ``Return``,
                ``alt+F4``, ``shift+Tab``.
        """
        return await s.run(s.key(combo))

    @tool(name="screen_scroll")
    async def screen_scroll(x: int, y: int, dy: int) -> dict:
        """Scroll the mouse wheel at image pixel (x, y); return a new screenshot.

        Args:
            x: Horizontal pixel in the screenshot.
            y: Vertical pixel in the screenshot.
            dy: Wheel steps: positive scrolls down, negative up (max 50).
        """
        return await s.run(s.scroll(x, y, dy))

    return [screen_launch, screen_click, screen_type, screen_key, screen_scroll]
