"""The Keyboard Shortcuts dialog (Ctrl+?): libadwaita's ShortcutsDialog.

Lists the keys the editor window (window.py) and the drop-down (dropdown.py)
handle, and the system-wide shortcuts, generated from shortcuts.SHORTCUTS.
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw  # noqa: E402

from citeline.shortcuts import SHORTCUTS  # noqa: E402

# Accelerators for the window's actions (window.py sets them on the app or window).
SETTINGS_ACCEL = "<Control>comma"
SHORTCUTS_ACCEL = "<Control>question"
MENU_ACCEL = "F10"  # the primary menu (Gtk.MenuButton primary)

# (title, accelerator in GtkShortcutLabel syntax: alternatives separated by spaces)
EDITOR = (
    ("Start the prompter", "<Control>Return"),
    ("Settings", SETTINGS_ACCEL),
    ("Keyboard shortcuts", SHORTCUTS_ACCEL),
    ("Main menu", MENU_ACCEL),
)
PROMPTER = (
    ("Play / pause (with voice follow: start / stop listening)", "space"),
    ("Voice follow on / off", "v"),
    ("Faster / slower (±10 wpm)", "Up Down"),
    ("Next / previous section", "Page_Down Page_Up"),
    ("Toggle fullscreen (in the editor window)", "f"),
    ("Leave fullscreen / slide the drop-down away", "Escape"),
)

_MODIFIERS = {"CTRL": "<Control>", "ALT": "<Alt>", "SHIFT": "<Shift>", "LOGO": "<Super>"}


def xdg_to_accel(trigger: str) -> str:
    """'CTRL+ALT+P' (XDG shortcuts syntax) -> '<Control><Alt>p' (GTK accelerator)."""
    *mods, key = trigger.split("+")
    return "".join(_MODIFIERS[m.upper()] for m in mods) + (key.lower() if len(key) == 1 else key)


def system_wide_items() -> list[tuple[str, str]]:
    return [(s.description, xdg_to_accel(s.trigger)) for s in SHORTCUTS]


def _section(title: str, items) -> Adw.ShortcutsSection:
    section = Adw.ShortcutsSection(title=title)
    for name, accel in items:
        section.add(Adw.ShortcutsItem(title=name, accelerator=accel))
    return section


def build_sections() -> list[Adw.ShortcutsSection]:
    return [
        _section("Editor", EDITOR),
        _section("Prompter", PROMPTER),
        # Defaults: the desktop may bind others (Settings → Behavior → System-wide shortcuts).
        _section("System-wide", system_wide_items()),
    ]


def build_shortcuts_dialog() -> Adw.ShortcutsDialog:
    """The dialog; its sections (list models of ShortcutsItems) are in .sections."""
    dialog = Adw.ShortcutsDialog()
    dialog.sections = build_sections()
    for section in dialog.sections:
        dialog.add(section)
    return dialog
