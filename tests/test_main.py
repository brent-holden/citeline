"""Entry-point tests: run the real launch paths in a subprocess (headless).

A missing script file makes main() fail before any window opens, so these
prove main() actually runs — `python3 -m citeline.main` once silently
did nothing for lack of an `if __name__ == "__main__"` guard.
"""

import os
import subprocess
import sys

import pytest

from citeline.main import CONTROL_FLAGS, parse_args

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd):
    env = dict(os.environ, PYTHONPATH=REPO)  # test this checkout, not an installed copy
    return subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=60)


def test_module_entry_point_runs_main(tmp_path):
    missing = str(tmp_path / "nope.txt")
    result = run([sys.executable, "-m", "citeline.main", missing])
    assert result.returncode == 1
    assert "nope.txt" in result.stderr


def test_packaged_launcher_runs_main(tmp_path):
    missing = str(tmp_path / "nope.txt")
    result = run(["sh", os.path.join(REPO, "packaging", "citeline.sh"), missing])
    assert result.returncode == 1
    assert "nope.txt" in result.stderr


@pytest.mark.parametrize("flag, action", [
    ("--toggle", "toggle-prompter"),
    ("--play-pause", "play-pause"),
    ("--faster", "faster"),
    ("--slower", "slower"),
    ("--restart", "restart"),
    ("--toggle-voice", "toggle-voice"),
])
def test_control_flags_map_to_actions(flag, action):
    args = parse_args([flag])
    assert args.action == action
    assert args.script is None


def test_every_control_flag_is_an_application_action():
    from citeline.application import ACTIONS  # noqa: PLC0415

    assert sorted(action for action, _help in CONTROL_FLAGS.values()) == sorted(ACTIONS)


def test_script_argument_still_works():
    args = parse_args(["talk.md"])
    assert args.script == "talk.md"
    assert args.action is None
    assert parse_args([]).script is None


@pytest.mark.parametrize("argv", [["--faster", "--slower"], ["talk.md", "--toggle"]])
def test_conflicting_arguments_are_rejected(argv):
    with pytest.raises(SystemExit) as exc:
        parse_args(argv)
    assert exc.value.code == 2


def test_help_lists_control_flags():
    result = run([sys.executable, "-m", "citeline.main", "--help"])
    assert result.returncode == 0
    for flag in CONTROL_FLAGS:
        assert flag in result.stdout


# --- main() in-process, with the GUI faked out ------------------------------------------------------

class FakeApplication:
    """Records what main() hands the app; run() returns at once."""

    instances = []
    remote = False

    def __init__(self, script=None, settings=None):
        self.script, self.settings = script, settings
        self.ran = None
        self.activated = []
        FakeApplication.instances.append(self)

    def register(self, _cancellable):
        pass

    def get_is_remote(self):
        return FakeApplication.remote

    def activate_action(self, name, param):
        self.activated.append((name, param))

    def get_dbus_connection(self):
        return type("Conn", (), {"flush_sync": lambda self, c: None})()

    def run(self, argv):
        self.ran = argv
        return 0


@pytest.fixture
def fake_app(monkeypatch):
    from citeline import application, overlay
    FakeApplication.instances = []
    FakeApplication.remote = False
    monkeypatch.setattr(application, "Application", FakeApplication)
    monkeypatch.setattr(overlay, "want_x11_backend", lambda: False)
    monkeypatch.delenv("CITELINE_DEMO", raising=False)
    return FakeApplication


def test_main_loads_the_script_argument(tmp_path, fake_app):
    from citeline.main import main
    f = tmp_path / "talk.md"
    f.write_text("Hello there\n", encoding="utf-8")
    assert main([str(f)]) == 0
    (app,) = fake_app.instances
    assert app.script.text == "Hello there\n" and app.script.name == "talk.md"
    assert app.ran == []  # GTK never sees our argv


def test_main_rejects_a_bad_document_without_a_traceback(tmp_path, fake_app, capsys):
    from citeline.main import main
    import zipfile
    bad = tmp_path / "deep.docx"
    inner = "<w:sdt>" * 5000 + "</w:sdt>" * 5000
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   f"<w:body>{inner}</w:body></w:document>")
    assert main([str(bad)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: deep.docx:") and "Traceback" not in err
    assert fake_app.instances == []  # failed before any app was made


def test_main_rejects_non_utf8_text(tmp_path, fake_app, capsys):
    from citeline.main import main
    f = tmp_path / "latin1.txt"
    f.write_bytes(b"caf\xe9\n")
    assert main([str(f)]) == 1
    assert "not valid UTF-8" in capsys.readouterr().err


def test_main_demo_script(fake_app, monkeypatch):
    from citeline.main import DEMO_TEXT, main
    monkeypatch.setenv("CITELINE_DEMO", "1")
    assert main([]) == 0
    assert fake_app.instances[0].script.text == DEMO_TEXT


def test_control_flag_reaches_a_running_instance(fake_app):
    from citeline.main import main
    fake_app.remote = True
    assert main(["--play-pause"]) == 0
    (app,) = fake_app.instances
    assert app.activated == [("play-pause", None)]
    assert app.ran is None  # didn't start a second copy


def test_control_flag_with_nothing_running_starts_the_app(fake_app):
    from citeline.main import main
    assert main(["--faster"]) == 0
    (app,) = fake_app.instances
    assert app.activated == [] and app.ran == []


def test_send_action_without_a_session_bus(capsys):
    from gi.repository import GLib
    from citeline.main import send_action

    class NoBus(FakeApplication):
        def register(self, _cancellable):
            raise GLib.Error("Cannot autolaunch D-Bus without X11 $DISPLAY")

    app = NoBus()
    assert send_action(app, "faster") is False
    assert app.activated == []
    assert "couldn't reach the session bus" in capsys.readouterr().err


@pytest.mark.parametrize("mode, x11, expected", [
    ("dropdown", True, "x11"), ("dropdown", False, None), ("window", True, None)])
def test_main_picks_the_backend_before_gtk(fake_app, monkeypatch, mode, x11, expected):
    from citeline import overlay
    from citeline.main import main
    from citeline.settings import SettingsStore
    s = SettingsStore()
    s.set("display_mode", mode)
    s.save()
    monkeypatch.setattr(overlay, "want_x11_backend", lambda: x11)
    monkeypatch.setenv("GDK_BACKEND", "")  # records the original so main()'s change is undone
    monkeypatch.delenv("GDK_BACKEND")
    assert main([]) == 0
    assert os.environ.get("GDK_BACKEND") == expected


@pytest.mark.parametrize("argv", [["--nope"], ["a.md", "b.md"], ["--toggle", "--toggle-voice"]])
def test_bad_command_lines_exit_2(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        parse_args(argv)
    assert exc.value.code == 2
    assert "usage: citeline" in capsys.readouterr().err


def test_fractional_scaling_is_turned_off_for_window_casts():
    from citeline.main import gdk_wayland_disable, FRACTIONAL_SCALE_PROTOCOL as P
    assert gdk_wayland_disable(None, False) == P
    assert gdk_wayland_disable("", False) == P
    assert gdk_wayland_disable("wp_presentation", False) == f"wp_presentation:{P}"
    assert gdk_wayland_disable(f"a,{P}", False) is None  # already there
    assert gdk_wayland_disable(None, True) is None        # CITELINE_FRACTIONAL_SCALING=1
