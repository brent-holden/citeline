"""Tray: menu model (pure) and the D-Bus protocol on a private test bus."""

import shutil
import subprocess

import pytest
from gi.repository import Gio, GLib

from tests.loop import pump_until
from teleprompter.tray import ITEM_PATH, MENU_PATH, SEPARATOR, MenuItem, Tray, TrayMenu

WATCHER_XML = """
<node><interface name="org.kde.StatusNotifierWatcher">
  <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
</interface></node>
"""


def make_menu():
    return TrayMenu([MenuItem(1, "Show Prompter"), MenuItem(2, SEPARATOR), MenuItem(3, "Quit")])


# --- menu model -------------------------------------------------------------------


def test_layout_matches_dbusmenu_signature():
    layout = make_menu().layout()
    assert layout.get_type_string() == "(u(ia{sv}av))"
    revision, (root_id, _props, children) = layout.unpack()
    assert root_id == 0
    assert [c[0] for c in children] == [1, 2, 3]
    assert children[0][1]["label"] == "Show Prompter"
    assert children[1][1]["type"] == "separator"


def test_set_label_bumps_revision_only_on_change():
    menu = make_menu()
    rev = menu.revision
    assert menu.set_label(1, "Hide Prompter") is True
    assert menu.revision == rev + 1
    assert menu.set_label(1, "Hide Prompter") is False
    assert menu.revision == rev + 1


def test_group_properties_filters_ids():
    rows = make_menu().group_properties([3]).unpack()[0]
    assert [r[0] for r in rows] == [3]


# --- D-Bus protocol on a private bus ------------------------------------------------


@pytest.fixture
def bus():
    """A private dbus-daemon; yields its address.

    Not Gio.TestDBus: its up() hung intermittently once earlier tests in the
    same process had touched the real session bus. A plain daemon whose
    address we connect to explicitly shares no global state.
    """
    if not shutil.which("dbus-daemon"):
        pytest.skip("dbus-daemon not installed")
    proc = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    try:
        address = proc.stdout.readline().strip()
        assert address, "dbus-daemon printed no address"
        yield address
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def connect(address):
    return Gio.DBusConnection.new_for_address_sync(
        address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None,
    )


def call(conn, dest, path, iface, method, params):
    """Async call (the tray answers on this same main loop) -> unpacked reply."""
    box = {}
    conn.call(dest, path, iface, method, params, None, Gio.DBusCallFlags.NONE, 2000, None,
              lambda c, res: box.setdefault("reply", c.call_finish(res)))
    assert pump_until(lambda: "reply" in box), f"{method} got no reply"
    return box["reply"].unpack()


class FakeWatcher:
    """Plays GNOME's AppIndicator host: owns the watcher name, records registrations."""

    def __init__(self, conn):
        self.items = []
        iface = Gio.DBusNodeInfo.new_for_xml(WATCHER_XML).interfaces[0]
        conn.register_object("/StatusNotifierWatcher", iface, self._on_call, None, None)
        Gio.bus_own_name_on_connection(conn, "org.kde.StatusNotifierWatcher",
                                       Gio.BusNameOwnerFlags.NONE, None, None)

    def _on_call(self, conn, sender, path, iface, method, params, invocation):
        self.items.append(params.unpack()[0])
        invocation.return_value(None)


@pytest.fixture
def tray_setup(bus):
    host = connect(bus)
    watcher = FakeWatcher(host)
    events = []
    tray = Tray(
        "teleprompter-test", "Teleprompter", "io.github.brent_holden.Teleprompter-symbolic",
        make_menu(),
        on_activate=lambda: events.append("activate"),
        on_menu=lambda i: events.append(("menu", i)),
        on_scroll=lambda d: events.append(("scroll", d)),
        connection=connect(bus),
    )
    assert pump_until(lambda: tray.registered), "tray never registered with the watcher"
    yield tray, host, watcher, events
    tray.close()


def test_registers_with_watcher(tray_setup):
    tray, _host, watcher, _events = tray_setup
    assert watcher.items == [tray.bus_name]


def test_item_properties(tray_setup):
    tray, host, _w, _e = tray_setup
    props = call(host, tray.bus_name, ITEM_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                 GLib.Variant("(s)", ("org.kde.StatusNotifierItem",)))[0]
    assert props["IconName"] == "io.github.brent_holden.Teleprompter-symbolic"
    assert props["Menu"] == MENU_PATH
    assert props["ItemIsMenu"] is False  # left click = Activate, not the menu


def test_menu_layout_over_dbus(tray_setup):
    tray, host, _w, _e = tray_setup
    _rev, (_id, _props, children) = call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu",
                                         "GetLayout", GLib.Variant("(iias)", (0, -1, [])))
    assert [c[1].get("label", c[1].get("type")) for c in children] == ["Show Prompter", "separator", "Quit"]


def test_clicks_scroll_and_menu_reach_callbacks(tray_setup):
    tray, host, _w, events = tray_setup
    call(host, tray.bus_name, ITEM_PATH, "org.kde.StatusNotifierItem", "Activate", GLib.Variant("(ii)", (0, 0)))
    call(host, tray.bus_name, ITEM_PATH, "org.kde.StatusNotifierItem", "Scroll", GLib.Variant("(is)", (-120, "vertical")))
    call(host, tray.bus_name, ITEM_PATH, "org.kde.StatusNotifierItem", "Scroll", GLib.Variant("(is)", (120, "horizontal")))
    call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "Event",
         GLib.Variant("(isvu)", (3, "clicked", GLib.Variant("s", ""), 0)))
    assert pump_until(lambda: len(events) >= 3)
    assert events == ["activate", ("scroll", -120), ("menu", 3)]  # horizontal scroll ignored


def test_layout_updated_signal_after_relabel(tray_setup):
    tray, host, _w, _e = tray_setup
    seen = []
    # Subscribe by path (not the well-known name, whose owner GDBus resolves
    # asynchronously), then make a round trip: the bus handles a connection's
    # messages in order, so the match rule is in place before we emit.
    host.signal_subscribe(None, "com.canonical.dbusmenu", "LayoutUpdated", MENU_PATH, None,
                          Gio.DBusSignalFlags.NONE, lambda *a: seen.append(a[5].unpack()))
    call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "AboutToShow", GLib.Variant("(i)", (0,)))
    tray.menu.set_label(1, "Hide Prompter")
    tray.update_menu()
    assert pump_until(lambda: seen)
    assert seen[0] == (tray.menu.revision, 0)


def test_reregisters_when_watcher_restarts(bus):
    """GNOME Shell restarting = the watcher vanishing and coming back."""
    host = connect(bus)
    watcher = FakeWatcher(host)
    tray = Tray("t", "T", "icon", make_menu(), lambda: None, lambda i: None, connection=connect(bus))
    assert pump_until(lambda: tray.registered)
    host.close_sync(None)  # watcher's connection drops -> name vanishes
    assert pump_until(lambda: not tray.registered)
    host2 = connect(bus)
    watcher2 = FakeWatcher(host2)
    assert pump_until(lambda: tray.registered)
    assert watcher2.items == [tray.bus_name]
    tray.close()


# --- the rest of the protocol -------------------------------------------------------------------

def call_error(conn, dest, path, iface, method, params):
    box = {}

    def done(c, res):
        try:
            box["reply"] = c.call_finish(res)
        except GLib.Error as exc:
            box["error"] = exc

    conn.call(dest, path, iface, method, params, None, Gio.DBusCallFlags.NONE, 2000, None, done)
    assert pump_until(lambda: box), f"{method} got no reply"
    return box.get("error")


def test_event_group_and_ignored_events(tray_setup):
    tray, host, _w, events = tray_setup
    reply = call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "EventGroup",
                 GLib.Variant("(a(isvu))", ([(1, "clicked", GLib.Variant("s", ""), 0),
                                             (3, "hovered", GLib.Variant("s", ""), 0),
                                             (3, "clicked", GLib.Variant("i", 0), 0)],)))
    assert reply == ([],)  # no unknown ids reported
    call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "Event",
         GLib.Variant("(isvu)", (1, "opened", GLib.Variant("s", ""), 0)))
    call(host, tray.bus_name, ITEM_PATH, "org.kde.StatusNotifierItem", "Scroll",
         GLib.Variant("(is)", (0, "Vertical")))  # zero delta: nothing
    call(host, tray.bus_name, ITEM_PATH, "org.kde.StatusNotifierItem", "SecondaryActivate",
         GLib.Variant("(ii)", (0, 0)))
    assert pump_until(lambda: len(events) >= 3)
    assert events == [("menu", 1), ("menu", 3), "activate"]


def test_group_and_single_properties_over_dbus(tray_setup):
    tray, host, _w, _e = tray_setup
    (rows,) = call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "GetGroupProperties",
                   GLib.Variant("(aias)", ([3, 99], [])))
    assert [r[0] for r in rows] == [3]
    (label,) = call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "GetProperty",
                    GLib.Variant("(is)", (1, "label")))
    assert label == "Show Prompter"
    (missing,) = call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "GetProperty",
                      GLib.Variant("(is)", (99, "label")))
    assert missing == ""
    assert call(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "AboutToShowGroup",
                GLib.Variant("(ai)", ([1, 3],))) == ([], [])
    props = call(host, tray.bus_name, MENU_PATH, "org.freedesktop.DBus.Properties", "GetAll",
                 GLib.Variant("(s)", ("com.canonical.dbusmenu",)))[0]
    assert props["Version"] == 3 and props["Status"] == "normal"


def test_unknown_menu_method_is_an_error(tray_setup):
    tray, host, _w, events = tray_setup
    # Not in the introspection data, so GDBus answers for us; either way: an error, no callback
    error = call_error(host, tray.bus_name, MENU_PATH, "com.canonical.dbusmenu", "Explode",
                       GLib.Variant("(i)", (0,)))
    assert error is not None
    assert events == []


def test_close_unexports_everything(bus):
    host = connect(bus)
    FakeWatcher(host)
    events = []
    tray = Tray("t", "T", "icon", make_menu(), lambda: events.append("activate"), lambda i: None,
                connection=connect(bus))
    assert pump_until(lambda: tray.registered)
    name = tray.bus_name
    tray.close()

    def owned():
        return call(host, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                    "NameHasOwner", GLib.Variant("(s)", (name,)))[0]

    assert pump_until(lambda: not owned())
    error = call_error(host, tray._conn.get_unique_name(), ITEM_PATH, "org.kde.StatusNotifierItem",
                       "Activate", GLib.Variant("(ii)", (0, 0)))
    assert error is not None
    pump_until(lambda: False, 50)
    assert events == []


def test_tray_host_available_follows_the_watcher(bus):
    from teleprompter.application import tray_host_available

    probe = connect(bus)
    assert tray_host_available(probe) is False
    host = connect(bus)
    FakeWatcher(host)
    assert pump_until(lambda: tray_host_available(probe))
    probe.close_sync(None)
    assert tray_host_available(probe) is False  # a dead bus counts as no tray


def test_bus_name_is_unique_per_connection(monkeypatch):
    """Flatpak apps all see pid 2: names must still differ between apps."""
    import os
    from teleprompter import tray as tray_mod
    monkeypatch.setattr(os, "getpid", lambda: 2)

    class Conn:
        def __init__(self, unique):
            self.unique = unique

        def get_unique_name(self):
            return self.unique

        def register_object(self, *a):
            return 1

    monkeypatch.setattr(tray_mod.Gio, "bus_own_name_on_connection", lambda *a: 1)
    monkeypatch.setattr(tray_mod.Gio, "bus_watch_name_on_connection", lambda *a: 1)
    names = {tray_mod.Tray("app", "T", "icon", tray_mod.TrayMenu([]), lambda: None, lambda i: None,
                           connection=Conn(u)).bus_name for u in (":1.21232", ":1.88")}
    assert names == {"org.kde.StatusNotifierItem-2-1_21232", "org.kde.StatusNotifierItem-2-1_88"}
    assert all(Gio.dbus_is_name(n) for n in names)
