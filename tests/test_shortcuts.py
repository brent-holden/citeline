"""Global shortcuts against a fake GlobalShortcuts portal on a private bus."""

import shutil
import subprocess

import pytest
from gi.repository import Gio, GLib

from teleprompter.shortcuts import (
    PORTAL_BUS_NAME, PORTAL_PATH, REQUEST_IFACE, SHORTCUTS, SHORTCUTS_IFACE,
    GlobalShortcuts,
)
from tests.loop import pump_for, pump_until
from tests.test_tray import connect

APP_ID = "io.github.brent_holden.Teleprompter"

PORTAL_XML = """
<node>
  <interface name="org.freedesktop.portal.GlobalShortcuts">
    <method name="CreateSession">
      <arg type="a{sv}" name="options" direction="in"/><arg type="o" name="handle" direction="out"/>
    </method>
    <method name="BindShortcuts">
      <arg type="o" name="session_handle" direction="in"/>
      <arg type="a(sa{sv})" name="shortcuts" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="o" name="request_handle" direction="out"/>
    </method>
    <signal name="Activated">
      <arg type="o" name="session_handle"/><arg type="s" name="shortcut_id"/>
      <arg type="t" name="timestamp"/><arg type="a{sv}" name="options"/>
    </signal>
    <property name="version" type="u" access="read"/>
  </interface>
  <interface name="org.freedesktop.host.portal.Registry">
    <method name="Register">
      <arg type="s" name="app_id" direction="in"/><arg type="a{sv}" name="options" direction="in"/>
    </method>
  </interface>
</node>
"""

# A bus with no service directories: nothing can be D-Bus-activated, so the
# "portal missing" case can't wake the desktop's real xdg-desktop-portal.
BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>unix:tmpdir=/tmp</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*" eavesdrop="true"/>
    <allow eavesdrop="true"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""

SESSION_XML = """
<node><interface name="org.freedesktop.portal.Session">
  <method name="Close"/>
  <signal name="Closed"><arg type="a{sv}" name="details"/></signal>
</interface></node>
"""


class FakePortal:
    """Plays xdg-desktop-portal: owns its name, answers through Request objects."""

    def __init__(self, conn, registry=True, bind_response=0):
        self.conn = conn
        self.calls = []        # (method, args) in order
        self.closed = []       # session paths closed
        self.bind_response = bind_response
        self.session = None
        self.client = None
        node = Gio.DBusNodeInfo.new_for_xml(PORTAL_XML)
        shortcuts_iface, registry_iface = node.interfaces
        conn.register_object(PORTAL_PATH, shortcuts_iface, self._on_call, self._get_property, None)
        if registry:
            conn.register_object(PORTAL_PATH, registry_iface, self._on_call, None, None)
        self._session_iface = Gio.DBusNodeInfo.new_for_xml(SESSION_XML).interfaces[0]
        self.owned = False
        Gio.bus_own_name_on_connection(conn, PORTAL_BUS_NAME, Gio.BusNameOwnerFlags.NONE,
                                       lambda *_: setattr(self, "owned", True), None)
        assert pump_until(lambda: self.owned), "fake portal never got its name"

    def _get_property(self, conn, sender, path, iface, name):
        return GLib.Variant("u", 2)

    def _respond(self, sender, token, code, results):
        path = f"{PORTAL_PATH}/request/{sender.lstrip(':').replace('.', '_')}/{token}"
        return path, lambda: self.conn.emit_signal(
            sender, path, REQUEST_IFACE, "Response", GLib.Variant("(ua{sv})", (code, results)))

    def _on_call(self, conn, sender, path, iface, method, params, invocation):
        args = params.unpack()
        self.calls.append((method, args))
        self.client = sender
        if method == "Register":
            invocation.return_value(None)
        elif method == "CreateSession":
            options = args[0]
            sender_part = sender.lstrip(":").replace(".", "_")
            self.session = f"{PORTAL_PATH}/session/{sender_part}/{options['session_handle_token']}"
            conn.register_object(self.session, self._session_iface, self._on_session_call, None, None)
            req, emit = self._respond(sender, options["handle_token"], 0,
                                      {"session_handle": GLib.Variant("s", self.session)})
            invocation.return_value(GLib.Variant("(o)", (req,)))
            emit()
        elif method == "BindShortcuts":
            session, shortcuts, _parent, options = args
            bound = [(sid, {"description": GLib.Variant("s", props["description"]),
                            "trigger_description": GLib.Variant("s", "Press " + props["preferred_trigger"])})
                     for sid, props in shortcuts]
            req, emit = self._respond(sender, options["handle_token"], self.bind_response,
                                      {"shortcuts": GLib.Variant("a(sa{sv})", bound)})
            invocation.return_value(GLib.Variant("(o)", (req,)))
            emit()

    def _on_session_call(self, conn, sender, path, iface, method, params, invocation):
        self.closed.append(path)
        invocation.return_value(None)

    def activate(self, shortcut_id, session=None):
        self.conn.emit_signal(
            self.client, PORTAL_PATH, SHORTCUTS_IFACE, "Activated",
            GLib.Variant("(osta{sv})", (session or self.session, shortcut_id, 0, {})))


def make_shortcuts(address, events, **kwargs):
    callbacks = {s.id: (lambda sid=s.id: events.append(sid)) for s in SHORTCUTS}
    return GlobalShortcuts(SHORTCUTS, callbacks, APP_ID, connection=connect(address),
                           bus_name=PORTAL_BUS_NAME, register=True, **kwargs)


@pytest.fixture
def bus(tmp_path):
    """A private dbus-daemon without service activation; yields its address."""
    if not shutil.which("dbus-daemon"):
        pytest.skip("dbus-daemon not installed")
    config = tmp_path / "bus.conf"
    config.write_text(BUS_CONFIG)
    proc = subprocess.Popen(
        ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    try:
        address = proc.stdout.readline().strip()
        assert address, "dbus-daemon printed no address"
        yield address
    finally:
        proc.terminate()
        proc.wait(timeout=5)


@pytest.fixture
def portal(bus):
    return FakePortal(connect(bus))


@pytest.fixture
def bound(bus, portal):
    events = []
    shortcuts = make_shortcuts(bus, events)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None), "setup never finished"
    yield shortcuts, portal, events
    shortcuts.close()


def test_registers_then_creates_session(bound):
    shortcuts, portal, _ = bound
    assert shortcuts.available is True
    methods = [m for m, _ in portal.calls]
    assert methods == ["Register", "CreateSession", "BindShortcuts"]
    assert portal.calls[0][1] == (APP_ID, {})
    assert shortcuts.session_handle == portal.session
    assert portal.session.startswith(f"{PORTAL_PATH}/session/")


def test_binding_payload(bound):
    shortcuts, portal, _ = bound
    session, payload, parent, options = portal.calls[2][1]
    assert session == portal.session
    assert parent == ""
    assert "handle_token" in options
    assert [(sid, props["description"], props["preferred_trigger"]) for sid, props in payload] == [
        ("toggle-prompter", "Show or hide the prompter", "CTRL+ALT+P"),
        ("play-pause", "Play or pause the prompter", "CTRL+ALT+space"),
        ("faster", "Scroll faster", "CTRL+ALT+Up"),
        ("slower", "Scroll slower", "CTRL+ALT+Down"),
        ("restart", "Back to the start of the script", "CTRL+ALT+Home"),
        ("toggle-voice", "Voice follow on or off", "CTRL+ALT+V"),
    ]
    assert shortcuts.bound["play-pause"] == "Press CTRL+ALT+space"


def test_activated_calls_the_matching_callback(bound):
    _shortcuts, portal, events = bound
    portal.activate("faster")
    portal.activate("toggle-voice")
    assert pump_until(lambda: len(events) >= 2)
    assert events == ["faster", "toggle-voice"]


def test_unknown_id_and_other_sessions_are_ignored(bound):
    _shortcuts, portal, events = bound
    portal.activate("self-destruct")
    portal.activate("faster", session=f"{PORTAL_PATH}/session/1_99/someone_else")
    portal.activate("restart")
    assert pump_until(lambda: events)
    pump_for(100)
    assert events == ["restart"]


def test_close_closes_the_session_and_stops_dispatch(bound):
    shortcuts, portal, events = bound
    session = portal.session
    shortcuts.close()
    assert pump_until(lambda: portal.closed)
    assert portal.closed == [session]
    portal.activate("faster", session=session)
    pump_for(100)
    assert events == []


def test_missing_registry_still_binds(bus):
    portal = FakePortal(connect(bus), registry=False)
    events = []
    shortcuts = make_shortcuts(bus, events)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is True
    assert [m for m, _ in portal.calls] == ["CreateSession", "BindShortcuts"]
    portal.activate("slower")
    assert pump_until(lambda: events == ["slower"])
    shortcuts.close()


def test_missing_portal_degrades_silently(bus):
    ready = []
    shortcuts = make_shortcuts(bus, [], on_ready=ready.append)
    shortcuts.start()  # nothing owns the portal name on this bus
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is False
    assert shortcuts.session_handle is None
    assert ready == []
    shortcuts.close()  # still safe


def test_refused_binding_is_unavailable(bus):
    FakePortal(connect(bus), bind_response=1)  # user cancelled GNOME's dialog
    shortcuts = make_shortcuts(bus, [])
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is False
    shortcuts.close()


def test_close_before_setup_finishes_is_safe(bus, portal):
    shortcuts = make_shortcuts(bus, [])
    shortcuts.start()
    shortcuts.close()
    pump_for(200)
    assert shortcuts.available is None
    assert "BindShortcuts" not in [m for m, _ in portal.calls]


def test_private_connection_to_missing_bus_degrades(monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/teleprompter-test-bus")
    shortcuts = GlobalShortcuts(SHORTCUTS, {}, APP_ID)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is False
    shortcuts.close()


# --- more portal behaviours -----------------------------------------------------------------------

class QuirkyPortal(FakePortal):
    """FakePortal with knobs: refuse/err CreateSession, or pick its own request paths (pre-0.9)."""

    def __init__(self, conn, create_response=0, create_error=False, drop_handle=False,
                 own_paths=False, **kwargs):
        self.create_response = create_response
        self.create_error = create_error
        self.drop_handle = drop_handle
        self.own_paths = own_paths
        self._n = 0
        super().__init__(conn, **kwargs)

    def _respond(self, sender, token, code, results):
        if not self.own_paths:
            return super()._respond(sender, token, code, results)
        self._n += 1
        path = f"{PORTAL_PATH}/request/legacy/r{self._n}"

        def emit_later():  # after the client has the reply (and its new subscription)
            self.conn.emit_signal(sender, path, REQUEST_IFACE, "Response",
                                  GLib.Variant("(ua{sv})", (code, results)))
            return GLib.SOURCE_REMOVE

        return path, lambda: GLib.timeout_add(100, emit_later)

    def _on_call(self, conn, sender, path, iface, method, params, invocation):
        if method == "CreateSession" and (self.create_error or self.create_response or self.drop_handle):
            self.calls.append((method, params.unpack()))
            if self.create_error:
                invocation.return_dbus_error("org.freedesktop.portal.Error.Failed", "nope")
                return
            options = params.unpack()[0]
            results = {} if self.drop_handle else {"session_handle": GLib.Variant("s", "/x/y")}
            req, emit = super()._respond(sender, options["handle_token"], self.create_response, results)
            invocation.return_value(GLib.Variant("(o)", (req,)))
            emit()
            return
        super()._on_call(conn, sender, path, iface, method, params, invocation)

    def close_session(self):
        self.conn.emit_signal(self.client, self.session, "org.freedesktop.portal.Session",
                              "Closed", GLib.Variant("(a{sv})", ({},)))


@pytest.mark.parametrize("knob", [{"create_response": 1}, {"create_response": 2},
                                  {"create_error": True}, {"drop_handle": True}])
def test_create_session_failures_leave_it_unavailable(bus, knob):
    portal = QuirkyPortal(connect(bus), **knob)
    ready = []
    shortcuts = make_shortcuts(bus, [], on_ready=ready.append)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is False
    assert shortcuts.session_handle is None
    assert "BindShortcuts" not in [m for m, _ in portal.calls]
    assert ready == []
    shortcuts.close()
    pump_for(50)
    assert portal.closed == []  # no session to close


def test_legacy_portal_with_its_own_request_paths(bus):
    portal = QuirkyPortal(connect(bus), own_paths=True)
    events = []
    shortcuts = make_shortcuts(bus, events)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is True
    portal.activate("restart")
    assert pump_until(lambda: events == ["restart"])
    shortcuts.close()


def test_portal_closing_the_session_turns_it_off(bus):
    portal = QuirkyPortal(connect(bus))
    events = []
    shortcuts = make_shortcuts(bus, events)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is True)
    session = portal.session
    portal.close_session()
    assert pump_until(lambda: shortcuts.available is False)
    assert shortcuts.session_handle is None
    portal.activate("faster", session=session)  # stale presses are ignored
    pump_for(100)
    assert events == []
    shortcuts.close()
    pump_for(50)
    assert portal.closed == []  # already closed by the portal: no Close call


def test_on_ready_gets_the_bound_object(bus, portal):
    ready = []
    shortcuts = make_shortcuts(bus, [], on_ready=ready.append)
    shortcuts.start()
    assert pump_until(lambda: ready)
    assert ready == [shortcuts] and shortcuts.available is True
    shortcuts.close()
    shortcuts.close()  # idempotent
    assert pump_until(lambda: portal.closed)
    pump_for(50)
    assert len(portal.closed) == 1


def test_activated_before_close_but_delivered_after_is_dropped(bound):
    shortcuts, portal, events = bound
    portal.activate("faster")
    shortcuts.close()  # the signal is still in flight
    pump_for(150)
    assert events == []


def test_flatpak_skips_registry(bus, portal, monkeypatch):
    from teleprompter import shortcuts as module
    monkeypatch.setattr(module, "in_flatpak", lambda: True)
    shortcuts = GlobalShortcuts(SHORTCUTS, {}, APP_ID, connection=connect(bus), bus_name=PORTAL_BUS_NAME)
    assert shortcuts.register is False
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert [m for m, _ in portal.calls] == ["CreateSession", "BindShortcuts"]
    shortcuts.close()


def test_private_connection_registers_first_and_is_closed(bus, portal, monkeypatch):
    """The real path: its own bus connection (Register must be its first portal call), closed on close()."""
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus)
    events = []
    shortcuts = GlobalShortcuts(SHORTCUTS, {"slower": lambda: events.append("slower")}, APP_ID,
                                bus_name=PORTAL_BUS_NAME, register=True)
    shortcuts.start()
    assert pump_until(lambda: shortcuts.available is not None)
    assert shortcuts.available is True
    assert [m for m, _ in portal.calls] == ["Register", "CreateSession", "BindShortcuts"]
    portal.activate("slower")
    assert pump_until(lambda: events == ["slower"])
    conn = shortcuts._conn
    session = portal.session
    shortcuts.close()
    assert conn.is_closed() or pump_until(conn.is_closed)
    assert pump_until(lambda: portal.closed == [session])  # flushed before closing


def test_close_while_connecting_closes_the_new_connection(bus, portal, monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus)
    shortcuts = GlobalShortcuts(SHORTCUTS, {}, APP_ID, bus_name=PORTAL_BUS_NAME, register=True)
    shortcuts.start()
    shortcuts.close()  # before the async connect finishes
    pump_for(300)
    assert portal.calls == []
    assert shortcuts.available is None
    assert shortcuts._conn is None or shortcuts._conn.is_closed()
