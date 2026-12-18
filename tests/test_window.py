import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib, Gtk  # noqa: E402

from teleprompter.application import Application  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.window import MainWindow  # noqa: E402


def test_app_opens_with_sample_text():
    app = Application(script=Script("one two three"), use_tray=False)
    # Quit from the main loop itself: app.run() iterates the default
    # main context, so a timeout source scheduled here will fire there.
    GLib.timeout_add(500, app.quit)
    assert app.run([]) == 0


def test_header_shows_script_name():
    w = MainWindow(script=Script("one two three", name="my-script.md"))
    assert w.header_title.get_subtitle() == "my-script.md"


def test_slider_maps_to_controller_speed():
    w = MainWindow(script=Script("one two three"))
    w.speed_adjustment.set_value(200)
    assert w.controller.wpm == 200


def test_set_script_from_text_updates_word_count():
    w = MainWindow(script=Script("one two three"))
    w.set_script_from_text("a b c d e")
    assert w.controller.word_count == 5


def test_toggle_play_flips_button_icon():
    w = MainWindow(script=Script("one two three"))
    assert w.play_button.get_icon_name() == "media-playback-start-symbolic"
    w.toggle_play()
    assert w.play_button.get_icon_name() == "media-playback-pause-symbolic"
    assert w.controller.is_playing
    w.toggle_play()
    assert w.play_button.get_icon_name() == "media-playback-start-symbolic"
    assert not w.controller.is_playing


def test_jump_signal_moves_controller():
    w = MainWindow(script=Script("one two three"))
    # render a frame so the controller knows the script height
    w.prompt_view.render(Gtk.Snapshot(), 800, 600)
    w.prompt_view.emit("jump-requested", 0.5)
    assert w.controller.progress_fraction == pytest.approx(0.5)


def test_open_dialog_filters_include_documents():
    from teleprompter.window import script_file_filters

    filters = script_file_filters()
    assert filters.get_n_items() == 2
    first = filters.get_item(0)
    assert first.get_name() == "Scripts and documents"
    name, rules = first.to_gvariant().unpack()
    patterns = {value.replace("[", "").replace("]", "")[2::2] for kind, value in rules if kind == 0}
    assert patterns >= {"txt", "md", "pptx", "docx", "odt", "odp", "pdf"}
    assert "application/pdf" in {value for kind, value in rules if kind == 1}
