"""DropdownWindow behaviour (display-gated; X11 placement path runs under Xvfb in CI)."""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib, Gtk  # noqa: E402

from teleprompter.dropdown import HIDDEN, SHOWN, DropdownWindow  # noqa: E402
from teleprompter.overlay import SLIDE_MS  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.settings import SettingsStore  # noqa: E402

SCRIPT = Script("one two three four five six seven eight nine ten " * 20, "t.txt")


def pump_for(ms):
    ctx = GLib.MainContext.default()
    end = GLib.get_monotonic_time() + ms * 1000
    while GLib.get_monotonic_time() < end:
        ctx.iteration(False)


def pump_until(predicate, timeout_ms=3000):
    ctx = GLib.MainContext.default()
    end = GLib.get_monotonic_time() + timeout_ms * 1000
    while not predicate() and GLib.get_monotonic_time() < end:
        ctx.iteration(False)
    return predicate()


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
