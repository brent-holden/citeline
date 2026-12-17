"""Entry point for the teleprompter application."""

import os
import sys

from teleprompter.script import Script, ScriptError

DEMO_TEXT = """\
Welcome to Teleprompter Classic.

This is a sample script so you can try the prompter right away.
Use the slider or the Up and Down arrow keys to change the reading
speed. Press Space to pause and resume.

Click anywhere in the text to jump to that spot. Press F for
fullscreen, and Escape to leave it.

Paste your own script, or open a .txt or .md file, whenever you're
ready to record. Happy reading!
"""


def main(argv=None) -> int:
    """Run the teleprompter. Accepts an optional path to a script file."""
    from teleprompter.application import Application

    args = sys.argv[1:] if argv is None else argv
    script = None
    if args:
        try:
            script = Script.from_file(args[0])
        except ScriptError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    elif os.environ.get("TELEPROMPTER_DEMO"):
        script = Script(text=DEMO_TEXT, name="Demo")

    app = Application(script=script)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
