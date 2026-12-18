"""Entry point for Citeline."""

import argparse
import os
import sys

from citeline.i18n import N_, _
from citeline.script import Script, ScriptError

DEMO_TEXT = """\
Welcome to Citeline Classic.

This is a sample script so you can try the prompter right away.
Press Space to pause and resume, and the Up and Down arrow keys to
change the reading speed. Hover over the prompter for its controls.

Click anywhere in the text to jump to that spot. Escape slides the
prompter away; click the tray icon to bring it back.

Paste your own script, or open a .txt or .md file, whenever you're
ready to record. Happy reading!
"""


# CLI flag -> application action (application.ACTIONS), sent to the running
# instance: bind these to keys in GNOME Settings if global shortcuts aren't available.
# The help texts are translated when the parser is built.
CONTROL_FLAGS = {
    "--toggle": ("toggle-prompter", N_("show or hide the prompter")),
    "--play-pause": ("play-pause", N_("play or pause (shows the prompter if hidden)")),
    "--faster": ("faster", N_("scroll 10 wpm faster")),
    "--slower": ("slower", N_("scroll 10 wpm slower")),
    "--restart": ("restart", N_("back to the start of the script")),
    "--toggle-voice": ("toggle-voice", N_("voice follow on/off")),
}


# GTK draws at exactly the display's fractional scale (e.g. 125%) through this
# Wayland protocol, and GNOME's window cast (Google Meet, OBS window share)
# then shows only the top-left part of the window. Without it GTK draws at
# the next integer scale and GNOME downscales, which casts correctly.
FRACTIONAL_SCALE_PROTOCOL = "wp_fractional_scale_manager_v1"


def gdk_wayland_disable(current, keep_fractional: bool):
    """The GDK_WAYLAND_DISABLE value to set, or None to leave it alone.

    CITELINE_FRACTIONAL_SCALING=1 keeps GTK's fractional scaling."""
    current = current or ""
    if keep_fractional or FRACTIONAL_SCALE_PROTOCOL in current.replace(",", ":").replace(" ", ":").split(":"):
        return None
    return f"{current}:{FRACTIONAL_SCALE_PROTOCOL}" if current else FRACTIONAL_SCALE_PROTOCOL


def parse_args(args) -> argparse.Namespace:
    """script (path or None) and action (application action name or None)."""
    parser = argparse.ArgumentParser(
        prog="citeline",
        description=_("A teleprompter that drops down from the top of the screen."),
        epilog=_("The control flags act on the running Citeline (starting it if it "
                 "isn't running), so you can bind them to keyboard shortcuts."),
    )
    parser.add_argument("script", nargs="?", help=_("a .txt or .md script to load and start"))
    controls = parser.add_mutually_exclusive_group()
    for flag, (action, help_text) in CONTROL_FLAGS.items():
        controls.add_argument(flag, dest="action", action="store_const", const=action,
                              help=_(help_text))
    parsed = parser.parse_args(args)
    if parsed.script and parsed.action:
        parser.error(_("a control flag can't be combined with a script"))
    return parsed


def send_action(app, action: str) -> bool:
    """Activate action in the already-running instance; False if none is running."""
    from gi.repository import GLib

    try:
        app.register(None)
    except GLib.Error as exc:
        # Translators: a command-line error
        print(_("error: couldn't reach the session bus: {error}").format(error=exc.message), file=sys.stderr)
        return False
    if not app.get_is_remote():
        return False
    app.activate_action(action, None)
    app.get_dbus_connection().flush_sync(None)
    return True


def main(argv=None) -> int:
    """Run Citeline. Accepts an optional path to a script file."""
    from citeline import i18n
    from citeline.overlay import want_x11_backend

    i18n.init()  # before any string is shown (argparse help included)
    from citeline import legacy
    from citeline.settings import SettingsStore

    legacy.migrate()  # folders named "teleprompter" before the rename

    settings = SettingsStore()
    # The drop-down needs XWayland on Wayland (GNOME won't let a native
    # Wayland window position itself). Must be decided before GTK loads.
    if settings.get("display_mode") == "dropdown" and want_x11_backend():
        os.environ["GDK_BACKEND"] = "x11"
    disable = gdk_wayland_disable(os.environ.get("GDK_WAYLAND_DISABLE"),
                                  os.environ.get("CITELINE_FRACTIONAL_SCALING") == "1")
    if disable:
        os.environ["GDK_WAYLAND_DISABLE"] = disable

    from citeline.application import Application

    args = parse_args(sys.argv[1:] if argv is None else argv)
    script = None
    if args.script:
        try:
            script = Script.from_file(args.script)
        except ScriptError as exc:
            print(_("error: {error}").format(error=exc), file=sys.stderr)
            return 1
    elif os.environ.get("CITELINE_DEMO"):
        script = Script(text=DEMO_TEXT, name="Demo")

    app = Application(script=script, settings=settings)
    if args.action and send_action(app, args.action):
        return 0
    # Nothing running yet: start normally (there's no script to act on yet).
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
