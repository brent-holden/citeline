"""System tray icon via the StatusNotifierItem D-Bus protocol.

GNOME shows these with the AppIndicator extension (KDE natively). This is
plain Gio, no libappindicator: that library is GTK 3 only and can't share a
process with GTK 4. The right-click menu is exported with the
com.canonical.dbusmenu protocol.
"""

import os
from dataclasses import dataclass, field
from typing import Callable

from gi.repository import Gio, GLib

WATCHER_NAME = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
    <signal name="NewIcon"/>
    <signal name="NewTitle"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg name="status" type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" name="parentId" direction="in"/>
      <arg type="i" name="recursionDepth" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="u" name="revision" direction="out"/>
      <arg type="(ia{sv}av)" name="layout" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="a(ia{sv})" name="properties" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="name" direction="in"/>
      <arg type="v" name="value" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="eventId" direction="in"/>
      <arg type="v" name="data" direction="in"/>
      <arg type="u" name="timestamp" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" name="events" direction="in"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" name="id" direction="in"/>
      <arg type="b" name="needUpdate" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="ai" name="updatesNeeded" direction="out"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <signal name="LayoutUpdated"><arg type="u" name="revision"/><arg type="i" name="parent"/></signal>
    <signal name="ItemsPropertiesUpdated">
      <arg type="a(ia{sv})" name="updatedProps"/>
      <arg type="a(ias)" name="removedProps"/>
    </signal>
  </interface>
</node>
"""

SEPARATOR = "-"


@dataclass
class MenuItem:
    id: int
    label: str  # SEPARATOR for a separator
    enabled: bool = True


@dataclass
class TrayMenu:
    """The tray's right-click menu (a flat list; id 0 is the root)."""

    items: list = field(default_factory=list)
    revision: int = 1

    def set_label(self, item_id: int, label: str) -> bool:
        for item in self.items:
            if item.id == item_id and item.label != label:
                item.label = label
                self.revision += 1
                return True
        return False

    def item_properties(self, item: MenuItem) -> dict:
        if item.label == SEPARATOR:
            return {"type": GLib.Variant("s", "separator")}
        return {
            "label": GLib.Variant("s", item.label),
            "enabled": GLib.Variant("b", item.enabled),
            "visible": GLib.Variant("b", True),
        }

    def layout(self) -> GLib.Variant:
        """(u revision, (ia{sv}av) root) as GetLayout returns it."""
        children = [
            GLib.Variant("(ia{sv}av)", (item.id, self.item_properties(item), []))
            for item in self.items
        ]
        root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
        return GLib.Variant("(u(ia{sv}av))", (self.revision, root))

    def group_properties(self, ids) -> GLib.Variant:
        wanted = set(ids)
        rows = [(i.id, self.item_properties(i)) for i in self.items if not wanted or i.id in wanted]
        return GLib.Variant("(a(ia{sv}))", (rows,))


class Tray:
    """Publishes the tray icon and routes clicks to callbacks.

    on_activate():           left click
    on_menu(item_id: int):   a menu item was clicked
    on_scroll(delta: int):   scroll wheel over the icon (vertical; + = down)
    """

    def __init__(
        self,
        app_id: str,
        title: str,
        icon_name: str,
        menu: TrayMenu,
        on_activate: Callable[[], None],
        on_menu: Callable[[int], None],
        on_scroll: Callable[[int], None] | None = None,
        icon_theme_path: str = "",
        connection: Gio.DBusConnection | None = None,
    ) -> None:
        self.app_id = app_id
        self.title = title
        self.icon_name = icon_name
        self.icon_theme_path = icon_theme_path
        self.menu = menu
        self.on_activate = on_activate
        self.on_menu = on_menu
        self.on_scroll = on_scroll
        self.registered = False
        self._conn = connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # The spec suggests org.kde.StatusNotifierItem-<pid>-<n>, but inside Flatpak
        # every app's pid is 2, so two sandboxed tray apps would ask for the same
        # name and the second would silently get no icon. The connection's unique
        # name (":1.234") can't collide.
        unique = (self._conn.get_unique_name() or ":0").lstrip(":").replace(".", "_")
        self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-{unique}"

        sni = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        dbusmenu = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._reg_ids = [
            self._conn.register_object(ITEM_PATH, sni, self._on_item_call, self._on_item_get, None),
            self._conn.register_object(MENU_PATH, dbusmenu, self._on_menu_call, self._on_menu_get, None),
        ]
        self._own_id = Gio.bus_own_name_on_connection(
            self._conn, self.bus_name, Gio.BusNameOwnerFlags.NONE, None, None
        )
        # (Re-)register whenever a watcher appears, e.g. after GNOME Shell restarts.
        self._watch_id = Gio.bus_watch_name_on_connection(
            self._conn, WATCHER_NAME, Gio.BusNameWatcherFlags.NONE,
            self._on_watcher_appeared, self._on_watcher_vanished,
        )

    # --- registration ---------------------------------------------------------

    def _on_watcher_appeared(self, conn, name, owner) -> None:
        conn.call(
            WATCHER_NAME, WATCHER_PATH, WATCHER_NAME, "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (self.bus_name,)), None, Gio.DBusCallFlags.NONE, -1, None,
            self._on_registered,
        )

    def _on_registered(self, conn, result) -> None:
        try:
            conn.call_finish(result)
            self.registered = True
        except GLib.Error:
            self.registered = False

    def _on_watcher_vanished(self, conn, name) -> None:
        self.registered = False

    def close(self) -> None:
        Gio.bus_unwatch_name(self._watch_id)
        Gio.bus_unown_name(self._own_id)
        for reg in self._reg_ids:
            self._conn.unregister_object(reg)

    # --- org.kde.StatusNotifierItem ------------------------------------------------

    def _on_item_get(self, conn, sender, path, iface, prop):
        return {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", self.app_id),
            "Title": GLib.Variant("s", self.title),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", self.icon_name),
            "IconThemePath": GLib.Variant("s", self.icon_theme_path),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (self.icon_name, [], self.title, "")),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", MENU_PATH),
        }.get(prop)

    def _on_item_call(self, conn, sender, path, iface, method, params, invocation) -> None:
        if method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._call, self.on_activate)
        elif method == "Scroll":
            delta, orientation = params.unpack()
            if self.on_scroll and orientation.lower() == "vertical" and delta:
                GLib.idle_add(self._call, self.on_scroll, delta)
        invocation.return_value(None)

    # --- com.canonical.dbusmenu ----------------------------------------------------

    def _on_menu_get(self, conn, sender, path, iface, prop):
        return {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", [self.icon_theme_path] if self.icon_theme_path else []),
        }.get(prop)

    def _on_menu_call(self, conn, sender, path, iface, method, params, invocation) -> None:
        if method == "GetLayout":
            invocation.return_value(self.menu.layout())
        elif method == "GetGroupProperties":
            ids, _names = params.unpack()
            invocation.return_value(self.menu.group_properties(ids))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            props = next((self.menu.item_properties(i) for i in self.menu.items if i.id == item_id), {})
            invocation.return_value(GLib.Variant("(v)", (props.get(name, GLib.Variant("s", "")),)))
        elif method == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            if event_id == "clicked":
                GLib.idle_add(self._call, self.on_menu, item_id)
            invocation.return_value(None)
        elif method == "EventGroup":
            (events,) = params.unpack()
            for item_id, event_id, _data, _ts in events:
                if event_id == "clicked":
                    GLib.idle_add(self._call, self.on_menu, item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)

    def update_menu(self) -> None:
        """Tell the host the menu changed (after TrayMenu.set_label)."""
        self._conn.emit_signal(
            None, MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
            GLib.Variant("(ui)", (self.menu.revision, 0)),
        )

    @staticmethod
    def _call(fn, *args) -> bool:
        fn(*args)
        return GLib.SOURCE_REMOVE
