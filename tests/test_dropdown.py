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


# --- audit: controls, keys, modes and settings while running -------------------------------------

class FakeMeter:
    """Stands in for the GStreamer level meter: never opens a real microphone."""

    def __init__(self, mic, on_level, on_error):
        self.mic, self.on_level, self.on_error = mic, on_level, on_error
        self.running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


def no_mic(d):
    """Point the drop-down's voice activity and voice follow at fakes."""
    meters = []
    d.session.activity._factory = lambda *a: meters.append(FakeMeter(*a)) or meters[-1]
    d.voice._engine_check = lambda: "not in tests"
    return meters


def make_dropdown(settings, script=SCRIPT):
    d = DropdownWindow(settings)
    meters = no_mic(d)
    d.set_script(script)
    return d, meters


def test_controls_tuck_away_when_the_countdown_ends(settings):
    """Regression: the controls stayed up over the script after the 3-2-1."""
    settings.set("countdown_enabled", True)
    d, _ = make_dropdown(settings)
    d.start()
    assert d.controls_revealer.get_reveal_child()       # up during the countdown
    assert pump_until(lambda: d.controller.is_playing, 5000)
    assert not d.controls_revealer.get_reveal_child()
    d.destroy()


def test_new_script_during_the_countdown_keeps_the_controls(settings):
    """Regression: a script sent mid-countdown (Director mode) left it paused with no controls."""
    settings.set("countdown_enabled", True)
    d, _ = make_dropdown(settings)
    d.start()
    d.set_script(Script("a new script from the phone", "phone"))
    assert not d.is_running
    assert d.controls_revealer.get_reveal_child()
    assert d.play_button.get_icon_name() == "media-playback-start-symbolic"
    d.destroy()


def test_controls_hide_on_play_without_countdown_and_show_on_pause(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.controls_revealer.set_reveal_child(True)
    d.toggle_playback()
    assert d.is_running and not d.controls_revealer.get_reveal_child()
    d.toggle_playback()
    assert d.controls_revealer.get_reveal_child()
    d.destroy()


def test_pointer_leaving_hides_controls_only_while_running(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.controls_revealer.set_reveal_child(True)
    d._maybe_hide_controls()
    assert d.controls_revealer.get_reveal_child()       # paused: stay
    d.toggle_playback()
    d.controls_revealer.set_reveal_child(True)
    d._maybe_hide_controls()
    assert not d.controls_revealer.get_reveal_child()
    d.destroy()


def test_space_key_plays_and_pauses(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    assert press(d, "space")
    assert d.controller.is_playing
    assert d.play_button.get_icon_name() == "media-playback-pause-symbolic"
    press(d, "space")
    assert not d.controller.is_playing
    d.destroy()


def test_up_down_keys_change_speed_and_report(settings):
    d, _ = make_dropdown(settings)
    reported = []
    d.on_speed_changed = reported.append
    start = d.controller.wpm
    press(d, "Up")
    press(d, "Up")
    press(d, "Down")
    assert d.controller.wpm == start + 10
    assert reported == [start + 10, start + 20, start + 10]
    d.destroy()


def test_speed_is_clamped_at_the_limits(settings):
    d, _ = make_dropdown(settings)
    d.set_speed(395)
    d.change_speed(+10)
    assert d.controller.wpm == 400 and d.wpm_label.get_text() == "400 wpm"
    d.set_speed(25)
    d.change_speed(-10)
    assert d.controller.wpm == 20
    d.destroy()


def test_set_speed_from_outside_does_not_call_back(settings):
    d, _ = make_dropdown(settings)
    reported = []
    d.on_speed_changed = reported.append
    d.set_speed(222)
    assert d.controller.wpm == 222 and d.wpm_label.get_text() == "222 wpm"
    assert reported == []
    d.destroy()


def test_v_key_toggles_voice_follow_and_back(settings):
    d, _ = make_dropdown(settings)
    modes = []
    d.on_mode_changed = modes.append
    press(d, "v")
    assert d.voice_mode and d.mic_button.get_active()
    assert not d.slower_button.get_visible() and not d.faster_button.get_visible()
    assert d.wpm_label.get_text() == "Voice"           # paused, not listening yet
    press(d, "v")
    assert not d.voice_mode and d.faster_button.get_visible()
    assert modes == ["voice", "speed"]
    assert settings.get("scroll_mode") == "speed"
    d.destroy()


def test_v_while_running_hands_over_to_voice(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.start()
    assert d.controller.is_playing
    press(d, "v")
    assert not d.controller.is_playing                 # voice follow doesn't scroll by time
    # no speech engine in tests: it says so and shows the controls
    assert d.status_label.get_visible() and "not in tests" in d.status_label.get_text()
    assert d.controls_revealer.get_reveal_child()
    assert d.wpm_label.get_text() == "Mic off"
    d.destroy()


def test_escape_slides_away_and_pauses(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.start()
    assert d.controller.is_playing
    press(d, "Escape")
    assert not d.is_running
    assert pump_until(lambda: d.state == HIDDEN, SLIDE_MS + 2000)
    d.destroy()


def test_slide_down_again_resumes_paused_where_it_was(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.prompt_view.render(Gtk.Snapshot(), 720, 220)
    d.start()
    d.session.jump_to_fraction(0.5)
    d.slide_up()
    assert pump_until(lambda: d.state == HIDDEN, SLIDE_MS + 2000)
    d.slide_down()
    assert pump_until(lambda: d.state == SHOWN, SLIDE_MS + 2000)
    assert not d.is_running
    assert d.controller.progress_fraction == pytest.approx(0.5)
    d.destroy()


def test_hiding_in_activated_mode_closes_the_mic(settings):
    settings.set("countdown_enabled", False)
    settings.set("scroll_mode", "activated")
    d, meters = make_dropdown(settings)
    d.start()
    assert meters and meters[-1].running
    assert d.mic_indicator.get_visible()
    d.slide_up()
    assert not meters[-1].running and not d.session.activity.running
    assert not d.mic_indicator.get_visible()
    d.destroy()


def test_activated_mic_failure_stops_and_says_so(settings):
    settings.set("countdown_enabled", False)
    settings.set("scroll_mode", "activated")
    d, meters = make_dropdown(settings)
    d.start()
    meters[-1].on_error("device unplugged")
    assert not d.is_running
    assert d.play_button.get_icon_name() == "media-playback-start-symbolic"
    assert not d.mic_indicator.get_visible()
    assert "device unplugged" in d.status_label.get_text() and d.status_label.get_visible()
    d.destroy()


def test_mic_level_shows_while_listening_and_resets(settings):
    settings.set("countdown_enabled", False)
    settings.set("scroll_mode", "activated")
    d, meters = make_dropdown(settings)
    d.start()
    meters[-1].on_level(0.6)
    assert d.mic_level.get_value() == pytest.approx(0.6)
    d.toggle_playback()
    assert d.mic_level.get_value() == 0
    d.destroy()


def test_apply_settings_switches_mode_while_running(settings):
    settings.set("countdown_enabled", False)
    d, meters = make_dropdown(settings)
    d.start()
    settings.set("scroll_mode", "activated")
    d.apply_settings()
    assert d.session.mode == "activated" and d.is_running
    assert meters and meters[-1].running
    assert d.wpm_label.get_text().endswith("· talk")
    d.destroy()


def test_apply_settings_while_running_keeps_position_and_playback(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.prompt_view.render(Gtk.Snapshot(), 720, 220)
    d.start()
    d.session.jump_to_fraction(0.3)
    settings.set("flip_horizontal", True)
    settings.set("text_color", "#ff0000")
    d.apply_settings()
    assert d.controller.is_playing
    assert d.prompt_view.flip_horizontal
    d.destroy()


def test_show_time_setting_applies_live(settings):
    d, _ = make_dropdown(settings)
    d.slide_down()
    d._refresh_time()
    assert d.time_label.get_visible()
    settings.set("show_time", False)
    d.apply_settings()
    assert not d.time_label.get_visible() and d.time_label.get_text() == ""
    settings.set("show_time", True)
    d.apply_settings()
    assert d.time_label.get_visible()
    d.destroy()


def test_time_label_in_activated_mode_and_hidden_after_sliding_up(settings):
    settings.set("scroll_mode", "activated")
    d, _ = make_dropdown(settings, Script("word " * 140, "t.txt"))
    d.slide_down()
    d._refresh_time()
    assert d.time_label.get_text() == "1:00 left"   # 140 words at 140 wpm, no pace yet
    d.slide_up()
    assert pump_until(lambda: d.state == HIDDEN, SLIDE_MS + 2000)
    assert not d.time_label.get_visible()
    d.destroy()


def test_time_label_follows_speed_changes(settings):
    d, _ = make_dropdown(settings, Script("word " * 140, "t.txt"))
    d.slide_down()
    d.change_speed(+140)  # 280 wpm
    assert d.time_label.get_text() == "0:30 left"
    d.destroy()


def test_no_time_label_for_an_empty_script(settings):
    d, _ = make_dropdown(settings, Script("", "empty"))
    d.slide_down()
    d._refresh_time()
    assert not d.time_label.get_visible()
    d.destroy()


def test_set_offset_while_shown_repositions(dropdown, settings, monkeypatch):
    calls = []
    monkeypatch.setattr(dropdown.placement, "reposition", lambda: calls.append(1))
    dropdown.set_offset(40)
    assert calls == []                       # hidden: picked up when it slides down
    dropdown.slide_down()
    assert pump_until(lambda: dropdown.state == SHOWN, SLIDE_MS + 2000)
    dropdown.set_offset(-80)
    assert calls == [1] and settings.get("dropdown_offset") == -80


def test_double_click_on_the_handle_recentres(dropdown, settings):
    settings.set("dropdown_offset", 300)
    dropdown.set_offset(0)
    assert settings.get("dropdown_offset") == 0


def test_drag_nudges_without_saving(dropdown, settings, monkeypatch):
    nudges = []
    monkeypatch.setattr(dropdown.placement, "nudge", nudges.append)
    dropdown._on_drag_update(None, 25, 0)
    assert nudges == [25 * dropdown.get_scale_factor()]
    assert settings.get("dropdown_offset") == 0


def test_voice_text_labels():
    from teleprompter import voice_follow
    from teleprompter.dropdown import voice_text

    class V:
        detail = "42%"
        state = None

    v = V()
    for state, text in [(voice_follow.LISTENING, "Listening"), (voice_follow.LOADING, "Starting…"),
                        (voice_follow.DOWNLOADING, "Model 42%"), (voice_follow.ERROR, "Mic off"),
                        ("paused", "Voice"), ("off", "Voice")]:
        v.state = state
        assert voice_text(v) == text


def test_rgba_falls_back_to_white():
    from teleprompter.dropdown import rgba
    assert rgba("#ff0000").red == 1.0
    white = rgba("not a colour")
    assert (white.red, white.green, white.blue) == (1.0, 1.0, 1.0)


def test_starts_in_the_saved_mode(settings):
    settings.set("scroll_mode", "voice")
    d, _ = make_dropdown(settings)
    assert d.voice_mode and d.mic_button.get_active()
    assert not d.faster_button.get_visible()
    d.destroy()


def test_start_when_already_running_does_not_pause(settings):
    settings.set("countdown_enabled", False)
    d, _ = make_dropdown(settings)
    d.start()
    d.start()                                # e.g. Start pressed again in the editor
    assert d.controller.is_playing
    d.destroy()


def test_set_script_uses_the_dropdown_font_size(settings):
    settings.set("dropdown_font_size", 44)
    d, _ = make_dropdown(settings)
    assert d.prompt_view._font_size == 44
    settings.set("dropdown_font_size", 22)
    d.set_script(SCRIPT)
    assert d.prompt_view._font_size == 22
    d.destroy()
