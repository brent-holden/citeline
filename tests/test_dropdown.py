"""DropdownWindow behaviour (display-gated; X11 placement path runs under Xvfb in CI)."""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib, Gtk  # noqa: E402

from tests.loop import press, pump_for, pump_until  # noqa: E402
from teleprompter.dropdown import HIDDEN, SHOWN, DropdownWindow  # noqa: E402
from teleprompter.overlay import SLIDE_MS  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.settings import SettingsStore  # noqa: E402

SCRIPT = Script("one two three four five six seven eight nine ten " * 20, "t.txt")


@pytest.fixture
def settings(tmp_path):
    return SettingsStore(path=str(tmp_path / "s.ini"))


@pytest.fixture
def dropdown(settings):
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    yield d
    d.destroy()


def test_starts_hidden_and_paused(dropdown):
    assert dropdown.state == HIDDEN
    assert not dropdown.controller.is_playing
    assert dropdown.controller.word_count == SCRIPT.word_count


def test_slide_down_then_up(dropdown):
    dropdown.slide_down()
    assert pump_until(lambda: dropdown.state == SHOWN, SLIDE_MS + 2000)
    assert dropdown.get_visible()
    dropdown.slide_up()
    assert pump_until(lambda: dropdown.state == HIDDEN, SLIDE_MS + 2000)
    assert not dropdown.get_visible()


def test_toggle(dropdown):
    dropdown.toggle()
    assert pump_until(lambda: dropdown.state == SHOWN, SLIDE_MS + 2000)
    dropdown.toggle()
    assert pump_until(lambda: dropdown.state == HIDDEN, SLIDE_MS + 2000)


def test_start_runs_countdown_then_plays(settings):
    settings.set("countdown_enabled", True)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    assert d.countdown_active
    assert d.countdown_label.get_visible()
    assert pump_until(lambda: d.controller.is_playing, 5000)
    assert not d.countdown_label.get_visible()
    d.destroy()


def test_start_without_countdown_plays_immediately(settings):
    settings.set("countdown_enabled", False)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    assert d.controller.is_playing
    d.destroy()


def test_hiding_pauses(settings):
    """Regression: the hidden prompter used to keep scrolling."""
    settings.set("countdown_enabled", False)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    assert d.controller.is_playing
    d.slide_up()
    assert not d.controller.is_playing
    d.destroy()


def test_hiding_cancels_countdown(settings):
    settings.set("countdown_enabled", True)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    d.slide_up()
    pump_for(3500)
    assert not d.countdown_active
    assert not d.controller.is_playing
    d.destroy()


def test_space_pauses_and_resumes_without_second_countdown(settings):
    settings.set("countdown_enabled", True)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.prompt_view.render(Gtk.Snapshot(), 720, 220)  # lay out, as showing would
    d.controller.jump_to_fraction(0.3)  # mid-script: resume shouldn't count down again
    assert d.controller.progress_fraction > 0
    d.toggle_playback()
    assert d.controller.is_playing and not d.countdown_active
    d.toggle_playback()
    assert not d.controller.is_playing
    assert d.play_button.get_icon_name() == "media-playback-start-symbolic"
    d.destroy()


def test_speed_buttons_and_label(dropdown):
    start = dropdown.controller.wpm
    dropdown.change_speed(+10)
    assert dropdown.controller.wpm == start + 10
    assert dropdown.wpm_label.get_text() == f"{int(start + 10)} wpm"


def test_set_script_rewinds_and_pauses(settings):
    settings.set("countdown_enabled", False)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    pump_for(300)
    d.set_script(Script("a b c", "new.txt"))
    assert not d.controller.is_playing
    assert d.controller.progress_fraction == 0.0
    assert d.controller.word_count == 3
    d.destroy()


def test_apply_settings_resizes(dropdown, settings):
    settings.set("dropdown_width", 900)
    settings.set("dropdown_height", 300)
    dropdown.apply_settings()
    assert dropdown.get_size_request() == (900, 300)


def test_close_request_hides_instead_of_destroying(dropdown):
    dropdown.slide_down()
    assert pump_until(lambda: dropdown.state == SHOWN, SLIDE_MS + 2000)
    dropdown.close()
    assert pump_until(lambda: dropdown.state == HIDDEN, SLIDE_MS + 2000)
    # still usable afterwards
    dropdown.slide_down()
    assert pump_until(lambda: dropdown.state == SHOWN, SLIDE_MS + 2000)


def test_state_callback_fires(dropdown):
    seen = []
    dropdown.on_state_changed = lambda d: seen.append(d.state)
    dropdown.slide_down()
    assert pump_until(lambda: SHOWN in seen, SLIDE_MS + 2000)


def test_countdown_dims_script_then_restores(settings):
    settings.set("countdown_enabled", True)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    assert d.prompt_view.get_opacity() < 0.5  # the 3-2-1 reads over a dimmed script
    assert pump_until(lambda: d.controller.is_playing, 5000)
    assert d.prompt_view.get_opacity() == 1.0
    d.destroy()


def test_cancelled_countdown_restores_opacity(settings):
    settings.set("countdown_enabled", True)
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.start()
    d.toggle_playback()  # pause during the countdown
    assert not d.countdown_active
    assert d.prompt_view.get_opacity() == 1.0
    d.destroy()


# --- modes, time, placement ------------------------------------------------------------------

def test_activated_mode_label_and_speed_buttons(settings):
    settings.set("scroll_mode", "activated")
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    assert d.session.mode == "activated"
    assert d.faster_button.get_visible()
    assert d.wpm_label.get_text().endswith("· talk")
    d.destroy()


def test_mic_button_reports_mode_and_returns_to_previous(settings):
    settings.set("scroll_mode", "activated")
    d = DropdownWindow(settings)
    d.set_script(SCRIPT)
    d.voice._engine_check = lambda: "not in tests"
    modes, voice = [], []
    d.on_mode_changed = modes.append
    d.on_voice_changed = voice.append
    d.mic_button.set_active(True)
    d.mic_button.set_active(False)
    assert modes == ["voice", "activated"] and voice == [True, False]
    assert settings.get("scroll_mode") == "activated"
    d.destroy()


def test_set_mode_from_outside_syncs_the_button_without_calling_back(dropdown):
    seen = []
    dropdown.on_mode_changed = seen.append
    dropdown.set_mode("voice")
    assert dropdown.mic_button.get_active() and dropdown.voice_mode
    dropdown.set_mode("speed")
    assert not dropdown.mic_button.get_active()
    assert seen == []


def test_time_label_shows_time_left_while_shown(dropdown, settings):
    assert not dropdown.time_label.get_visible()  # hidden with the panel
    dropdown.slide_down()
    dropdown._refresh_time()
    assert dropdown.time_label.get_visible()
    assert dropdown.time_label.get_text().endswith("left")
    settings.set("show_time", False)
    dropdown._refresh_time()
    assert not dropdown.time_label.get_visible()


def test_set_offset_saves(dropdown, settings):
    dropdown.set_offset(123.6)
    assert settings.get("dropdown_offset") == 124
    assert SettingsStore(path=settings.path).get("dropdown_offset") == 124


def test_drag_end_adds_to_the_offset(dropdown, settings):
    settings.set("dropdown_offset", 100)
    dropdown._on_drag_end(None, 50, 3)
    assert settings.get("dropdown_offset") == 150
    dropdown._on_drag_end(None, 1, 0)  # a click, not a drag
    assert settings.get("dropdown_offset") == 150


# --- sections (markdown headings) --------------------------------------------------------------

MD_SCRIPT = Script("# One\n" + "alpha " * 80 + "\n## Two\n" + "beta " * 80
                   + "\n# Three\n" + "gamma " * 80, "talk.md")


def test_sections_button_hidden_without_headings(dropdown):
    assert not dropdown.sections_button.get_visible()


def test_sections_button_lists_headings(settings):
    d = DropdownWindow(settings)
    d.set_script(MD_SCRIPT)
    assert d.sections_button.get_visible()
    assert d.sections_button.titles == ["One", "Two", "Three"]
    d.set_script(SCRIPT)
    assert not d.sections_button.get_visible()
    d.destroy()


def test_choosing_a_section_jumps_there(settings):
    d = DropdownWindow(settings)
    d.set_script(MD_SCRIPT)
    d.prompt_view.render(Gtk.Snapshot(), 700, 300)  # lay out
    d.sections_button.choose(2)
    view = d.prompt_view
    assert d.controller.position_px == pytest.approx(view.line_top_px(view.sections[2].byte))
    assert d.controller.position_px > 0
    d.destroy()


def test_page_keys_step_through_sections(settings):
    d = DropdownWindow(settings)
    d.set_script(MD_SCRIPT)
    view = d.prompt_view
    view.render(Gtk.Snapshot(), 700, 300)
    tops = [view.line_top_px(s.byte) for s in view.sections]
    press(d, "Page_Down")
    assert d.controller.position_px == pytest.approx(tops[1])
    press(d, "Page_Down")
    assert d.controller.position_px == pytest.approx(tops[2])
    press(d, "Page_Down")  # no further section: stays
    assert d.controller.position_px == pytest.approx(tops[2])
    press(d, "Page_Up")
    assert d.controller.position_px == pytest.approx(tops[1])
    press(d, "Page_Up")
    press(d, "Page_Up")
    assert d.controller.position_px == 0.0
    d.destroy()
