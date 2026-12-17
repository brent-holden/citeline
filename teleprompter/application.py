"""Adw.Application glue."""

import gi

gi.require_version("Adw", "1")

from gi.repository import Adw  # noqa: E402

from teleprompter.window import MainWindow  # noqa: E402


class Application(Adw.Application):
    """Teleprompter Classic application."""

    def __init__(self, script=None) -> None:
        super().__init__(application_id="io.github.brent_holden.Teleprompter")
        self._script = script

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        # A teleprompter reads best light-on-dark; match the chrome to it.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            win = MainWindow(application=self, script=self._script)
        win.present()
