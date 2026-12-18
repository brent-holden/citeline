"""System-wide keyboard shortcuts through the XDG GlobalShortcuts portal.

Lets you drive the drop-down while another app (a video call) has focus. The
desktop owns the keys: we ask for shortcuts with preferred triggers, GNOME
shows its dialog to confirm or change them, then signals Activated when one
is pressed. Plain Gio D-Bus, all asynchronous; if the portal (or its
GlobalShortcuts interface) isn't there, this logs and does nothing.

Protocol (https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html):
  1. Registry.Register(app_id)   host apps only: tells the portal who we are
  2. CreateSession               -> Request.Response carries session_handle
  3. BindShortcuts(session, ...) -> Request.Response carries what was bound
  4. Activated(session, id, ...) for each press; Session.Close to stop.

The portal is used over its own private bus connection so that Register is
the first portal call that connection makes (the portal refuses it after
anything else, e.g. GTK reading the Settings portal on the shared one).
"""

import logging
import os
import secrets
from dataclasses import dataclass
from typing import Callable

from gi.repository import Gio, GLib

log = logging.getLogger(__name__)

PORTAL_BUS_NAME = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
SHORTCUTS_IFACE = "org.freedesktop.portal.GlobalShortcuts"
REQUEST_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"
REGISTRY_IFACE = "org.freedesktop.host.portal.Registry"
CALL_TIMEOUT_MS = 5000


@dataclass(frozen=True)
class Shortcut:
    id: str            # also the Gio action name it triggers
    description: str   # shown in the desktop's shortcut dialog
    trigger: str       # preferred trigger, XDG shortcuts syntax
    label: str         # human-readable trigger for our own UI/docs


SHORTCUTS = (
    Shortcut("toggle-prompter", "Show or hide the prompter", "CTRL+ALT+P", "Ctrl+Alt+P"),
    Shortcut("play-pause", "Play or pause the prompter", "CTRL+ALT+space", "Ctrl+Alt+Space"),
    Shortcut("faster", "Scroll faster", "CTRL+ALT+Up", "Ctrl+Alt+Up"),
    Shortcut("slower", "Scroll slower", "CTRL+ALT+Down", "Ctrl+Alt+Down"),
    Shortcut("restart", "Back to the start of the script", "CTRL+ALT+Home", "Ctrl+Alt+Home"),
    Shortcut("toggle-voice", "Voice follow on or off", "CTRL+ALT+V", "Ctrl+Alt+V"),
)


def in_flatpak() -> bool:
    return os.path.exists("/.flatpak-info")


def _sender_path_part(connection) -> str:
    """':1.42' -> '1_42', as used in portal request/session object paths."""
    return connection.get_unique_name().lstrip(":").replace(".", "_")


class GlobalShortcuts:
    """One portal session binding `shortcuts`; presses call callbacks[id]().

    `available` is None while setting up, True once the shortcuts are bound,
    False if the portal is missing or refused. Call start() once, close() to
    unbind (also safe mid-setup).
    """

    def __init__(
        self,
        shortcuts,
        callbacks: dict[str, Callable[[], None]],
        app_id: str = "",
        connection: Gio.DBusConnection | None = None,
        bus_name: str | None = None,
        register: bool | None = None,
        on_ready: Callable[["GlobalShortcuts"], None] | None = None,
    ) -> None:
        self.shortcuts = list(shortcuts)
        self.callbacks = dict(callbacks)
        self.app_id = app_id
        self.bus_name = bus_name or PORTAL_BUS_NAME
        # Flatpak apps are identified by the sandbox; host apps must register.
        self.register = (not in_flatpak()) if register is None else register
        self.on_ready = on_ready
        self.available: bool | None = None
        self.session_handle: str | None = None
        self.bound: dict[str, str] = {}  # id -> trigger description from the desktop
        self._conn = connection
        self._owns_conn = connection is None
        self._cancellable = Gio.Cancellable()
        self._subscriptions: list[int] = []
        self._closed = False

    # --- public ---------------------------------------------------------------------

    def start(self) -> None:
        if self._conn is not None:
            self._check_portal()
            return
        try:
            address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            self._fail(f"no session bus: {exc.message}")
            return
        Gio.DBusConnection.new_for_address(
            address,
            Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
            | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, self._cancellable, self._on_connected,
        )

    def close(self) -> None:
        """Unbind: close the portal session and drop our subscriptions."""
        if self._closed:
            return
        self._closed = True
        self._cancellable.cancel()
        conn = self._conn
        if conn is None:
            return
        for sub in self._subscriptions:
            conn.signal_unsubscribe(sub)
        self._subscriptions.clear()
        if self.session_handle and not conn.is_closed():
            conn.call(self.bus_name, self.session_handle, SESSION_IFACE, "Close", None,
                      None, Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None, None, None)
            self.session_handle = None
            if self._owns_conn:
                try:
                    conn.flush_sync(None)
                except GLib.Error:
                    pass
        if self._owns_conn and not conn.is_closed():
            conn.close(None, None, None)

    # --- setup steps ----------------------------------------------------------------

    def _on_connected(self, _source, result) -> None:
        try:
            self._conn = Gio.DBusConnection.new_for_address_finish(result)
        except GLib.Error as exc:
            if not self._closed:
                self._fail(f"couldn't connect to the session bus: {exc.message}")
            return
        if self._closed:
            self._conn.close(None, None, None)
            return
        self._check_portal()

    def _call(self, path, iface, method, params, reply_type, done) -> None:
        """Async call to the portal; done(reply or None, error or None)."""
        def finish(conn, result):
            try:
                reply = conn.call_finish(result)
            except GLib.Error as exc:
                if not self._closed:
                    done(None, exc)
                return
            if not self._closed:
                done(reply, None)

        self._conn.call(self.bus_name, path, iface, method, params,
                        GLib.VariantType(reply_type) if reply_type else None,
                        Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, self._cancellable, finish)

    def _check_portal(self) -> None:
        def done(reply, error):
            if error is not None:
                self._fail(f"GlobalShortcuts portal unavailable: {error.message}")
                return
            log.info("GlobalShortcuts portal version %s", reply.unpack()[0])
            self._register()

        self._call(PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get",
                   GLib.Variant("(ss)", (SHORTCUTS_IFACE, "version")), "(v)", done)

    def _register(self) -> None:
        if not (self.register and self.app_id):
            self._create_session()
            return

        def done(_reply, error):
            if error is not None:  # older portal without the Registry: carry on
                log.info("portal Registry.Register failed (ignored): %s", error.message)
            self._create_session()

        self._call(PORTAL_PATH, REGISTRY_IFACE, "Register",
                   GLib.Variant("(sa{sv})", (self.app_id, {})), None, done)

    def _request(self, method, make_params, on_response) -> None:
        """Call a portal method that answers through a Request object's Response."""
        token = f"teleprompter_{secrets.token_hex(6)}"
        sender = _sender_path_part(self._conn)
        path = f"{PORTAL_PATH}/request/{sender}/{token}"
        box = {}

        def response(_conn, _sender, _path, _iface, _signal, params):
            self._unsubscribe(box.pop("sub", None))
            if self._closed:
                return
            code, results = params.unpack()
            on_response(code, results)

        # Subscribe before calling so the Response can't slip past us.
        box["sub"] = self._subscribe(REQUEST_IFACE, "Response", path, response)

        def done(reply, error):
            if error is not None:
                self._unsubscribe(box.pop("sub", None))
                self._fail(f"{method} failed: {error.message}")
                return
            handle = reply.unpack()[0]
            if handle != path and "sub" in box:  # pre-0.9 portals chose their own path
                self._unsubscribe(box.pop("sub"))
                box["sub"] = self._subscribe(REQUEST_IFACE, "Response", handle, response)

        self._call(PORTAL_PATH, SHORTCUTS_IFACE, method, make_params(token), "(o)", done)

    def _create_session(self) -> None:
        session_token = f"teleprompter_{secrets.token_hex(6)}"

        def params(token):
            return GLib.Variant("(a{sv})", ({
                "handle_token": GLib.Variant("s", token),
                "session_handle_token": GLib.Variant("s", session_token),
            },))

        def on_response(code, results):
            if code != 0 or "session_handle" not in results:
                self._fail(f"CreateSession refused (response {code})")
                return
            self.session_handle = str(results["session_handle"])
            self._subscribe(SHORTCUTS_IFACE, "Activated", PORTAL_PATH, self._on_activated)
            self._subscribe(SESSION_IFACE, "Closed", self.session_handle, self._on_session_closed)
            self._bind()

        self._request("CreateSession", params, on_response)

    def _bind(self) -> None:
        shortcuts = [
            (s.id, {"description": GLib.Variant("s", s.description),
                    "preferred_trigger": GLib.Variant("s", s.trigger)})
            for s in self.shortcuts
        ]

        def params(token):
            return GLib.Variant("(oa(sa{sv})sa{sv})", (
                self.session_handle, shortcuts, "",
                {"handle_token": GLib.Variant("s", token)},
            ))

        def on_response(code, results):
            if code != 0:
                self._fail(f"BindShortcuts not accepted (response {code})")
                return
            self.bound = {sid: props.get("trigger_description", "")
                          for sid, props in results.get("shortcuts", [])}
            self.available = True
            log.info("global shortcuts bound: %s", self.bound)
            if self.on_ready:
                self.on_ready(self)

        self._request("BindShortcuts", params, on_response)

    # --- signals --------------------------------------------------------------------

    def _on_activated(self, _conn, _sender, _path, _iface, _signal, params) -> None:
        session, shortcut_id, _timestamp, _options = params.unpack()
        if self._closed or session != self.session_handle:
            return
        callback = self.callbacks.get(shortcut_id)
        if callback is None:
            log.debug("ignoring unknown shortcut %r", shortcut_id)
            return
        callback()

    def _on_session_closed(self, *_args) -> None:
        log.info("portal closed the global shortcuts session")
        self.session_handle = None
        self.available = False

    # --- helpers --------------------------------------------------------------------

    def _subscribe(self, iface, signal, path, callback) -> int:
        sub = self._conn.signal_subscribe(None, iface, signal, path, None,
                                          Gio.DBusSignalFlags.NONE, callback)
        self._subscriptions.append(sub)
        return sub

    def _unsubscribe(self, sub) -> None:
        if sub is not None and sub in self._subscriptions:
            self._subscriptions.remove(sub)
            self._conn.signal_unsubscribe(sub)

    def _fail(self, message: str) -> None:
        log.info("global shortcuts off: %s", message)
        self.available = False
