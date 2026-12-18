"""Start at login, through the XDG Background portal.

The portal writes (or removes) the session's autostart entry for us, which
is the only way a Flatpak can do it, and works for host installs too. A
plain `citeline` starts in the tray, so a login start shows just the icon.
"""

import logging
import secrets

from gi.repository import Gio, GLib

from citeline.i18n import N_, _

log = logging.getLogger(__name__)

PORTAL_BUS_NAME = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
BACKGROUND = "org.freedesktop.portal.Background"
REQUEST = "org.freedesktop.portal.Request"
COMMANDLINE = ["citeline"]
# Shown by the desktop when asking permission (translated when sent)
REASON = N_("Start Citeline in the system tray when you log in")


def request_autostart(enabled: bool, on_done=None, connection=None,
                      bus_name: str | None = None) -> None:
    """Ask the portal to turn autostart on/off; on_done(ok: bool) when it answers.

    Never blocks and never raises: without a portal it just reports False.
    """
    bus_name = bus_name or PORTAL_BUS_NAME

    def finish(ok: bool) -> None:
        if on_done is not None:
            on_done(ok)

    try:
        conn = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as exc:
        log.info("autostart: no session bus (%s)", exc.message)
        finish(False)
        return

    token = "citeline_" + secrets.token_hex(6)
    sender = (conn.get_unique_name() or ":0").lstrip(":").replace(".", "_")
    request_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    state = {"sub": 0}

    def on_response(_conn, _sender, _path, _iface, _signal, params):
        conn.signal_unsubscribe(state["sub"])
        response, results = params.unpack()
        ok = response == 0
        if ok and enabled and not results.get("autostart", True):
            ok = False  # the user said no
        log.info("autostart %s: response %d %s", "on" if enabled else "off", response, results)
        finish(ok)

    state["sub"] = conn.signal_subscribe(
        bus_name, REQUEST, "Response", request_path, None,
        Gio.DBusSignalFlags.NONE, on_response,
    )
    options = {
        "handle_token": GLib.Variant("s", token),
        "reason": GLib.Variant("s", _(REASON)),
        "autostart": GLib.Variant("b", enabled),
        "commandline": GLib.Variant("as", COMMANDLINE),
        "dbus-activatable": GLib.Variant("b", False),
    }

    def called(_conn, result):
        try:
            conn.call_finish(result)
        except GLib.Error as exc:
            conn.signal_unsubscribe(state["sub"])
            log.info("autostart: portal unavailable (%s)", exc.message)
            finish(False)

    conn.call(bus_name, PORTAL_PATH, BACKGROUND, "RequestBackground",
              GLib.Variant("(sa{sv})", ("", options)), None, Gio.DBusCallFlags.NONE, -1, None,
              called)
