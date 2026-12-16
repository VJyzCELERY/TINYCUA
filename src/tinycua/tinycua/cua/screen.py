"""Synchronous X operations on one display connection: capture, list, input.

Input is synthesized with the XTEST extension. Callers pass screen pixel
coordinates; mapping from (possibly downscaled) image pixels is done by the
tools layer.
"""

from __future__ import annotations

import time
from typing import Any

from PIL import Image
from Xlib import XK, X
from Xlib import display as xdisplay
from Xlib import error as xerror
from Xlib.ext import xtest
from Xlib.protocol import event as xevent

MAX_WIDTH = 1280
_ALIASES = {
    "ctrl": "Control_L",
    "control": "Control_L",
    "shift": "Shift_L",
    "alt": "Alt_L",
    "super": "Super_L",
    "win": "Super_L",
    "meta": "Super_L",
    "enter": "Return",
    "esc": "Escape",
    "del": "Delete",
    "backspace": "BackSpace",
    "pageup": "Prior",
    "pagedown": "Next",
}
_CHARS = {"\n": "Return", "\t": "Tab"}
_REMAP_SETTLE = 0.05


def scale_of(conn: xdisplay.Display) -> float:
    """Return screen pixels per image pixel (``>= 1``) for captures."""
    return max(1.0, conn.screen().width_in_pixels / MAX_WIDTH)


def grab(conn: xdisplay.Display) -> Image.Image:
    """Capture the whole screen, downscaled to at most ``MAX_WIDTH`` wide."""
    root = conn.screen().root
    geo = root.get_geometry()
    raw = root.get_image(0, 0, geo.width, geo.height, X.ZPixmap, 0xFFFFFFFF)
    img = Image.frombytes("RGB", (geo.width, geo.height), raw.data, "raw", "BGRX")
    scale = scale_of(conn)
    if scale > 1:
        size = (round(geo.width / scale), round(geo.height / scale))
        img = img.resize(size, Image.Resampling.LANCZOS)
    return img


def window_rect(conn: xdisplay.Display, window_id: int) -> tuple[int, int, int, int]:
    """Return ``(x, y, width, height)`` of a window in screen pixels.

    Raises:
        Xlib.error.XError: The window does not exist.
    """
    root = conn.screen().root
    win = conn.create_resource_object("window", window_id)
    geo = win.get_geometry()
    pos = root.translate_coords(win, 0, 0)
    return pos.x, pos.y, geo.width, geo.height


def fit_windows(conn: xdisplay.Display) -> None:
    """Move (and if needed shrink) top-level windows so each fits on the screen.

    Xvfb has no window manager, so apps place windows themselves and often
    leave edges off screen, where they cannot be seen or clicked.
    """
    scr = conn.screen()
    width, height = scr.width_in_pixels, scr.height_in_pixels
    for win in scr.root.query_tree().children:
        try:
            if win.get_attributes().map_state != X.IsViewable:
                continue
            geo = win.get_geometry()
            w, h = min(geo.width, width), min(geo.height, height)
            x, y = min(max(geo.x, 0), width - w), min(max(geo.y, 0), height - h)
            if (x, y, w, h) != (geo.x, geo.y, geo.width, geo.height):
                win.configure(x=x, y=y, width=w, height=h)
        except xerror.XError:
            continue  # destroyed meanwhile
    conn.sync()


def close_window(conn: xdisplay.Display, window_id: int) -> None:
    """Ask a top-level window to close (``WM_DELETE_WINDOW``), else disconnect its app.

    Raises:
        ValueError: ``window_id`` is not a shown top-level window.
    """
    if window_id not in {w["id"] for w in windows(conn)}:
        raise ValueError(f"no window {window_id}; see screen_windows")
    win = conn.create_resource_object("window", window_id)
    delete = conn.intern_atom("WM_DELETE_WINDOW")
    if delete in (win.get_wm_protocols() or []):
        protocols = conn.intern_atom("WM_PROTOCOLS")
        event = xevent.ClientMessage(
            window=win,
            client_type=protocols,
            data=(32, [delete, X.CurrentTime, 0, 0, 0]),
        )
        win.send_event(event)
    else:
        win.kill_client()
    conn.sync()


def windows(conn: xdisplay.Display) -> list[dict[str, Any]]:
    """Return the mapped top-level windows with title and geometry."""
    found = []
    for win in conn.screen().root.query_tree().children:
        try:
            if win.get_attributes().map_state != X.IsViewable:
                continue
            geo = win.get_geometry()
            name = _title(conn, win)
        except xerror.XError:
            continue  # destroyed while listing
        found.append(
            {
                "id": win.id,
                "name": name,
                "x": geo.x,
                "y": geo.y,
                "width": geo.width,
                "height": geo.height,
            }
        )
    return found


def _title(conn: xdisplay.Display, win: Any) -> str:
    """Return ``_NET_WM_NAME`` or ``WM_NAME`` of a window, or ``""``."""
    net = win.get_full_text_property(conn.intern_atom("_NET_WM_NAME"))
    name = net or win.get_wm_name()
    return name if isinstance(name, str) else ""


def click(conn: xdisplay.Display, x: int, y: int, button: int, count: int) -> None:
    """Move the pointer to ``(x, y)`` and press ``button`` ``count`` times."""
    xtest.fake_input(conn, X.MotionNotify, x=x, y=y)
    for _ in range(count):
        xtest.fake_input(conn, X.ButtonPress, button)
        xtest.fake_input(conn, X.ButtonRelease, button)
    conn.sync()


def key_combo(conn: xdisplay.Display, combo: str) -> None:
    """Press a ``+``-joined combo like ``ctrl+s`` and release in reverse.

    Raises:
        ValueError: Empty combo or unknown key name.
    """
    names = [part.strip() for part in combo.split("+")]
    if not all(names):
        raise ValueError(f"invalid key combo: {combo!r}")
    codes = [_keycode(conn, _keysym(name))[0] for name in names]
    for code in codes:
        xtest.fake_input(conn, X.KeyPress, code)
    for code in reversed(codes):
        xtest.fake_input(conn, X.KeyRelease, code)
    conn.sync()


def type_text(conn: xdisplay.Display, text: str) -> None:
    """Type ``text`` character by character (shift and unmapped chars handled)."""
    shift = _keycode(conn, XK.string_to_keysym("Shift_L"))[0]
    for char in text:
        sym = XK.string_to_keysym(_CHARS[char]) if char in _CHARS else _char_sym(char)
        found = _keycode(conn, sym)
        if found is None:
            _tap_remapped(conn, sym)
            continue
        code, shifted = found
        if shifted:
            xtest.fake_input(conn, X.KeyPress, shift)
        xtest.fake_input(conn, X.KeyPress, code)
        xtest.fake_input(conn, X.KeyRelease, code)
        if shifted:
            xtest.fake_input(conn, X.KeyRelease, shift)
    conn.sync()


def _keysym(name: str) -> int:
    """Resolve a key name (alias, X keysym name or single char) to a keysym."""
    if name.lower() in _ALIASES:
        return XK.string_to_keysym(_ALIASES[name.lower()])
    sym = XK.string_to_keysym(name) or XK.string_to_keysym(name.capitalize())
    if sym:
        return sym
    if len(name) == 1:
        return _char_sym(name)
    raise ValueError(f"unknown key: {name!r}")


def _char_sym(char: str) -> int:
    """Return the keysym of a character (Latin-1 direct, else Unicode keysym)."""
    point = ord(char)
    return point if 0x20 <= point <= 0xFF else 0x01000000 | point


def _keycode(conn: xdisplay.Display, sym: int) -> tuple[int, bool] | None:
    """Return ``(keycode, needs_shift)`` for a keysym on levels 0-1, or ``None``."""
    for code, index in conn.keysym_to_keycodes(sym):
        if index in (0, 1):
            return code, index == 1
    return None


def _tap_remapped(conn: xdisplay.Display, sym: int) -> None:
    """Type a keysym missing from the keymap by binding it to a spare keycode."""
    first = conn.display.info.min_keycode
    count = conn.display.info.max_keycode - first + 1
    mapping = conn.get_keyboard_mapping(first, count)
    spare = next(first + i for i, syms in enumerate(mapping) if not any(syms))
    width = len(mapping[0])
    conn.change_keyboard_mapping(spare, [(sym,) * width])
    conn.sync()
    time.sleep(_REMAP_SETTLE)  # let clients reload the keymap first
    xtest.fake_input(conn, X.KeyPress, spare)
    xtest.fake_input(conn, X.KeyRelease, spare)
    conn.sync()
    time.sleep(_REMAP_SETTLE)
    conn.change_keyboard_mapping(spare, [(X.NoSymbol,) * width])
    conn.sync()
