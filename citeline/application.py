"""Adw.Application: the tray icon, the editor window and the drop-down prompter."""

import os

import gi

gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib  # noqa: E402

from citeline.i18n import _  # noqa: E402
from citeline.settings import SettingsStore  # noqa: E402
from citeline.window import MainWindow  # noqa: E402

APP_ID = "io.github.brent_holden.Citeline"
QUIT_ACCEL = "<Control>q"
TRAY_ICON = f"{APP_ID}-symbolic"
SCROLL_WPM_STEP = 10

# Application actions (also the global shortcut ids and the CLI flags' targets)
ACTIONS = ("toggle-prompter", "play-pause", "faster", "slower", "restart", "toggle-voice")

# Tray menu item ids
MENU_SHOW, MENU_PLAY, MENU_EDIT, MENU_OPEN, MENU_SETTINGS, MENU_QUIT, MENU_ABOUT = 1, 2, 4, 5, 6, 8, 9


def _source_icon_dir() -> str:
    """data/icons when running from a checkout, so the tray finds its icon."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "data", "icons")
    return path if os.path.isdir(path) else ""


def _start_global_shortcuts(callbacks: dict, on_changed=None, restore=False, setup=False):
    from citeline.shortcuts import SHORTCUTS, GlobalShortcuts

    shortcuts = GlobalShortcuts(SHORTCUTS, callbacks, APP_ID, on_changed=on_changed,
                                restore=restore, setup=setup)
    shortcuts.start()
    return shortcuts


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


def _request_autostart(enabled: bool) -> None:
    from citeline.autostart import request_autostart
    request_autostart(enabled)


class Application(Adw.Application):
    """Citeline: lives in the tray; the prompter drops down from the top."""

    # Swappable for tests: callbacks -> object with close(); see shortcuts.py
    shortcuts_factory = staticmethod(_start_global_shortcuts)
    # Swappable for tests: enabled -> None; asks the Background portal (autostart.py)
    autostart_requester = staticmethod(_request_autostart)

    def __init__(self, script=None, settings: SettingsStore | None = None, use_tray: bool = True) -> None:
        # CITELINE_APP_ID: tests run (and talk to) their own instance
        super().__init__(application_id=os.environ.get("CITELINE_APP_ID") or APP_ID)
        self._script = script
        self.settings = settings
        self.use_tray = use_tray
        self.tray = None
        self.dropdown = None
        self.editor: MainWindow | None = None
        self.remote = None          # remote.RemoteServer while the phone remote is on
        self.remote_error: str | None = None
        self.global_shortcuts = None
        self._shortcut_listeners: list = []
        self.about = None  # the About dialog, once shown
        self._activated = False

    # --- lifecycle -----------------------------------------------------------------

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        # A teleprompter reads best light-on-dark; match the chrome to it.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        if self.settings is None:
            self.settings = SettingsStore()
        self._add_actions()
        if self.use_tray:
            # Keep running with no windows open, tray or not: the drop-down,
            # system-wide shortcuts and phone remote work without the editor.
            self.hold()
            if tray_host_available():
                self._start_tray()
        self._sync_remote()
        self._update_global_shortcuts()
        if self.use_tray:
            self._sync_autostart()

    def do_activate(self) -> None:
        first, self._activated = not self._activated, True
        if first and self._script is None and self.tray is not None:
            # It lives in the tray: start there. Launching it again (app grid,
            # `citeline`) or the tray's Edit Script opens the editor.
            self._ensure_editor()
            self._hint_tray_once()
            return
        editor = self._ensure_editor()
        editor.present()
        if self._script is not None:
            script, self._script = self._script, None
            editor.set_script(script)

    def _hint_tray_once(self) -> None:
        if self.settings.get("tray_hint_shown"):
            return
        note = Gio.Notification.new(_("Citeline is in the tray"))
        note.set_body(_("Click the tray icon to show the prompter, or open it again for the editor."))
        self.send_notification("in-tray", note)
        self.settings.set("tray_hint_shown", True)
        self.settings.save()

    def _sync_autostart(self) -> None:
        """Ask the portal to (un)register the login autostart to match the setting."""
        self.autostart_requester(bool(self.settings.get("start_at_login")))

    def do_shutdown(self) -> None:
        if self.editor is not None:
            self.editor.save_draft_now()  # don't lose the last second of typing
        self._stop_remote()
        if self.tray is not None:
            self.tray.close()
        if self.global_shortcuts is not None:
            self.global_shortcuts.close()
            self.global_shortcuts = None
        Adw.Application.do_shutdown(self)

    def _ensure_editor(self) -> MainWindow:
        if self.editor is None:
            self.editor = MainWindow(application=self, settings=self.settings)
            # Closing the editor hides it; the app keeps running (tray or not).
            # Quit is in the tray menu and the editor's main menu (Ctrl+Q).
            self.editor.set_hide_on_close(self.use_tray)
            if self.use_tray:
                self.editor.connect("close-request", self._on_editor_closed)
        return self.editor

    def _on_editor_closed(self, _editor) -> bool:
        if self.tray is None:
            self._hint_still_running_once()
        return False  # let it hide

    def _hint_still_running_once(self) -> None:
        """No tray icon to show it's running: say so the first time the editor closes."""
        if self.settings.get("running_hint_shown"):
            return
        note = Gio.Notification.new(_("Citeline is still running"))
        note.set_body(_("Open Citeline again for the editor, or choose Quit from its main menu."))
        self.send_notification("still-running", note)
        self.settings.set("running_hint_shown", True)
        self.settings.save()

    # --- prompter ------------------------------------------------------------------

    @property
    def uses_dropdown(self) -> bool:
        return self.settings.get("display_mode") == "dropdown"

    def _ensure_dropdown(self):
        if self.dropdown is None:
            from citeline.dropdown import DropdownWindow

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

    def play_pause(self) -> None:
        """Tray/remote Play: show the drop-down and play or pause it."""
        dropdown = self._ensure_dropdown()
        dropdown.slide_down()
        dropdown.toggle_playback()

    def show_script(self, script) -> None:
        """Load script into the drop-down and show it, paused at the top (phone remote)."""
        if self.editor is not None:
            self.editor.show_script_text(script)
        dropdown = self._ensure_dropdown()
        dropdown.set_script(script)
        dropdown.slide_down()

    def settings_changed(self, key: str) -> None:
        if key == "global_shortcuts":
            self._update_global_shortcuts(setup=True)  # switched on in Settings: set them up
        if key == "start_at_login" and self.use_tray:
            self._sync_autostart()
        if key.startswith("remote_"):
            self._sync_remote()
            return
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

    # --- phone remote ----------------------------------------------------------------------

    def remote_prompter(self):
        """The prompter the phone remote drives: always the drop-down."""
        return self._ensure_dropdown()

    def remote_status(self) -> tuple[int | None, str | None]:
        """(port it's listening on, or None; error starting it, or None)."""
        return (self.remote.port if self.remote is not None else None), self.remote_error

    def _sync_remote(self) -> None:
        """Start, stop or re-key the phone remote to match the settings."""
        from citeline import remote

        if not self.settings.get("remote_enabled"):
            self._stop_remote()
            self.remote_error = None
            return
        token = remote.ensure_token(self.settings)
        port = self.settings.get("remote_port")
        if self.remote is not None and self.remote.requested_port != port:
            self._stop_remote()
        if self.remote is not None:
            self.remote.token = token  # "New link": old links stop working at once
            return
        server = remote.RemoteServer(remote.AppRemote(self), token, port)
        try:
            server.start()
        except OSError as exc:
            self.remote_error = str(exc)
            return
        self.remote, self.remote_error = server, None

    def _stop_remote(self) -> None:
        if self.remote is not None:
            self.remote.stop()
            self.remote = None

    # --- actions: global shortcuts and `citeline --play-pause` etc. -------------------

    def _add_actions(self) -> None:
        handlers = {
            "toggle-prompter": lambda d: d.toggle(),
            "play-pause": self._play_pause,
            "faster": lambda d: d.change_speed(+SCROLL_WPM_STEP),
            "slower": lambda d: d.change_speed(-SCROLL_WPM_STEP),
            "restart": lambda d: d.restart(),
            "toggle-voice": lambda d: d.toggle_voice(),
        }
        for name in ACTIONS:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, fn=handlers[name]: fn(self._ensure_dropdown()))
            self.add_action(action)
        quit_action = Gio.SimpleAction.new("quit", None)  # the editor's main menu, Ctrl+Q
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", [QUIT_ACCEL])

    @staticmethod
    def _play_pause(dropdown) -> None:
        """Like the tray's Play: bring it down if hidden, then play/pause."""
        if dropdown.state not in ("shown", "showing"):
            dropdown.slide_down()  # (not when shown: that would steal focus from the call)
        dropdown.toggle_playback()

    def _update_global_shortcuts(self, setup: bool = False) -> None:
        """Start or stop the system-wide shortcuts to match the setting.

        Starting never shows the desktop's shortcut dialog unless ``setup`` (the
        user just switched them on) — Settings has a Set Up button for that.
        """
        want = bool(self.settings.get("global_shortcuts"))
        if want and self.global_shortcuts is None:
            callbacks = {name: (lambda name=name: self.activate_action(name, None))
                         for name in ACTIONS}
            restore = bool(self.settings.get("shortcuts_set_up"))
            self.global_shortcuts = self.shortcuts_factory(
                callbacks, on_changed=self._on_shortcuts_changed, restore=restore,
                setup=setup and not restore)
        elif not want and self.global_shortcuts is not None:
            self.global_shortcuts.close()
            self.global_shortcuts = None
        self._notify_shortcuts()

    def _on_shortcuts_changed(self, shortcuts) -> None:
        from citeline.shortcuts import NEEDS_SETUP, READY
        if shortcuts is not self.global_shortcuts:
            return
        set_up = {READY: True, NEEDS_SETUP: False}.get(shortcuts.state)
        if set_up is not None and set_up != self.settings.get("shortcuts_set_up"):
            self.settings.set("shortcuts_set_up", set_up)
            self.settings.save()
        self._notify_shortcuts()

    # The Settings dialog's view of the shortcuts (see SettingsDialog(shortcuts=...))

    def shortcuts_state(self) -> tuple[str, dict]:
        """(state, {id: trigger description}); state "off" when switched off."""
        from citeline.shortcuts import STARTING
        shortcuts = self.global_shortcuts
        if shortcuts is None:
            return "off", {}
        return getattr(shortcuts, "state", STARTING), dict(getattr(shortcuts, "bound", {}))

    def setup_shortcuts(self) -> None:
        if self.global_shortcuts is not None:
            self.global_shortcuts.setup()

    def configure_shortcuts(self) -> None:
        if self.global_shortcuts is not None:
            self.global_shortcuts.configure()

    def add_shortcuts_listener(self, fn) -> None:
        self._shortcut_listeners.append(fn)

    def remove_shortcuts_listener(self, fn) -> None:
        if fn in self._shortcut_listeners:
            self._shortcut_listeners.remove(fn)

    def _notify_shortcuts(self) -> None:
        for fn in list(self._shortcut_listeners):
            fn()

    # --- tray -------------------------------------------------------------------------

    def _start_tray(self) -> None:
        from citeline.tray import SEPARATOR, MenuItem, Tray, TrayMenu

        menu = TrayMenu([
            MenuItem(MENU_SHOW, _("Show Prompter")),
            MenuItem(MENU_PLAY, _("Play")),
            MenuItem(3, SEPARATOR),
            MenuItem(MENU_EDIT, _("Edit Script…")),
            MenuItem(MENU_OPEN, _("Open Script…")),
            MenuItem(MENU_SETTINGS, _("Settings…")),
            MenuItem(7, SEPARATOR),
            MenuItem(MENU_ABOUT, _("About")),
            MenuItem(MENU_QUIT, _("Quit")),
        ])
        try:
            self.tray = Tray(
                APP_ID, "Citeline", TRAY_ICON, menu,
                on_activate=self.toggle_prompter,
                on_menu=self.on_tray_menu,
                on_scroll=self.on_tray_scroll,
                icon_theme_path=_source_icon_dir(),
            )
        except GLib.Error:
            self.tray = None

    def on_tray_menu(self, item_id: int) -> None:
        if item_id == MENU_SHOW:
            self.toggle_prompter()
        elif item_id == MENU_PLAY:
            if self.dropdown is None:
                self.activate()
            else:
                self.play_pause()
        elif item_id == MENU_EDIT:
            self.activate()
        elif item_id == MENU_OPEN:
            self._ensure_editor().present()
            self.editor.open_file_dialog()
        elif item_id == MENU_SETTINGS:
            self._ensure_editor().present()
            self.editor.open_settings()
        elif item_id == MENU_ABOUT:
            self.show_about()
        elif item_id == MENU_QUIT:
            self.quit()

    # Swappable for tests: parent widget or None -> the dialog
    about_presenter = None

    def show_about(self, parent=None):
        """The About dialog over parent; by default over the editor when it's open,
        else on its own."""
        from citeline.about import show_about
        if parent is None and self.editor is not None and self.editor.get_visible():
            parent = self.editor
        present = self.about_presenter or show_about
        self.about = present(parent)
        return self.about

    def on_tray_scroll(self, delta: int) -> None:
        """Scroll up over the icon = faster, down = slower."""
        if self.dropdown is not None:
            self.dropdown.change_speed(SCROLL_WPM_STEP if delta < 0 else -SCROLL_WPM_STEP)

    def _sync_tray_menu(self) -> None:
        if self.tray is None or self.dropdown is None:
            return
        shown = self.dropdown.state in ("shown", "showing")
        playing = self.dropdown.is_running
        changed = self.tray.menu.set_label(MENU_SHOW, _("Hide Prompter") if shown else _("Show Prompter"))
        changed |= self.tray.menu.set_label(MENU_PLAY, _("Pause") if playing else _("Play"))
        if changed:
            self.tray.update_menu()
