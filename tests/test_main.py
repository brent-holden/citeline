"""Entry-point tests: run the real launch paths in a subprocess (headless).

A missing script file makes main() fail before any window opens, so these
prove main() actually runs — `python3 -m teleprompter.main` once silently
did nothing for lack of an `if __name__ == "__main__"` guard.
"""

import os
import subprocess
import sys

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
