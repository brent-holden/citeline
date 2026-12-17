import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib, Gtk  # noqa: E402

from teleprompter.script import Script  # noqa: E402
from teleprompter.window import MainWindow  # noqa: E402


def pump_while(predicate) -> None:
    """Iterate the default main context until predicate() is False."""
    ctx = GLib.MainContext.default()
    while predicate():
        ctx.iteration(True)


def test_countdown_label_visible_then_hidden():
    w = MainWindow(script=Script("hello world"))
    w.settings.set("countdown_enabled", True)
    w.start_playback()
    assert w.countdown_label.get_visible() is True
    pump_while(lambda: w.countdown_active)
    assert not w.countdown_label.get_visible()
    assert w.controller.is_playing


def test_countdown_disabled_starts_immediately():
    w = MainWindow(script=Script("hello world"))
    w.settings.set("countdown_enabled", False)
    w.start_playback()
    assert w.controller.is_playing
    assert not w.countdown_active


def test_flip_buttons_apply():
    w = MainWindow(script=Script("hello world"))
    w.flip_h_button.set_active(True)
    assert w.prompt_view.flip_horizontal is True
    assert w.prompt_view.flip_vertical is False
    w.flip_v_button.set_active(True)
    assert w.prompt_view.flip_vertical is True
    w.flip_h_button.set_active(False)
    assert w.prompt_view.flip_horizontal is False


def test_pause_reveals_controls():
    w = MainWindow(script=Script("hello world"))
    w.settings.set("countdown_enabled", False)
    w.start_playback()
    w.control_revealer.set_reveal_child(False)
    w.start_playback()  # pause
    assert w.control_revealer.get_reveal_child() is True
    assert not w.controller.is_playing
