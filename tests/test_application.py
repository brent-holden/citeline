"""Application wiring: editor -> drop-down, tray menu routing (display-gated)."""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib  # noqa: E402

from teleprompter.application import (  # noqa: E402
    MENU_PLAY, MENU_QUIT, MENU_SHOW, Application,
)
from teleprompter.script import Script  # noqa: E402
from teleprompter.settings import SettingsStore  # noqa: E402
from teleprompter.tray import SEPARATOR, MenuItem, TrayMenu  # noqa: E402

SCRIPT = Script("one two three four five six seven eight " * 30, "talk.md")


class FakeTray:
    """Stands in for the D-Bus tray (its protocol is tested in test_tray.py)."""

    def __init__(self):
        self.menu = TrayMenu([MenuItem(MENU_SHOW, "Show Prompter"), MenuItem(MENU_PLAY, "Play"),
                              MenuItem(3, SEPARATOR), MenuItem(MENU_QUIT, "Quit")])
        self.updates = 0

    def update_menu(self):
        self.updates += 1

    def close(self):
        pass


def run_app(settings, steps):
    """Run the app; steps(app) is a generator yielding ms to wait between checks."""
    app = Application(settings=settings, use_tray=False)
    errors = []

    def on_activate(_app):
        gen = steps(app)

        def advance():
            try:
                delay = next(gen)
            except StopIteration:
                app.quit()
                return False
            except Exception as exc:  # surface assertion failures from inside the loop
                errors.append(exc)
                app.quit()
                return False
            GLib.timeout_add(delay, advance)
            return False

        GLib.idle_add(advance)

    app.connect("activate", on_activate)
    GLib.timeout_add(20000, lambda: (errors.append(TimeoutError("app test hung")), app.quit()))
    assert app.run([]) == 0
    if errors:
        raise errors[0]
    return app


@pytest.fixture
def settings(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    s.set("countdown_enabled", False)
    return s


def test_editor_start_drops_script_down(settings):
    def steps(app):
        app.editor.editor_buffer.set_text(SCRIPT.text)
        app.editor._on_start_from_editor()
        yield 600
        assert app.dropdown is not None
        assert app.dropdown.state == "shown"
        assert app.dropdown.controller.is_playing
        assert app.dropdown.controller.word_count == SCRIPT.word_count
        assert app.editor.prompt_view is None  # editor stays an editor

    run_app(settings, steps)


def test_set_script_fills_editor_and_starts(settings):
    def steps(app):
        app.editor.set_script(SCRIPT)
        yield 600
        buf = app.editor.editor_buffer
        assert buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) == SCRIPT.text
        assert app.editor.header_title.get_subtitle() == "talk.md"
        assert app.dropdown.state == "shown"

    run_app(settings, steps)


def test_window_mode_keeps_v1_behaviour(settings):
    settings.set("display_mode", "window")

    def steps(app):
        app.editor.set_script(SCRIPT)
        yield 100
        assert app.dropdown is None
        assert app.editor.prompt_view is not None  # prompter inside the window

    run_app(settings, steps)


def test_tray_menu_labels_follow_state(settings):
    def steps(app):
        app.tray = FakeTray()
        app.start_prompter(SCRIPT)
        yield 600
        labels = {i.id: i.label for i in app.tray.menu.items}
        assert labels[MENU_SHOW] == "Hide Prompter"
        assert labels[MENU_PLAY] == "Pause"
        assert app.tray.updates > 0
        app.on_tray_menu(MENU_SHOW)  # hide
        yield 600
        labels = {i.id: i.label for i in app.tray.menu.items}
        assert labels[MENU_SHOW] == "Show Prompter"
        assert labels[MENU_PLAY] == "Play"  # hiding paused it

    run_app(settings, steps)


def test_tray_play_shows_and_resumes(settings):
    def steps(app):
        app.tray = FakeTray()
        app.start_prompter(SCRIPT)
        yield 600
        app.on_tray_menu(MENU_SHOW)  # hide (pauses)
        yield 600
        app.on_tray_menu(MENU_PLAY)
        yield 600
        assert app.dropdown.state == "shown"
        assert app.dropdown.controller.is_playing

    run_app(settings, steps)


def test_tray_scroll_changes_speed(settings):
    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        start = app.dropdown.controller.wpm
        app.on_tray_scroll(-120)  # wheel up = faster
        assert app.dropdown.controller.wpm == start + 10
        app.on_tray_scroll(120)
        app.on_tray_scroll(120)
        assert app.dropdown.controller.wpm == start - 10

    run_app(settings, steps)


def test_editor_slider_starts_at_saved_speed(settings):
    settings.set("default_wpm", 175)

    def steps(app):
        assert app.editor.editor_speed.get_value() == 175
        assert app.editor.editor_speed_label.get_text() == "175 wpm"
        yield 10

    run_app(settings, steps)


def test_editor_slider_changes_dropdown_speed_live(settings):
    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        app.editor.editor_speed.set_value(250)
        assert app.dropdown.controller.wpm == 250
        assert app.dropdown.wpm_label.get_text() == "250 wpm"
        assert app.editor.editor_speed_label.get_text() == "250 wpm"

    run_app(settings, steps)


def test_dropdown_and_tray_speed_move_editor_slider(settings):
    settings.set("default_wpm", 140)

    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        app.dropdown.change_speed(+10)  # drop-down button / Up key
        assert app.editor.editor_speed.get_value() == 150
        app.on_tray_scroll(120)  # wheel down = slower
        assert app.editor.editor_speed.get_value() == 140
        assert app.dropdown.controller.wpm == 140

    run_app(settings, steps)


def test_editor_slider_speed_is_saved(settings):
    def steps(app):
        app.editor.editor_speed.set_value(222)
        yield 700  # debounced save
        assert SettingsStore(path=settings.path).get("default_wpm") == 222

    run_app(settings, steps)


def test_settings_dialog_speed_moves_slider(settings):
    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        settings.set("default_wpm", 90)
        app.editor._on_setting_changed("default_wpm", 90)
        assert app.editor.editor_speed.get_value() == 90
        assert app.dropdown.controller.wpm == 90

    run_app(settings, steps)


def test_editor_mode_buttons_drive_the_dropdown(settings):
    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        app.dropdown.voice._engine_check = lambda: "not in tests"  # never open a real mic
        voice_button = app.editor.mode_buttons["voice"]
        assert not voice_button.get_active()
        assert app.editor.mode_buttons["speed"].get_active()
        assert app.editor.editor_speed_scale.get_sensitive()
        voice_button.set_active(True)
        assert settings.get("scroll_mode") == "voice"
        assert app.dropdown.voice_mode
        assert not app.editor.editor_speed_scale.get_sensitive()  # speed is irrelevant now
        app.dropdown.mic_button.set_active(False)                  # flipped in the drop-down
        assert not voice_button.get_active()
        assert app.editor.mode_buttons["speed"].get_active()

    run_app(settings, steps)


def test_tray_click_with_nothing_loaded_opens_editor(settings):
    def steps(app):
        app.editor.set_visible(False)
        app.toggle_prompter()
        yield 100
        assert app.dropdown is None
        assert app.editor.get_visible()

    run_app(settings, steps)


def test_settings_change_reaches_dropdown(settings):
    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        settings.set("dropdown_width", 1000)
        app.settings_changed("dropdown_width")
        assert app.dropdown.get_size_request()[0] == 1000

    run_app(settings, steps)


def test_quit_from_tray(settings):
    def steps(app):
        app.on_tray_menu(MENU_QUIT)
        yield 5000  # never reached: quit ends run()
        raise AssertionError("quit didn't stop the app")

    run_app(settings, steps)
