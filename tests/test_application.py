"""Application wiring: editor -> drop-down, tray menu routing (display-gated)."""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

from gi.repository import Gio, GLib  # noqa: E402

from citeline.application import (  # noqa: E402
    ACTIONS, MENU_PLAY, MENU_QUIT, MENU_SHOW, Application,
)
from citeline.script import Script  # noqa: E402
from citeline.settings import SettingsStore  # noqa: E402
from citeline.tray import SEPARATOR, MenuItem, TrayMenu  # noqa: E402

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


class FakeShortcuts:
    """Stands in for the portal session (its protocol is tested in test_shortcuts.py)."""

    made = []

    def __init__(self, callbacks, on_changed=None, restore=False, setup=False):
        self.callbacks = callbacks
        self.on_changed, self.restore, self.setup_at_start = on_changed, restore, setup
        self.closed = False
        self.state, self.bound = "starting", {}
        self.calls = []
        FakeShortcuts.made.append(self)

    def setup(self):
        self.calls.append("setup")

    def configure(self):
        self.calls.append("configure")

    def become(self, state, bound=None):
        self.state, self.bound = state, bound or {}
        self.on_changed(self)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fake_shortcuts(monkeypatch):
    FakeShortcuts.made = []
    monkeypatch.setattr(Application, "shortcuts_factory", staticmethod(FakeShortcuts))
    return FakeShortcuts


def run_app(settings, steps, unique=False, use_tray=False):
    """Run the app; steps(app) is a generator yielding ms to wait between checks.

    unique=True registers it on the session bus (for remote activation tests); set
    CITELINE_APP_ID first so it can't collide with a Citeline you're running.
    """
    app = Application(settings=settings, use_tray=use_tray)
    if not unique:
        # Never hand off to a Citeline already running on this desktop's session
        # bus (the test would then pass without running anything).
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    errors = []
    finished = []

    def on_activate(_app):
        gen = steps(app)

        def advance():
            try:
                delay = next(gen)
            except StopIteration:
                finished.append(True)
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
    assert finished or getattr(app, "_quit_expected", False), "the test steps never ran"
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
        app._quit_expected = True
        app.on_tray_menu(MENU_QUIT)
        yield 5000  # never reached: quit ends run()
        raise AssertionError("quit didn't stop the app")

    run_app(settings, steps)


# --- phone remote -----------------------------------------------------------------------------

def _remote_call(port, token, path, payload=None):
    """HTTP from a worker thread (the app's main loop must keep running)."""
    import json
    import threading
    import urllib.request

    box = {}

    def run():
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                     data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"X-Citeline-Token": token})
        with urllib.request.urlopen(req, timeout=10) as resp:
            box["result"] = (resp.status, json.loads(resp.read()))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


def _refused(port):
    import socket
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
    except OSError:
        return True
    return False


@pytest.fixture
def remote_settings(settings):
    settings.set("remote_port", 0)  # any free port: tests never collide with a real one
    return settings


def test_remote_is_off_by_default(settings):
    def steps(app):
        assert app.remote is None
        yield 10

    run_app(settings, steps)


# --- actions: global shortcuts and CLI control ------------------------------------------


def test_actions_drive_the_dropdown(settings):
    def steps(app):
        assert set(ACTIONS) <= set(app.list_actions())
        app.start_prompter(SCRIPT)
        yield 600
        dropdown = app.dropdown
        dropdown.voice._engine_check = lambda: "not in tests"  # never open a real mic
        start = dropdown.controller.wpm
        app.activate_action("faster", None)
        assert dropdown.controller.wpm == start + 10
        app.activate_action("slower", None)
        app.activate_action("slower", None)
        assert dropdown.controller.wpm == start - 10
        assert app.editor.editor_speed.get_value() == start - 10  # editor follows
        for _ in range(50):  # frames arrive irregularly under Xvfb: wait for movement
            if dropdown.controller.progress_fraction > 0:
                break
            yield 100
        assert dropdown.controller.progress_fraction > 0
        app.activate_action("restart", None)
        assert dropdown.controller.progress_fraction == 0
        assert dropdown.is_running
        app.activate_action("play-pause", None)  # shown and playing -> pause, stays down
        assert not dropdown.is_running
        assert dropdown.state == "shown"
        app.activate_action("toggle-prompter", None)  # hide
        yield 600
        assert dropdown.state == "hidden"
        app.activate_action("play-pause", None)  # hidden -> slide down and play
        yield 600
        assert dropdown.state == "shown"
        assert dropdown.is_running
        app.activate_action("toggle-prompter", None)
        yield 600
        app.activate_action("toggle-prompter", None)  # show again
        yield 600
        assert dropdown.state == "shown"
        app.activate_action("toggle-voice", None)
        assert dropdown.voice_mode
        app.activate_action("toggle-voice", None)
        assert not dropdown.voice_mode

    run_app(settings, steps)


def test_actions_create_the_dropdown_if_needed(settings):
    def steps(app):
        assert app.dropdown is None
        start = settings.get("default_wpm")
        app.activate_action("faster", None)
        assert app.dropdown is not None
        assert app.dropdown.controller.wpm == start + 10
        yield 10

    run_app(settings, steps)


def test_enabling_the_setting_starts_the_remote_and_disabling_stops_it(remote_settings):
    def steps(app):
        assert app.remote is None
        remote_settings.set("remote_enabled", True)
        app.settings_changed("remote_enabled")
        assert app.remote is not None and app.remote.running
        token = remote_settings.get("remote_token")
        assert token  # made on first enable
        port, error = app.remote_status()
        assert port == app.remote.port and error is None
        thread, box = _remote_call(port, token, "/state")
        yield 500
        assert not thread.is_alive()
        status, state = box["result"]
        assert status == 200
        assert state["running"] is False and state["shown"] is False
        assert app.dropdown is None  # polling alone doesn't create the prompter

        remote_settings.set("remote_token", "new-token")
        app.settings_changed("remote_token")
        assert app.remote.token == "new-token" and app.remote.port == port  # re-keyed in place

        remote_settings.set("remote_enabled", False)
        app.settings_changed("remote_enabled")
        assert app.remote is None
        assert app.remote_status() == (None, None)
        assert _refused(port)

    run_app(remote_settings, steps)


def test_remote_enabled_at_startup_and_stopped_on_quit(remote_settings):
    remote_settings.set("remote_enabled", True)
    ports = []

    def steps(app):
        assert app.remote is not None
        ports.append(app.remote.port)
        yield 10

    app = run_app(remote_settings, steps)
    assert app.remote is None
    assert _refused(ports[0])


def test_remote_actions_drive_the_dropdown(remote_settings):
    remote_settings.set("remote_enabled", True)

    def steps(app):
        app.start_prompter(SCRIPT)
        yield 300
        port, token = app.remote.port, remote_settings.get("remote_token")
        thread, box = _remote_call(port, token, "/action", {"action": "play-pause"})
        yield 300
        assert box["result"][0] == 200
        assert not app.dropdown.is_running  # it was playing: paused
        assert box["result"][1]["running"] is False

        thread, box = _remote_call(port, token, "/action", {"action": "faster"})
        yield 300
        assert app.dropdown.controller.wpm == 150
        assert app.editor.editor_speed.get_value() == 150  # the slider follows
        assert box["result"][1]["wpm"] == 150

        thread, box = _remote_call(port, token, "/action", {"action": "jump", "fraction": 0.5})
        yield 300
        assert abs(app.dropdown.controller.progress_fraction - 0.5) < 0.05
        assert abs(box["result"][1]["progress"] - 0.5) < 0.05

        thread, box = _remote_call(port, token, "/action", {"action": "toggle-prompter"})
        yield 600
        assert app.dropdown.state == "hidden"
        thread, box = _remote_call(port, token, "/action", {"action": "play-pause"})
        yield 600
        assert app.dropdown.state == "shown" and app.dropdown.is_running  # like the tray's Play

    run_app(remote_settings, steps)


def test_remote_script_loads_paused_and_fills_the_editor(remote_settings):
    remote_settings.set("remote_enabled", True)

    def steps(app):
        port, token = app.remote.port, remote_settings.get("remote_token")
        text = "Good evening and welcome to the show " * 10
        thread, box = _remote_call(port, token, "/script", {"text": text, "name": "Take 2"})
        yield 600
        status, state = box["result"]
        assert status == 200
        assert app.dropdown.state == "shown"
        assert not app.dropdown.is_running  # shown, paused at the top
        assert app.dropdown.controller.word_count == 70
        assert app.dropdown.controller.progress_fraction == 0.0
        buf = app.editor.editor_buffer
        assert buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) == text
        assert app.editor.header_title.get_subtitle() == "Take 2"
        assert state["script_name"] == "Take 2" and state["running"] is False

    run_app(remote_settings, steps)


def test_remote_port_in_use_is_reported(remote_settings):
    import socket
    blocker = socket.socket()
    blocker.bind(("0.0.0.0", 0))
    blocker.listen(1)
    busy = blocker.getsockname()[1]
    remote_settings.set("remote_port", busy)
    remote_settings.set("remote_enabled", True)

    def steps(app):
        assert app.remote is not None
        assert app.remote.port != busy and app.remote_status()[0] == app.remote.port
        yield 10

    try:
        run_app(remote_settings, steps)
    finally:
        blocker.close()


def test_global_shortcuts_follow_the_setting(settings, fake_shortcuts):
    def steps(app):
        assert len(fake_shortcuts.made) == 1  # on by default, started at startup
        shortcuts = fake_shortcuts.made[0]
        assert app.global_shortcuts is shortcuts
        assert sorted(shortcuts.callbacks) == sorted(ACTIONS)
        start = settings.get("default_wpm")
        shortcuts.callbacks["faster"]()  # a key press arrives from the portal
        assert app.dropdown.controller.wpm == start + 10
        settings.set("global_shortcuts", False)
        app.settings_changed("global_shortcuts")
        assert shortcuts.closed
        assert app.global_shortcuts is None
        settings.set("global_shortcuts", True)
        app.settings_changed("global_shortcuts")
        assert len(fake_shortcuts.made) == 2
        assert not fake_shortcuts.made[1].closed
        yield 10

    run_app(settings, steps)
    assert fake_shortcuts.made[1].closed  # closed on shutdown


def test_global_shortcuts_off_in_settings(settings, fake_shortcuts):
    settings.set("global_shortcuts", False)

    def steps(app):
        assert fake_shortcuts.made == []
        assert app.global_shortcuts is None
        yield 10

    run_app(settings, steps)


def test_cli_flag_controls_the_running_instance(settings, tmp_path, monkeypatch):
    """`citeline --faster` from a second process reaches this one."""
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        pytest.skip("needs a D-Bus session bus (CI runs under dbus-run-session)")
    import uuid
    monkeypatch.setenv("CITELINE_APP_ID", f"io.github.brent_holden.CitelineTest{uuid.uuid4().hex[:8]}")
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PYTHONPATH=repo)

    def steps(app):
        app.start_prompter(SCRIPT)
        yield 50
        start = app.dropdown.controller.wpm
        proc = subprocess.Popen([sys.executable, "-m", "citeline.main", "--faster"],
                                cwd=repo, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(300):  # keep our loop running while it talks to us
                if proc.poll() is not None:
                    break
                yield 50
            assert proc.returncode == 0, proc.stderr.read()
        finally:
            if proc.poll() is None:
                proc.kill()
        for _ in range(40):
            if app.dropdown.controller.wpm == start + 10:
                break
            yield 50
        assert app.dropdown.controller.wpm == start + 10

    run_app(settings, steps, unique=True)


# --- lifecycle and wiring edge cases --------------------------------------------------------------

@pytest.fixture
def no_speech_engine(monkeypatch):
    """toggle-voice on a drop-down the action itself creates: never load a model or open a mic."""
    from citeline.speech import engine
    monkeypatch.setattr(engine, "engine_available", lambda: "not in tests")


@pytest.mark.parametrize("action", ACTIONS)
def test_every_action_works_before_the_dropdown_exists(settings, action, no_speech_engine):
    def steps(app):
        assert app.dropdown is None
        app.activate_action(action, None)  # a global shortcut / CLI flag as the first thing
        assert app.dropdown is not None
        yield 600
        if action in ("toggle-prompter", "play-pause"):
            assert app.dropdown.state == "shown"
        app.activate_action(action, None)  # and again, now that it exists
        yield 600

    run_app(settings, steps)


def test_settings_changes_before_the_dropdown_exists(settings):
    def steps(app):
        for key in ("dropdown_width", "default_wpm", "font_size", "scroll_mode", "remote_port",
                    "remote_token", "global_shortcuts", "no_such_key"):
            app.settings_changed(key)
        assert app.dropdown is None  # nothing created just to apply settings
        assert app.remote is None    # remote still off
        app.set_speed(200)           # editor slider with no drop-down: no-op
        app.on_tray_scroll(-120)     # tray scroll with no drop-down: no-op
        app._sync_tray_menu()        # no tray, no drop-down: no-op
        assert app.dropdown is None
        yield 10

    run_app(settings, steps)


def test_tray_menu_routes_without_a_dropdown(settings):
    def steps(app):
        app.tray = FakeTray()
        app.editor.set_visible(False)
        app.on_tray_menu(MENU_PLAY)  # nothing loaded: opens the editor instead of an empty prompter
        yield 100
        assert app.dropdown is None and app.editor.get_visible()
        app.on_tray_menu(4)  # Edit Script…
        app.on_tray_menu(12345)  # unknown id from the bus: ignored
        app.on_tray_menu(-1)
        yield 50
        assert app.dropdown is None

    run_app(settings, steps)


def test_shutdown_closes_tray_and_saves_the_draft(settings, monkeypatch):
    closed, saved = [], []

    class ClosingTray(FakeTray):
        def close(self):
            closed.append(True)

    def steps(app):
        app.tray = ClosingTray()
        monkeypatch.setattr(app.editor, "save_draft_now", lambda: saved.append(True) or True)
        yield 10

    app = run_app(settings, steps)
    assert closed == [True] and saved == [True]
    assert app.global_shortcuts is None


def test_remote_port_change_moves_the_server(remote_settings):
    import socket

    def steps(app):
        remote_settings.set("remote_enabled", True)
        app.settings_changed("remote_enabled")
        first = app.remote
        old_port = first.port
        # pick a definitely-free port for the new setting
        probe = socket.socket()
        probe.bind(("0.0.0.0", 0))
        new_port = probe.getsockname()[1]
        probe.close()
        remote_settings.set("remote_port", new_port)
        app.settings_changed("remote_port")
        assert app.remote is not first and not first.running
        assert app.remote.port == new_port
        assert _refused(old_port)
        token = remote_settings.get("remote_token")
        thread, box = _remote_call(new_port, token, "/state")
        yield 500
        assert box["result"][0] == 200

    run_app(remote_settings, steps)


def test_remote_without_any_free_port_reports_the_error(remote_settings, monkeypatch):
    from citeline import remote as remote_module

    def no_ports(self):
        raise OSError("no free port in 8765–8774: [Errno 98] Address already in use")

    monkeypatch.setattr(remote_module.RemoteServer, "start", no_ports)
    remote_settings.set("remote_enabled", True)

    def steps(app):
        assert app.remote is None
        port, error = app.remote_status()
        assert port is None and "no free port" in error
        remote_settings.set("remote_enabled", False)
        app.settings_changed("remote_enabled")
        assert app.remote_status() == (None, None)  # error cleared when switched off
        yield 10

    run_app(remote_settings, steps)


def test_rapid_toggling_leaks_no_servers_or_sessions(remote_settings, fake_shortcuts):
    from citeline import remote as remote_module

    started = []
    real_start = remote_module.RemoteServer.start

    def tracking_start(self):
        started.append(self)
        return real_start(self)

    def steps(app):
        remote_module.RemoteServer.start = tracking_start
        try:
            for i in range(10):
                on = i % 2 == 0
                remote_settings.set("remote_enabled", on)
                app.settings_changed("remote_enabled")
                remote_settings.set("global_shortcuts", not on)
                app.settings_changed("global_shortcuts")
                app.settings_changed("remote_token")  # re-key mid-flight
        finally:
            remote_module.RemoteServer.start = real_start
        # ended with remote off (i=9) and shortcuts on
        assert app.remote is None
        assert all(not s.running for s in started) and len(started) == 5
        live = [s for s in fake_shortcuts.made if not s.closed]
        assert live == [app.global_shortcuts]
        yield 10

    run_app(remote_settings, steps)
    assert all(s.closed for s in fake_shortcuts.made)


def test_remote_request_during_quit_does_not_hang(remote_settings):
    import threading

    remote_settings.set("remote_enabled", True)
    threads = []

    def steps(app):
        app._quit_expected = True
        port, token = app.remote.port, remote_settings.get("remote_token")

        def request():
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:{port}/action", data=b'{"action": "faster"}',
                                         headers={"X-Citeline-Token": token})
            try:
                urllib.request.urlopen(req, timeout=10).close()
            except Exception:  # noqa: BLE001 - a 503 or a reset connection is fine here
                pass

        thread = threading.Thread(target=request, daemon=True)
        thread.start()
        threads.append(thread)
        app.quit()  # before the main loop gets to the request
        yield 5000
        raise AssertionError("quit didn't stop the app")

    app = run_app(remote_settings, steps)
    assert app.remote is None
    threads[0].join(8)
    assert not threads[0].is_alive()  # answered (503) or cut off, never stuck


# --- living in the tray ----------------------------------------------------------------------

class StartupTray:
    """Stands in for the StatusNotifierItem (the real menu, no D-Bus)."""

    def __init__(self):
        from citeline.tray import MenuItem, TrayMenu
        self.menu = TrayMenu([MenuItem(1, "Show Prompter"), MenuItem(2, "Play")])
        self.closed = False

    def update_menu(self):
        pass

    def close(self):
        self.closed = True


@pytest.fixture
def fake_tray(monkeypatch):
    """A tray host is present; the tray and the autostart portal are fakes."""
    import citeline.application as application
    requests = []
    monkeypatch.setattr(application, "tray_host_available", lambda *a: True)
    monkeypatch.setattr(application.Application, "_start_tray",
                        lambda self: setattr(self, "tray", StartupTray()))
    monkeypatch.setattr(application.Application, "autostart_requester",
                        staticmethod(requests.append))
    return requests


def test_starts_in_the_tray_without_a_window(settings, fake_tray):
    def steps(app):
        yield 100
        assert app.tray is not None
        assert app.editor is not None and not app.editor.get_visible()
        assert settings.get("tray_hint_shown") is True   # told once
        app.activate()                                    # launched again: the editor
        yield 50
        assert app.editor.get_visible()

    run_app(settings, steps, use_tray=True)


def test_autostart_follows_the_setting(settings, fake_tray):
    def steps(app):
        assert fake_tray == [True]                        # on by default, asked at startup
        settings.set("start_at_login", False)
        app.settings_changed("start_at_login")
        assert fake_tray == [True, False]
        yield 10

    run_app(settings, steps, use_tray=True)


def test_without_a_tray_host_the_editor_opens(settings, monkeypatch):
    import citeline.application as application
    monkeypatch.setattr(application, "tray_host_available", lambda *a: False)
    monkeypatch.setattr(application.Application, "autostart_requester", staticmethod(lambda e: None))

    def steps(app):
        yield 100
        assert app.tray is None
        assert app.editor.get_visible()                   # otherwise nothing would show

    run_app(settings, steps, use_tray=True)


@pytest.fixture
def no_tray(monkeypatch):
    import citeline.application as application
    monkeypatch.setattr(application, "tray_host_available", lambda *a: False)
    monkeypatch.setattr(application.Application, "autostart_requester", staticmethod(lambda e: None))


def test_without_a_tray_closing_the_editor_keeps_it_running(settings, no_tray):
    """No tray icon: the editor hides on close, the app (and its drop-down) carries on."""
    quit_calls = []

    def steps(app):
        yield 100
        app.connect("shutdown", lambda *_: quit_calls.append(True))
        app.editor.set_script_from_text("Hello there, this is a script.")  # starts the drop-down
        yield 100
        assert app.dropdown is not None and app.dropdown.get_visible()
        app.editor.close()
        yield 100
        assert not app.editor.get_visible()
        assert app.editor in app.get_windows()           # hidden, not destroyed
        assert app.dropdown.get_visible() and not quit_calls
        assert settings.get("running_hint_shown") is True  # told once
        app.activate()                                    # opened again: the editor is back
        yield 50
        assert app.editor.get_visible()
        app.dropdown.slide_up()                           # nothing on screen at all...
        app.editor.close()
        yield 600
        assert not quit_calls                             # ...and still running

    run_app(settings, steps, use_tray=True)


def test_the_running_hint_is_not_shown_with_a_tray(settings, fake_tray):
    def steps(app):
        yield 100
        app.activate()
        yield 50
        app.editor.close()
        yield 50
        assert not app.editor.get_visible()
        assert settings.get("running_hint_shown") is False

    run_app(settings, steps, use_tray=True)


def test_quit_from_the_editor_menu_ends_the_app(settings, no_tray):
    ended = []

    def steps(app):
        yield 100
        app.connect("shutdown", lambda *_: ended.append(True))
        assert app.get_accels_for_action("app.quit") == ["<Control>q"]
        items = [app.editor.main_menu.get_item_link(i, "section")
                 for i in range(app.editor.main_menu.get_n_items())]
        actions = [m.get_item_attribute_value(j, "action", None).get_string()
                   for m in items for j in range(m.get_n_items())]
        assert "app.quit" in actions
        app._quit_expected = True
        app.activate_action("quit", None)
        yield 2000                                        # run() returns well before this

    run_app(settings, steps, use_tray=True)
    assert ended


def test_a_script_on_the_command_line_still_starts(settings, fake_tray):
    def steps(app):
        yield 300
        assert app.dropdown is not None and app.dropdown.is_running

    app = Application(script=SCRIPT, settings=settings, use_tray=True)
    app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    errors = []

    def on_activate(_app):
        gen = steps(app)

        def advance():
            try:
                GLib.timeout_add(next(gen), advance)
            except StopIteration:
                app.quit()
            except Exception as exc:
                errors.append(exc)
                app.quit()
            return False

        GLib.idle_add(advance)

    app.connect("activate", on_activate)
    GLib.timeout_add(20000, app.quit)
    assert app.run([]) == 0
    if errors:
        raise errors[0]


# --- system-wide shortcuts never prompt at startup ------------------------------------------

def test_startup_does_not_ask_to_set_up_shortcuts(settings, fake_shortcuts):
    def steps(app):
        shortcuts = fake_shortcuts.made[0]
        assert shortcuts.setup_at_start is False and shortcuts.restore is False
        assert app.shortcuts_state() == ("starting", {})
        yield 10
    run_app(settings, steps)


def test_confirmed_shortcuts_are_restored_and_remembered(settings, fake_shortcuts):
    from citeline.settings import SettingsStore
    seen = []

    def steps(app):
        app.add_shortcuts_listener(lambda: seen.append(app.shortcuts_state()[0]))
        shortcuts = fake_shortcuts.made[0]
        shortcuts.become("ready", {"play-pause": "Ctrl+Alt+Space"})
        assert SettingsStore(path=settings.path).get("shortcuts_set_up") is True
        shortcuts.become("needs-setup")  # cancelled / removed in the desktop's settings
        assert SettingsStore(path=settings.path).get("shortcuts_set_up") is False
        app.setup_shortcuts()
        app.configure_shortcuts()
        assert shortcuts.calls == ["setup", "configure"]
        yield 10
    run_app(settings, steps)
    assert seen == ["ready", "needs-setup"]

    def nothing(app):
        yield 10
    settings.set("shortcuts_set_up", True)
    run_app(settings, nothing)
    assert fake_shortcuts.made[-1].restore is True  # re-binds silently, no dialog


def test_switching_shortcuts_on_in_settings_sets_them_up(settings, fake_shortcuts):
    settings.set("global_shortcuts", False)

    def steps(app):
        assert app.shortcuts_state() == ("off", {})
        settings.set("global_shortcuts", True)
        app.settings_changed("global_shortcuts")
        assert fake_shortcuts.made[-1].setup_at_start is True  # the user asked: show the dialog
        yield 10
    run_app(settings, steps)


# --- About ----------------------------------------------------------------------------------

def test_tray_menu_has_about_before_quit(settings, monkeypatch):
    import citeline.tray as tray
    from citeline.application import MENU_ABOUT, MENU_QUIT
    made = []

    class CapturingTray:
        def __init__(self, app_id, title, icon, menu, **kwargs):
            self.menu = menu
            made.append(self)

        def update_menu(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(tray, "Tray", CapturingTray)

    def steps(app):
        app._start_tray()
        ids = [i.id for i in made[0].menu.items]
        labels = {i.id: i.label for i in made[0].menu.items}
        assert labels[MENU_ABOUT] == "About"
        assert ids.index(MENU_ABOUT) == ids.index(MENU_QUIT) - 1  # About, then Quit (as in Airway)
        yield 10

    run_app(settings, steps)


def test_tray_about_opens_over_the_editor_or_alone(settings, monkeypatch):
    from citeline.application import MENU_ABOUT
    shown = []
    monkeypatch.setattr(Application, "about_presenter",
                        staticmethod(lambda parent: shown.append(parent) or "dialog"))

    def steps(app):
        app.editor.present()
        yield 50
        app.on_tray_menu(MENU_ABOUT)
        assert shown == [app.editor] and app.about == "dialog"
        app.editor.set_visible(False)
        app.on_tray_menu(MENU_ABOUT)
        assert shown[-1] is None  # editor hidden: a window of its own
        yield 10

    run_app(settings, steps)


def test_about_dialog_really_opens(settings):
    from gi.repository import Adw

    def steps(app):
        about = app.show_about()
        assert isinstance(about, Adw.AboutDialog)
        yield 200
        assert about.get_root() is not None  # presented
        about.close()
        yield 50

    run_app(settings, steps)


def test_editor_menu_accelerators_are_the_applications(settings):
    def steps(app):
        assert app.get_accels_for_action("win.settings") == ["<Control>comma"]
        assert app.get_accels_for_action("win.shortcuts") == ["<Control>question"]
        assert app.editor._local_accels is None  # no second copy on the window
        yield 10

    run_app(settings, steps)


def test_editor_menu_about_opens_over_the_editor(settings, monkeypatch):
    shown = []
    monkeypatch.setattr(Application, "about_presenter",
                        staticmethod(lambda parent: shown.append(parent) or "dialog"))

    def steps(app):
        app.editor.present()
        yield 50
        app.editor.activate_action("win.about", None)
        assert shown == [app.editor] and app.about == "dialog"
        yield 10

    run_app(settings, steps)


def test_editor_menu_settings_and_shortcuts_open_over_the_editor(settings):
    from gi.repository import Adw

    from citeline.settings_dialog import SettingsDialog

    def steps(app):
        app.editor.present()
        yield 50
        app.editor.activate_action("win.settings", None)
        assert isinstance(app.editor.get_visible_dialog(), SettingsDialog)
        app.editor.get_visible_dialog().force_close()
        yield 50
        app.editor.activate_action("win.shortcuts", None)
        assert isinstance(app.editor.get_visible_dialog(), Adw.ShortcutsDialog)
        app.editor.get_visible_dialog().force_close()
        yield 50

    run_app(settings, steps)
