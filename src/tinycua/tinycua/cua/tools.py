"""Agent tools for an agent's own virtual display.

View tools (``screen_capture``, ``screen_windows``) and act tools
(``screen_launch`` and XTEST input) are for every role; act tools need
approval in ``ask`` sessions. A sandboxed agent's ``screen_launch`` runs the
app inside that agent's bwrap sandbox. Captures are at most 1280 pixels wide and all
coordinates the model sends are pixels of that image. Every full-screen
capture, including the one returned after each input action, is stored as a
frame.

Example:
    >>> tools = screen_tools(
    ...     displays, session_id, workdir, frames, agent_id=aid, can_act=True
    ... )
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
from tinycua.cua.display import Display, DisplayError, DisplayManager
from tinycua.cua.frames import FrameStore
from tinycua.tools.workspace import Workspace

VIEW_TOOLS = frozenset({"screen_capture", "screen_windows"})
ACT_TOOLS = frozenset(
    {
        "screen_launch",
        "screen_click",
        "screen_type",
        "screen_key",
        "screen_scroll",
        "screen_close",
    }
)
_SETTLE = 0.3
_MAX_TEXT = 2000
_MAX_SCROLL = 50
_MAX_ZOOM = 4
_SANDBOX_NOTE = (
    "The app runs inside your sandbox: it sees your sandbox view of the files,"
    " its writes stay in your sandbox (the user's files did not change) and"
    " /tmp is private."
)


@dataclass
class _Screen:
    """One agent's display, as seen by its tools."""

    manager: DisplayManager
    session_id: str
    agent_id: str
    workdir: Path
    frames: FrameStore
    sandbox: Workspace | None = None

    async def display(self) -> Display:
        """Return this agent's display, starting it on first use."""
        return await self.manager.ensure(self.agent_id, session_id=self.session_id)

    async def run(self, work: Awaitable[dict]) -> dict:
        """Await a tool body, turning expected failures into error results."""
        try:
            return await work
        except (DisplayError, ValueError, xerror.XError) as exc:
            return {"error": str(exc)}

    async def capture(
        self, window_id: int | None = None, region: _Region | None = None
    ) -> dict:
        """Capture the screen (stored as a frame), or a zoomed window or region."""
        if window_id is not None and region is not None:
            raise ValueError("give window_id or a region, not both")
        conn = (await self.display()).conn
        screen.fit_windows(conn)
        img = screen.grab(conn)
        if window_id is not None:
            return self._window(conn, img, window_id)
        if region is not None:
            return _zoomed(img, region.box(img.size), "region")
        frame_id = await self.frames.save(
            self.session_id, self.agent_id, _png(img), *img.size
        )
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
        return _zoomed(img, tuple(box), f"window-{window_id}")

    async def windows(self) -> dict:
        """List top-level windows (moved on screen first)."""
        conn = (await self.display()).conn
        screen.fit_windows(conn)
        return {"windows": screen.windows(conn)}

    async def close(self, window_id: int) -> dict:
        """Close one window."""
        screen.close_window((await self.display()).conn, window_id)
        await asyncio.sleep(_SETTLE)
        return {"closed": window_id}

    async def launch(self, command: str) -> dict:
        """Start an app on the display."""
        if not command.strip():
            raise ValueError("command is empty")
        disp = await self.display()
        pid = disp.launch(command, self.workdir, self.sandbox)
        result: dict[str, Any] = {"pid": pid, "display": disp.name}
        if self.sandbox is not None:
            result["sandbox"] = _SANDBOX_NOTE
        return result

    async def point(self, x: int, y: int) -> tuple[Any, int, int]:
        """Return the connection and screen pixels of image pixel ``(x, y)``."""
        conn = (await self.display()).conn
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
        if not text:
            raise ValueError(
                "text is empty; to clear a field use screen_key ctrl+a, "
                "then screen_key BackSpace"
            )
        if len(text) > _MAX_TEXT:
            raise ValueError(f"text must be 1-{_MAX_TEXT} characters")
        screen.type_text((await self.display()).conn, text)
        return await self.after_input()

    async def key(self, combo: str) -> dict:
        """Press a key combo."""
        screen.key_combo((await self.display()).conn, combo)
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


@dataclass
class _Region:
    """A capture region in screen-image pixels."""

    x: int
    y: int
    width: int
    height: int

    @classmethod
    def of(
        cls, x: int | None, y: int | None, w: int | None, h: int | None
    ) -> _Region | None:
        """Return a region, None when all parts are omitted.

        Raises:
            ValueError: If only some parts are given.
        """
        parts = (x, y, w, h)
        if all(v is None for v in parts):
            return None
        if any(v is None for v in parts):
            raise ValueError("a region needs x, y, width and height")
        return cls(*parts)

    def box(self, size: tuple[int, int]) -> tuple[int, int, int, int]:
        """Return the crop box inside an image of ``size``.

        Raises:
            ValueError: If the region is empty or not fully on the image.
        """
        right, bottom = self.x + self.width, self.y + self.height
        if self.width <= 0 or self.height <= 0:
            raise ValueError("region width and height must be positive")
        if self.x < 0 or self.y < 0 or right > size[0] or bottom > size[1]:
            raise ValueError(f"region is outside the {size[0]}x{size[1]} screen image")
        return self.x, self.y, right, bottom


def _zoomed(img: Image.Image, box: tuple[int, int, int, int], name: str) -> dict:
    """Crop ``box`` and enlarge it by a whole factor (max 4x) within the image size.

    A bigger image gives a vision model more detail on a small area.
    """
    crop = img.crop(box)
    fit = min(img.width // crop.width, img.height // crop.height)
    zoom = max(1, min(_MAX_ZOOM, fit))
    if zoom > 1:
        size = (crop.width * zoom, crop.height * zoom)
        crop = crop.resize(size, Image.Resampling.LANCZOS)
    label = name.replace("-", " ").capitalize()
    text = (
        f"{label} at offset ({box[0]}, {box[1]}) of the {img.width}x{img.height}"
        f" screen image, zoomed {zoom}x to a {crop.width}x{crop.height} image."
        f" For screen_click and screen_scroll use offset + image pixel / {zoom}."
    )
    return _image_result(text, crop, f"{name}.png")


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
    agent_id: str,
    can_act: bool,
    sandbox: Workspace | None = None,
) -> list[Tool]:
    """Return the screen tools of one session.

    Args:
        manager: Display manager (displays start lazily on first use).
        session_id: The agent's session (frames and events are filed under it).
        agent_id: The agent whose own display the tools use.
        workdir: Working directory of launched apps.
        frames: Store for captured frames.
        can_act: Include ``screen_launch`` and the input tools.
        sandbox: The agent's sandboxed workspace; ``screen_launch`` then runs
            apps inside that sandbox instead of on the host.

    Returns:
        ``screen_capture`` and ``screen_windows``, plus the act tools.
    """
    s = _Screen(manager, session_id, agent_id, Path(workdir), frames, sandbox)
    view = _view_tools(s)
    return [*view, *_act_tools(s)] if can_act else view


def _view_tools(s: _Screen) -> list[Tool]:
    @tool(name="screen_capture")
    async def screen_capture(
        window_id: int | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> dict:
        """Take a screenshot of the virtual display (PNG, max 1280 px wide).

        A window or region is zoomed in (up to 4x) to show small details;
        capture the whole screen first, then zoom into the part to check.

        Args:
            window_id: Crop to this window id from screen_windows.
            x: Region left, in pixels of the whole-screen image.
            y: Region top, in pixels of the whole-screen image.
            width: Region width in pixels.
            height: Region height in pixels.
        """

        async def body() -> dict:
            return await s.capture(window_id, _Region.of(x, y, width, height))

        return await s.run(body())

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
        """Start a GUI app on your virtual display (detached, in the session dir).

        Launch a browser once and reuse its window (ctrl+l, type the URL,
        Return; F5 reloads) instead of launching it again; close windows you
        no longer need with screen_close. If you are sandboxed, the app runs
        inside your sandbox and sees your sandbox view of the files.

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

    @tool(name="screen_close")
    async def screen_close(window_id: int) -> dict:
        """Close a window on your screen (ids from screen_windows).

        Args:
            window_id: Window id from screen_windows.
        """
        return await s.run(s.close(window_id))

    return [
        screen_launch,
        screen_click,
        screen_type,
        screen_key,
        screen_scroll,
        screen_close,
    ]
