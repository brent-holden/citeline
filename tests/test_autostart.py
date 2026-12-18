"""Start at login via a fake Background portal on a private bus."""

import pytest
from gi.repository import Gio, GLib

from teleprompter import autostart
from tests.loop import pump_until
from tests.test_shortcuts import bus  # noqa: F401  (private dbus-daemon fixture)
from tests.test_tray import connect

PORTAL_NAME = "org.freedesktop.portal.Desktop"

BACKGROUND_XML = """
<node><interface name="org.freedesktop.portal.Background">
  <method name="RequestBackground">
    <arg type="s" name="parent_window" direction="in"/>
    <arg type="a{sv}" name="options" direction="in"/>
    <arg type="o" name="handle" direction="out"/>
  </method>
</interface></node>
"""


class FakeBackgroundPortal:
    def __init__(self, conn, response=0, grant=True):
        self.conn, self.response, self.grant = conn, response, grant
        self.requests = []
        iface = Gio.DBusNodeInfo.new_for_xml(BACKGROUND_XML).interfaces[0]
        conn.register_object(autostart.PORTAL_PATH, iface, self._call, None, None)
        self._own = Gio.bus_own_name_on_connection(conn, PORTAL_NAME, Gio.BusNameOwnerFlags.NONE,
                                                   None, None)

    def _call(self, conn, sender, path, iface, method, params, invocation):
        parent, options = params.unpack()
        self.requests.append((sender, parent, options))
        token = options["handle_token"]
        handle = f"/org/freedesktop/portal/desktop/request/{sender[1:].replace('.', '_')}/{token}"
        invocation.return_value(GLib.Variant("(o)", (handle,)))
        results = {"background": GLib.Variant("b", self.grant),
                   "autostart": GLib.Variant("b", self.grant and options["autostart"])}
        GLib.idle_add(lambda: conn.emit_signal(
            sender, handle, autostart.REQUEST, "Response",
            GLib.Variant("(ua{sv})", (self.response, results))) and False)


def ask(bus_address, enabled):
    done = []
    autostart.request_autostart(enabled, done.append, connection=connect(bus_address),
                                bus_name=PORTAL_NAME)
    assert pump_until(lambda: done, timeout_ms=3000)
    return done[0]


def test_turning_autostart_on(bus):  # noqa: F811
    portal = FakeBackgroundPortal(connect(bus))
    assert ask(bus, True) is True
    _sender, parent, options = portal.requests[0]
    assert parent == ""
    assert options["autostart"] is True
    assert options["commandline"] == ["teleprompter"]  # starts in the tray
    assert options["dbus-activatable"] is False
    assert "tray" in options["reason"]


def test_turning_autostart_off(bus):  # noqa: F811
    portal = FakeBackgroundPortal(connect(bus))
    assert ask(bus, False) is True
    assert portal.requests[0][2]["autostart"] is False


def test_user_says_no(bus):  # noqa: F811
    FakeBackgroundPortal(connect(bus), grant=False)
    assert ask(bus, True) is False


def test_dialog_cancelled(bus):  # noqa: F811
    FakeBackgroundPortal(connect(bus), response=1)
    assert ask(bus, True) is False


def test_no_portal_reports_false_without_raising(bus):  # noqa: F811
    assert ask(bus, True) is False


def test_on_done_is_optional(bus):  # noqa: F811
    portal = FakeBackgroundPortal(connect(bus))
    autostart.request_autostart(True, connection=connect(bus), bus_name=PORTAL_NAME)
    assert pump_until(lambda: portal.requests, timeout_ms=3000)
