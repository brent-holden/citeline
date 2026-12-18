"""Top-of-screen drop-down placement.

GNOME on Wayland doesn't let clients position windows or keep them above
others, so the drop-down runs through XWayland: as an X11 window of type
_NET_WM_WINDOW_TYPE_DOCK, Mutter places it exactly where it asks (including
partly above the screen, which the slide animation needs) and keeps it on
top. libX11 is driven through ctypes, so there are no extra dependencies.

The geometry and easing helpers are pure functions so they're testable
without a display.
"""

import ctypes
import ctypes.util
import os
from dataclasses import dataclass

SLIDE_MS = 220


@dataclass(frozen=True)
class DropPosition:
    """Device-pixel X11 coordinates for the drop-down."""

    x: int
    shown_y: int
    hidden_y: int


def drop_position(
    monitor_x: float,
    monitor_width: float,
    workarea_top: float,
    scale: int,
    width: float,
    height: float,
    offset: float = 0.0,
) -> DropPosition:
    """Where to put a width x height (logical px) panel on a monitor.

    Centred horizontally on the monitor (shifted by `offset` logical px, e.g.
    to sit under an off-centre webcam, but never off the monitor), its top
    edge flush with the bottom of the top bar (the work area's top); hidden,
    it sits just above that line. Inputs are GDK logical pixels; the result
    is X11 device pixels.
    """
    left = monitor_x + (monitor_width - width) / 2 + offset
    left = max(monitor_x, min(left, monitor_x + monitor_width - width))
    x = left * scale
    shown_y = workarea_top * scale
    return DropPosition(
        x=round(x), shown_y=round(shown_y), hidden_y=round(shown_y - height * scale)
    )


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def slide_y(start_y: int, end_y: int, elapsed_ms: float, duration_ms: float = SLIDE_MS) -> int:
    """Y position elapsed_ms into a slide from start_y to end_y."""
    if duration_ms <= 0:
        return end_y
    return round(start_y + (end_y - start_y) * ease_out_cubic(elapsed_ms / duration_ms))


def want_x11_backend(env=os.environ) -> bool:
    """True when the drop-down needs XWayland (a Wayland session with X11 available).

    Respects an explicit GDK_BACKEND from the user.
    """
    if env.get("GDK_BACKEND"):
        return False
    return env.get("XDG_SESSION_TYPE") == "wayland" and bool(env.get("DISPLAY"))


class X11:
    """Minimal libX11 bindings for placing one of our own windows."""

    def __init__(self) -> None:
        path = ctypes.util.find_library("X11") or "libX11.so.6"
        lib = ctypes.CDLL(path)
        vp, ul = ctypes.c_void_p, ctypes.c_ulong
        lib.XOpenDisplay.restype = vp
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XInternAtom.restype = ul
        lib.XInternAtom.argtypes = [vp, ctypes.c_char_p, ctypes.c_int]
        lib.XChangeProperty.argtypes = [vp, ul, ul, ul, ctypes.c_int, ctypes.c_int, vp, ctypes.c_int]
        lib.XMoveWindow.argtypes = [vp, ul, ctypes.c_int, ctypes.c_int]
        lib.XFlush.argtypes = [vp]
        lib.XDefaultRootWindow.restype = ul
        lib.XDefaultRootWindow.argtypes = [vp]
        ip, up = ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint)
        lib.XQueryPointer.argtypes = [vp, ul, ctypes.POINTER(ul), ctypes.POINTER(ul), ip, ip, ip, ip, up]
        self._lib = lib
        self._dpy = lib.XOpenDisplay(None)
        if not self._dpy:
            raise OSError("cannot open X display")

    def _atom(self, name: str) -> int:
        return self._lib.XInternAtom(self._dpy, name.encode(), 0)

    def _set_atoms(self, xid: int, prop: str, names) -> None:
        values = (ctypes.c_ulong * len(names))(*[self._atom(n) for n in names])
        self._lib.XChangeProperty(
            self._dpy, xid, self._atom(prop), self._atom("ATOM"), 32, 0, values, len(names)
        )

    def make_overlay(self, xid: int) -> None:
        """Dock type: Mutter honours our position and stacks us above windows."""
        self._set_atoms(xid, "_NET_WM_WINDOW_TYPE", ["_NET_WM_WINDOW_TYPE_DOCK"])
        self._set_atoms(
            xid,
            "_NET_WM_STATE",
            ["_NET_WM_STATE_ABOVE", "_NET_WM_STATE_STICKY",
             "_NET_WM_STATE_SKIP_TASKBAR", "_NET_WM_STATE_SKIP_PAGER"],
        )
        self.flush()

    def move(self, xid: int, x: int, y: int) -> None:
        self._lib.XMoveWindow(self._dpy, xid, int(x), int(y))
        self.flush()

    def pointer(self):
        """Global pointer position in device pixels, or None if unknown."""
        root = self._lib.XDefaultRootWindow(self._dpy)
        r, c = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy, mask = (ctypes.c_int(), ctypes.c_int(), ctypes.c_int(),
                                ctypes.c_int(), ctypes.c_uint())
        ok = self._lib.XQueryPointer(self._dpy, root, ctypes.byref(r), ctypes.byref(c),
                                     ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx),
                                     ctypes.byref(wy), ctypes.byref(mask))
        return (rx.value, ry.value) if ok else None

    def flush(self) -> None:
        self._lib.XFlush(self._dpy)
