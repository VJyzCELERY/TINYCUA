"""Tiny X client for CUA tests: a titled window that logs input to a file.

Usage: ``python x_client.py <log-file> <title>`` (``X_CLIENT_GEOMETRY=x,y,w,h``
optionally sets the window rectangle). Writes ``env DISPLAY
WAYLAND_DISPLAY`` once, then one line per key press (``key <keysym> <state>``)
and button press (``button <n> <x> <y>``).
"""

import os
import sys
from pathlib import Path

from Xlib import X, display

MASK = X.KeyPressMask | X.ButtonPressMask | X.ExposureMask


def main() -> None:
    log = Path(sys.argv[1])
    d = display.Display()
    screen = d.screen()
    x, y, w, h = map(
        int, os.environ.get("X_CLIENT_GEOMETRY", "50,60,300,200").split(",")
    )
    win = screen.root.create_window(
        x,
        y,
        w,
        h,
        0,
        screen.root_depth,
        background_pixel=screen.white_pixel,
        event_mask=MASK,
    )
    win.set_wm_name(sys.argv[2])
    win.map()
    d.sync()
    env = f"{os.environ.get('DISPLAY')} {os.environ.get('WAYLAND_DISPLAY')}"
    with log.open("a", buffering=1) as out:
        out.write(f"env {env} cwd={Path.cwd()}\n")
        while True:
            ev = d.next_event()
            if ev.type == X.MappingNotify:
                d.refresh_keyboard_mapping(ev)
            elif ev.type == X.KeyPress:
                index = 1 if ev.state & X.ShiftMask else 0
                sym = d.keycode_to_keysym(ev.detail, index)
                out.write(f"key {sym} {ev.state}\n")
            elif ev.type == X.ButtonPress:
                out.write(f"button {ev.detail} {ev.root_x} {ev.root_y}\n")


if __name__ == "__main__":
    main()
