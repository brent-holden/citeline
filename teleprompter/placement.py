"""Where the drop-down sits and how it slides (X11/XWayland only).

GNOME doesn't let Wayland clients place windows, so the drop-down runs on
XWayland as a DOCK window that libX11 moves (see overlay.py). This module
owns that: picking the monitor, the position (centred, optionally offset
sideways), and the slide animation.
"""

import gi

gi.require_version("Gdk", "4.0")

from gi.repository import GLib  # noqa: E402

from teleprompter.overlay import SLIDE_MS, X11, drop_position, slide_y  # noqa: E402


def x11_xid(surface):
    """XID of a GdkX11 surface, or None when not on the X11 backend."""
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
    except (ValueError, ImportError):
        return None
    if not isinstance(surface, GdkX11.X11Surface):
        return None
    return GdkX11.X11Surface.get_xid(surface)


def monitor_label(monitor) -> str:
    """Human name for a monitor: "ASUS PA329CV (DP-1)"."""
    connector = monitor.get_connector() or ""
    model = monitor.get_model() or monitor.get_description() or ""
    if model and connector:
        return f"{model} ({connector})"
    return model or connector or "Monitor"


class Placement:
    """Positions and slides one window. Inactive (x11 is None) off X11."""

    def __init__(self, window, settings) -> None:
        self.window = window
        self.settings = settings
        self.x11: X11 | None = None
        self.xid: int | None = None
        self.pos = None
        self.current_y = 0
        self._slide = None  # (start_y, end_y, start_us, on_done)

    @property
    def active(self) -> bool:
        return self.xid is not None

    def setup(self) -> bool:
        """Turn the realized window into a positioned overlay; False if not X11."""
        if self.xid is not None:
            return True
        xid = x11_xid(self.window.get_surface())
        if xid is None:
            return False
        try:
            self.x11 = self.x11 or X11()
        except OSError:
            return False
        self.xid = xid
        self.x11.make_overlay(xid)
        return True

    # --- where -----------------------------------------------------------------------------

    def monitor(self):
        """The chosen monitor, else the one under the pointer, else the first."""
        monitors = list(self.window.get_display().get_monitors())
        wanted = self.settings.get("dropdown_monitor")
        for m in monitors:
            if wanted and m.get_connector() == wanted:
                return m
        pointer = self.x11.pointer() if self.x11 is not None else None
        if pointer is not None:
            px, py = pointer  # device pixels
            for m in monitors:
                g, s = m.get_geometry(), m.get_scale_factor()
                if g.x * s <= px < (g.x + g.width) * s and g.y * s <= py < (g.y + g.height) * s:
                    return m
        return monitors[0]

    def compute(self):
        monitor = self.monitor()
        geo = monitor.get_geometry()
        top = geo.y
        get_workarea = getattr(monitor, "get_workarea", None)
        if get_workarea is not None:
            top = get_workarea().y
        return drop_position(
            monitor_x=geo.x, monitor_width=geo.width, workarea_top=top,
            scale=self.window.get_scale_factor(),
            width=self.settings.get("dropdown_width"),
            height=self.settings.get("dropdown_height"),
            offset=self.settings.get("dropdown_offset"),
        )

    def reposition(self) -> bool:
        """Snap to the current settings while shown (size/offset/monitor changed)."""
        if self.xid is not None and self._slide is None:
            self.pos = self.compute()
            self.current_y = self.pos.shown_y
            self.x11.move(self.xid, self.pos.x, self.pos.shown_y)
        return GLib.SOURCE_REMOVE

    def nudge(self, dx_device: float) -> None:
        """Move sideways during a drag (device pixels), without saving."""
        if self.xid is None or self.pos is None:
            return
        self.x11.move(self.xid, round(self.pos.x + dx_device), self.current_y)

    # --- sliding -----------------------------------------------------------------------------

    def slide_in(self, from_hidden: bool, on_done) -> None:
        self.pos = self.compute()
        start = self.pos.hidden_y if from_hidden else self.current_y
        self.x11.move(self.xid, self.pos.x, start)
        self._animate(start, self.pos.shown_y, on_done)

    def slide_out(self, on_done) -> None:
        self.pos = self.compute()
        self._animate(self.current_y, self.pos.hidden_y, on_done)

    def _animate(self, start_y: int, end_y: int, on_done) -> None:
        self._slide = (start_y, end_y, GLib.get_monotonic_time(), on_done)
        GLib.timeout_add(8, self._step, self._slide)

    def _step(self, slide) -> bool:
        if slide is not self._slide:  # superseded by a newer slide
            return GLib.SOURCE_REMOVE
        start_y, end_y, start_us, on_done = slide
        elapsed_ms = (GLib.get_monotonic_time() - start_us) / 1000.0
        self.current_y = slide_y(start_y, end_y, elapsed_ms)
        self.x11.move(self.xid, self.pos.x, self.current_y)
        if elapsed_ms >= SLIDE_MS:
            self._slide = None
            on_done()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE
