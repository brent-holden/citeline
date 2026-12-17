"""Shared display-availability check for display-gated tests."""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402


def have_display() -> bool:
    """True only when GTK actually opened a display.

    Gtk.init_check() alone isn't enough: recent GTK/PyGObject return True
    even with no display at all, and the GTK tests then segfault.
    """
    result = Gtk.init_check()
    ok = result if isinstance(result, bool) else result[0]
    return bool(ok) and Gdk.Display.get_default() is not None
