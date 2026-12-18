"""Entry-point tests: run the real launch paths in a subprocess (headless).

A missing script file makes main() fail before any window opens, so these
prove main() actually runs — `python3 -m teleprompter.main` once silently
did nothing for lack of an `if __name__ == "__main__"` guard.
"""

import os
import subprocess
import sys

import pytest

from teleprompter.main import CONTROL_FLAGS, parse_args

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(cmd):
    env = dict(os.environ, PYTHONPATH=REPO)  # test this checkout, not an installed copy
    return subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=60)


def test_module_entry_point_runs_main(tmp_path):
    missing = str(tmp_path / "nope.txt")
    result = run([sys.executable, "-m", "teleprompter.main", missing])
    assert result.returncode == 1
    assert "nope.txt" in result.stderr


def test_packaged_launcher_runs_main(tmp_path):
    missing = str(tmp_path / "nope.txt")
    result = run(["sh", os.path.join(REPO, "packaging", "teleprompter.sh"), missing])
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
    from teleprompter.application import ACTIONS  # noqa: PLC0415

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
    result = run([sys.executable, "-m", "teleprompter.main", "--help"])
    assert result.returncode == 0
    for flag in CONTROL_FLAGS:
        assert flag in result.stdout
