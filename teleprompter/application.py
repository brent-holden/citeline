"""Adw.Application: the tray icon, the editor window and the drop-down prompter."""

import os

import gi

gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib  # noqa: E402

from teleprompter.settings import SettingsStore  # noqa: E402
from teleprompter.window import MainWindow  # noqa: E402

APP_ID = "io.github.brent_holden.Teleprompter"
TRAY_ICON = f"{APP_ID}-symbolic"
SCROLL_WPM_STEP = 10

# Tray menu item ids
MENU_SHOW, MENU_PLAY, MENU_EDIT, MENU_OPEN, MENU_SETTINGS, MENU_QUIT = 1, 2, 4, 5, 6, 8


def _source_icon_dir() -> str:
    """data/icons when running from a checkout, so the tray finds its icon."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "data", "icons")
    return path if os.path.isdir(path) else ""


def tray_host_available(connection=None) -> bool:
    """True when something shows StatusNotifierItems (GNOME AppIndicator, KDE…)."""
    try:
        conn = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = conn.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)),
            None, Gio.DBusCallFlags.NONE, 1000, None,
        )
        return bool(reply.unpack()[0])
    except GLib.Error:
        return False


class Application(Adw.Application):
    """Teleprompter: lives in the tray; the prompter drops down from the top."""

    def __init__(self, script=None, settings: SettingsStore | None = None, use_tray: bool = True) -> None:
        super().__init__(application_id=APP_ID)
        self._script = script
        self.settings = settings
        self.use_tray = use_tray
        self.tray = None
        self.dropdown = None
        self.editor: MainWindow | None = None

    # --- lifecycle -----------------------------------------------------------------

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        # A teleprompter reads best light-on-dark; match the chrome to it.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        if self.settings is None:
            self.settings = SettingsStore()
        if self.use_tray and tray_host_available():
            self._start_tray()

    def do_activate(self) -> None:
        editor = self._ensure_editor()
        editor.present()
        if self._script is not None:
            script, self._script = self._script, None
            editor.set_script(script)

    def do_shutdown(self) -> None:
        if self.editor is not None:
            self.editor.save_draft_now()  # don't lose the last second of typing
        if self.tray is not None:
            self.tray.close()
        Adw.Application.do_shutdown(self)

    def _ensure_editor(self) -> MainWindow:
        if self.editor is None:
            self.editor = MainWindow(application=self, settings=self.settings)
            # With a tray icon, closing the editor keeps the app running.
            self.editor.set_hide_on_close(self.tray is not None)
        return self.editor

    # --- prompter ------------------------------------------------------------------

    @property
    def uses_dropdown(self) -> bool:
        return self.settings.get("display_mode") == "dropdown"

    def _ensure_dropdown(self):
        if self.dropdown is None:
            from teleprompter.dropdown import DropdownWindow

            self.dropdown = DropdownWindow(self.settings, application=self)
            self.dropdown.on_state_changed = lambda *_: self._sync_tray_menu()
            self.dropdown.on_speed_changed = self._on_dropdown_speed
            self.dropdown.on_mode_changed = self._on_dropdown_mode
        return self.dropdown

    def start_prompter(self, script) -> None:
        """Load script into the drop-down, slide it down and start (with countdown)."""
        dropdown = self._ensure_dropdown()
        dropdown.set_script(script)
        dropdown.start()

    def toggle_prompter(self) -> None:
        if self.dropdown is None:
            self.activate()  # nothing loaded yet: open the editor
        else:
            self.dropdown.toggle()

    def settings_changed(self, key: str) -> None:
        if self.dropdown is not None:
            self.dropdown.apply_settings()
            if key == "default_wpm":
                self.dropdown.set_speed(self.settings.get("default_wpm"))

    def set_speed(self, wpm: float) -> None:
        """Editor slider moved: apply live to the drop-down."""
        if self.dropdown is not None and round(self.dropdown.controller.wpm) != round(wpm):
            self.dropdown.set_speed(wpm)

    def _on_dropdown_mode(self, mode: str) -> None:
        if self.editor is not None:
            self.editor.sync_mode(mode)

    def _on_dropdown_speed(self, wpm: float) -> None:
        """Speed changed in the drop-down (keys/buttons/tray): move the editor slider."""
        if self.editor is not None:
            self.editor.sync_speed(wpm)

    # --- tray -------------------------------------------------------------------------

    def _start_tray(self) -> None:
        from teleprompter.tray import SEPARATOR, MenuItem, Tray, TrayMenu

        menu = TrayMenu([
            MenuItem(MENU_SHOW, "Show Prompter"),
            MenuItem(MENU_PLAY, "Play"),
            MenuItem(3, SEPARATOR),
            MenuItem(MENU_EDIT, "Edit Script…"),
            MenuItem(MENU_OPEN, "Open Script…"),
            MenuItem(MENU_SETTINGS, "Settings…"),
            MenuItem(7, SEPARATOR),
            MenuItem(MENU_QUIT, "Quit"),
        ])
        try:
            self.tray = Tray(
                APP_ID, "Teleprompter", TRAY_ICON, menu,
                on_activate=self.toggle_prompter,
                on_menu=self.on_tray_menu,
                on_scroll=self.on_tray_scroll,
                icon_theme_path=_source_icon_dir(),
            )
        except GLib.Error:
            self.tray = None
            return
        self.hold()  # keep running with no windows open

    def on_tray_menu(self, item_id: int) -> None:
        if item_id == MENU_SHOW:
            self.toggle_prompter()
        elif item_id == MENU_PLAY:
            if self.dropdown is None:
                self.activate()
            else:
                self.dropdown.slide_down()
                self.dropdown.toggle_playback()
        elif item_id == MENU_EDIT:
            self.activate()
        elif item_id == MENU_OPEN:
            self._ensure_editor().present()
            self.editor.open_file_dialog()
        elif item_id == MENU_SETTINGS:
            self._ensure_editor().present()
            self.editor.open_settings()
        elif item_id == MENU_QUIT:
            self.quit()

    def on_tray_scroll(self, delta: int) -> None:
        """Scroll up over the icon = faster, down = slower."""
        if self.dropdown is not None:
            self.dropdown.change_speed(SCROLL_WPM_STEP if delta < 0 else -SCROLL_WPM_STEP)

    def _sync_tray_menu(self) -> None:
        if self.tray is None or self.dropdown is None:
            return
        shown = self.dropdown.state in ("shown", "showing")
        playing = self.dropdown.is_running
        changed = self.tray.menu.set_label(MENU_SHOW, "Hide Prompter" if shown else "Show Prompter")
        changed |= self.tray.menu.set_label(MENU_PLAY, "Pause" if playing else "Play")
        if changed:
            self.tray.update_menu()
