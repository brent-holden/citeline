"""Top-of-screen drop-down placement.

GNOME on Wayland doesn't let clients position windows or keep them above
others, so the drop-down runs through XWayland: as an X11 window of type
_NET_WM_WINDOW_TYPE_DOCK, Mutter places it exactly where it asks (including
partly above the screen, which the slide animation needs) and keeps it on
top. libX11 is driven through ctypes, so there are no extra dependencies.
It also reads the work area (below the top bar) from the root window
itself, because GTK deprecated its X11 API in 4.18 and GTK 5 is expected
to drop the X11 backend; docs/wayland.md has the plan for after that.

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


def monitor_workarea(geometry, workareas, scale: int):
    """The part of a monitor that isn't covered by panels such as GNOME's top bar.

    `geometry` is the monitor's (x, y, width, height) in GDK logical pixels;
    `workareas` are (x, y, width, height) rectangles in X11 root (device)
    pixels, as the window manager publishes them: one per monitor
    (_GTK_WORKAREAS_D<n>) or a single EWMH _NET_WORKAREA for the whole
    screen. The rectangle overlapping the monitor most, clipped to the
    monitor, is returned in logical pixels; with none overlapping, the
    monitor's own geometry. Same rules as GdkX11.X11Monitor.get_workarea.
    """
    mx, my, mw, mh = geometry
    scale = max(1, int(scale))
    best, best_area = None, 0
    for wx, wy, ww, wh in workareas:
        wx, wy, ww, wh = wx // scale, wy // scale, ww // scale, wh // scale
        left, top = max(mx, wx), max(my, wy)
        right, bottom = min(mx + mw, wx + ww), min(my + mh, wy + wh)
        area = max(0, right - left) * max(0, bottom - top)
        if area > best_area:
            best, best_area = (left, top, right - left, bottom - top), area
    return best or (mx, my, mw, mh)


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


_XA_CARDINAL = 6  # predefined atom (X11/Xatom.h)


def _int32(value: int) -> int:
    """A CARD32 from Xlib's unsigned long, read as signed (EWMH coordinates can be)."""
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value & 0x80000000 else value


def _rects(values):
    """Flat [x, y, w, h, x, y, w, h, ...] -> [(x, y, w, h), ...], ignoring a ragged tail."""
    return [tuple(values[i:i + 4]) for i in range(0, len(values) - 3, 4)]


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
        lib.XGetWindowProperty.argtypes = [
            vp, ul, ul, ctypes.c_long, ctypes.c_long, ctypes.c_int, ul,
            ctypes.POINTER(ul), ip, ctypes.POINTER(ul), ctypes.POINTER(ul), ctypes.POINTER(vp),
        ]
        lib.XFree.argtypes = [vp]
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

    def _root_cardinals(self, prop: str):
        """A 32-bit CARDINAL[] property of the root window as ints, or None if unset."""
        atom = self._lib.XInternAtom(self._dpy, prop.encode(), 1)  # only if it exists
        if not atom:
            return None
        root = self._lib.XDefaultRootWindow(self._dpy)
        actual_type, actual_format = ctypes.c_ulong(), ctypes.c_int()
        nitems, after, data = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        status = self._lib.XGetWindowProperty(
            self._dpy, root, atom, 0, 4096, 0, _XA_CARDINAL,
            ctypes.byref(actual_type), ctypes.byref(actual_format),
            ctypes.byref(nitems), ctypes.byref(after), ctypes.byref(data),
        )
        try:
            if status != 0 or actual_format.value != 32 or not data.value:
                return None
            # Xlib hands format-32 data back as an array of C longs.
            values = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
            return [_int32(values[i]) for i in range(nitems.value)]
        finally:
            if data.value:
                self._lib.XFree(data)

    def workareas(self):
        """Work areas (x, y, width, height) in root (device) pixels; [] if unknown.

        Mutter (and GTK, which reads the same property) publishes one per
        monitor as _GTK_WORKAREAS_D<desktop>; otherwise the EWMH
        _NET_WORKAREA gives one rectangle for the whole screen. Feed the
        result to monitor_workarea().
        """
        desktop = (self._root_cardinals("_NET_CURRENT_DESKTOP") or [0])[0]
        per_monitor = self._root_cardinals(f"_GTK_WORKAREAS_D{desktop}")
        if per_monitor:
            return _rects(per_monitor)
        screen = self._root_cardinals("_NET_WORKAREA") or []
        return _rects(screen[4 * desktop:4 * desktop + 4])

    def flush(self) -> None:
        self._lib.XFlush(self._dpy)
