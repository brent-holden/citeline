"""The Keyboard Shortcuts dialog lists the app's real keys."""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from citeline.shortcuts import SHORTCUTS  # noqa: E402
from citeline.shortcuts_dialog import build_shortcuts_dialog, xdg_to_accel  # noqa: E402


def contents(dialog):
    """{section title: [(item title, accelerator)]}"""
    return {s.get_title(): [(s.get_item(i).get_title(), s.get_item(i).get_accelerator())
                            for i in range(s.get_n_items())]
            for s in dialog.sections}


def accels(items):
    return {a for _title, accel in items for a in accel.split()}


def test_it_is_libadwaitas_dialog_with_sections():
    dialog = build_shortcuts_dialog()
    assert isinstance(dialog, Adw.ShortcutsDialog)
    assert all(isinstance(s, Adw.ShortcutsSection) for s in dialog.sections)
    assert list(contents(dialog)) == ["Editor", "Prompter", "System-wide"]


def test_every_accelerator_parses():
    for items in contents(build_shortcuts_dialog()).values():
        for accel in accels(items):
            ok, key, _mods = Gtk.accelerator_parse(accel)
            assert ok and key, accel


def test_editor_and_prompter_keys():
    sections = contents(build_shortcuts_dialog())
    assert {"<Control>Return", "<Control>comma", "<Control>question", "F10"} <= accels(sections["Editor"])
    assert accels(sections["Prompter"]) == {"space", "v", "Up", "Down", "Page_Up", "Page_Down",
                                            "f", "Escape"}


def test_system_wide_section_comes_from_SHORTCUTS():
    items = contents(build_shortcuts_dialog())["System-wide"]
    assert items == [(s.description, xdg_to_accel(s.trigger)) for s in SHORTCUTS]
    for shortcut, (_title, accel) in zip(SHORTCUTS, items):
        ok, key, mods = Gtk.accelerator_parse(accel)
        assert ok
        assert Gdk.keyval_name(key).lower() == shortcut.trigger.split("+")[-1].lower()
        assert mods == Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK


def test_xdg_to_accel():
    assert xdg_to_accel("CTRL+ALT+P") == "<Control><Alt>p"
    assert xdg_to_accel("CTRL+ALT+space") == "<Control><Alt>space"
    assert xdg_to_accel("SHIFT+LOGO+Home") == "<Shift><Super>Home"
