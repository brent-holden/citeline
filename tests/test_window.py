import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib, Gtk  # noqa: E402

from teleprompter.application import Application  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.window import MainWindow  # noqa: E402
from tests.loop import press  # noqa: E402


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


def test_in_window_prompter_follows_voice(tmp_path):
    from teleprompter.settings import SettingsStore
    settings = SettingsStore(path=str(tmp_path / "s.ini"))
    settings.set("scroll_mode", "voice")
    w = MainWindow(settings=settings, script=Script("one two three"))
    w.session.voice._engine_check = lambda: "sherpa-onnx is not installed"
    assert w.mic_button.get_active()
    assert not w.speed_scale.get_sensitive()
    w.start_playback()
    assert not w.controller.is_playing           # voice mode never scrolls by time
    assert w.status_label.get_visible()
    assert "sherpa-onnx" in w.status_label.get_text()
    assert w.wpm_label.get_text() == "Mic off"
    w.mic_button.set_active(False)               # back to fixed speed
    assert settings.get("scroll_mode") == "speed"
    assert w.speed_scale.get_sensitive()


def test_in_window_time_left(tmp_path):
    from teleprompter.settings import SettingsStore
    settings = SettingsStore(path=str(tmp_path / "s.ini"))
    w = MainWindow(settings=settings, script=Script("word " * 140))
    w._refresh_time()
    assert w.time_label.get_text() == "1:00 left"


def test_editor_restores_and_autosaves_the_draft():
    from teleprompter import library
    from tests.loop import pump_until
    library.save_draft("my saved draft")
    w = MainWindow()
    assert w.editor_text() == "my saved draft"
    w.editor_buffer.set_text("edited")
    assert pump_until(lambda: library.load_draft() == "edited", timeout_ms=3000)
    w.editor_buffer.set_text("again")
    w.save_draft_now()                    # flush (app shutdown)
    assert library.load_draft() == "again"


def test_window_without_editor_keeps_the_draft():
    from teleprompter import library
    library.save_draft("keep me")
    w = MainWindow(script=Script("one two"))
    w.save_draft_now()
    assert library.load_draft() == "keep me"


def test_open_path_remembers_and_lists_recent(tmp_path):
    from teleprompter import library
    path = tmp_path / "talk.md"
    path.write_text("hello from a file")
    w = MainWindow()
    assert w.open_path(str(path))
    assert library.recent_files() == [str(path)]
    assert w.controller.word_count == 4
    w.refresh_recent()
    rows = []
    child = w.recent_list.get_first_child()
    while child is not None:
        rows.append(child)
        child = child.get_next_sibling()
    assert len(rows) == 1 and rows[0].get_title() == "talk.md"


def test_open_path_unreadable_is_forgotten(tmp_path):
    from teleprompter import library
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe")
    library.add_recent(str(bad))
    w = MainWindow()
    assert not w.open_path(str(bad))
    assert library.recent_files() == []


# --- sections (markdown headings) --------------------------------------------------------------

MD_TEXT = "# One\n" + "alpha " * 80 + "\n## Two\n" + "beta " * 80 + "\n# Three\n" + "gamma " * 80


def test_sections_button_only_with_headings():
    w = MainWindow(script=Script("one two three"))
    assert not w.sections_button.get_visible()
    w.set_script_from_text(MD_TEXT)
    assert w.sections_button.get_visible()
    assert w.sections_button.titles == ["One", "Two", "Three"]


def test_section_menu_and_page_keys_jump():
    w = MainWindow(script=Script(MD_TEXT, "talk.md"))
    view = w.prompt_view
    view.render(Gtk.Snapshot(), 800, 600)
    tops = [view.line_top_px(s.byte) for s in view.sections]
    w.sections_button.choose(1)
    assert w.controller.position_px == pytest.approx(tops[1]) and tops[1] > 0
    assert press(w, "Page_Down")
    assert w.controller.position_px == pytest.approx(tops[2])
    assert press(w, "Page_Up")
    assert w.controller.position_px == pytest.approx(tops[1])


def test_page_keys_stay_with_the_editor():
    w = MainWindow()  # editor, no prompter
    assert press(w, "Page_Down") is False
    assert press(w, "Page_Up") is False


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
