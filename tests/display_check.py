"""Shared display-availability check for display-gated tests."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402


def have_display() -> bool:
    """True when a display is available (Gtk.init_check handles both APIs)."""
    result = Gtk.init_check()
    if isinstance(result, bool):
        return result
    return result[0]
