"""Will the firewall let a phone reach the phone remote?

Read-only and unprivileged, like Airway's self-diagnosis: firewalld answers
queries over the system D-Bus without root (and from the Flatpak, with
``--system-talk-name=org.fedoraproject.FirewallD1``). It reads the zone of the
network the remote's link points at, plus the active policies that apply to
traffic from that zone to this computer, and works out whether a TCP
connection from the local network to the remote's port would be accepted.

ufw (Ubuntu, Debian) can't be read without root, so there the answer is
"maybe" when ufw is on. Nothing here changes the firewall: it builds the
command that does, for the user to run (or, outside the Flatpak, to run via
pkexec after a password prompt).
"""
from __future__ import annotations

import ipaddress
import os
import shlex
import shutil
import struct
from dataclasses import dataclass, field

from citeline.i18n import _

FIREWALLD = "org.fedoraproject.FirewallD1"       # bus name (tests point it at a fake)
INTERFACE = "org.fedoraproject.FirewallD1"
FIREWALLD_PATH = "/org/fedoraproject/FirewallD1"
TIMEOUT_MS = 3000
ROUTE_FILE = "/proc/net/route"
UFW_PATHS = ("/usr/sbin/ufw", "/sbin/ufw")
UFW_CONF = "/etc/ufw/ufw.conf"
HOST_OS_RELEASE = "/run/host/os-release"  # the host's, seen from inside a Flatpak
RULE_COMMENT = "citeline"

# States
OPEN = "open"          # the firewall lets the local network in (or there is none)
BLOCKED = "blocked"    # firewalld would reject a phone on the local network
MAYBE = "maybe"        # ufw is (or may be) on, and its rules can't be read
UNKNOWN = "unknown"    # couldn't tell (no network, firewalld didn't answer)


def in_flatpak() -> bool:
    return os.path.exists("/.flatpak-info")


# --- routes -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Route:
    iface: str
    subnet: ipaddress.IPv4Network | None   # the local network the address is on
    gateway: ipaddress.IPv4Address | None  # the router: a sample address on that network


def _hex_ip(value: str) -> ipaddress.IPv4Address:
    return ipaddress.IPv4Address(struct.pack("<I", int(value, 16)))


def parse_routes(text: str) -> list[tuple[str, ipaddress.IPv4Network, ipaddress.IPv4Address]]:
    """(iface, destination network, gateway) for each line of /proc/net/route."""
    routes = []
    for line in text.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 8:
            continue
        try:
            dest, gateway, mask = _hex_ip(cols[1]), _hex_ip(cols[2]), _hex_ip(cols[7])
            net = ipaddress.IPv4Network(f"{dest}/{mask}", strict=False)
        except (ValueError, struct.error):
            continue
        routes.append((cols[0], net, gateway))
    return routes


def route_for(ip: str, text: str | None = None) -> Route | None:
    """The interface, local network and router for this computer's address ``ip``."""
    if text is None:
        try:
            with open(ROUTE_FILE, encoding="ascii") as f:
                text = f.read()
        except OSError:
            return None
    try:
        address = ipaddress.IPv4Address(ip)
    except ValueError:
        return None
    routes = parse_routes(text)
    links = [(iface, net) for iface, net, gw in routes
             if int(gw) == 0 and net.prefixlen > 0 and address in net]
    if links:
        iface, subnet = max(links, key=lambda r: r[1].prefixlen)
    else:  # e.g. a point-to-point link: fall back to the default route
        default = next((r for r in routes if r[1].prefixlen == 0), None)
        if default is None:
            return None
        iface, subnet = default[0], None
    gateway = next((gw for i, net, gw in routes
                    if i == iface and net.prefixlen == 0 and int(gw) != 0), None)
    return Route(iface, subnet, gateway)


# --- firewalld --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Allow:
    proto: str                                   # "tcp" or "udp"
    lo: int
    hi: int
    source: ipaddress.IPv4Network | ipaddress.IPv6Network | None = None


@dataclass
class Firewall:
    zone: str
    accept_all: bool = False
    allows: list[Allow] = field(default_factory=list)

    def allows_port(self, proto: str, port: int, source) -> bool:
        """Would a new connection from ``source`` to ``port`` be accepted?"""
        if self.accept_all:
            return True
        src = ipaddress.ip_address(source)
        return any(a.proto == proto and a.lo <= port <= a.hi
                   and (a.source is None or (a.source.version == src.version and src in a.source))
                   for a in self.allows)


def parse_ports(pairs) -> list[tuple[str, int, int]]:
    """[("8765", "tcp"), ("1025-65535", "udp")] -> [(proto, lo, hi)]."""
    out = []
    for port, proto in pairs:
        if proto not in ("tcp", "udp"):
            continue
        lo, _, hi = str(port).partition("-")
        try:
            out.append((proto, int(lo), int(hi or lo)))
        except ValueError:
            continue
    return out


def rule_attr(rule: str, key: str) -> str | None:
    """The value of ``key="…"`` in a rich rule (the first one)."""
    marker = f' {key}="'
    i = (" " + rule).find(marker)
    if i < 0:
        return None
    rest = rule[i - 1 + len(marker):]
    end = rest.find('"')
    return rest[:end] if end >= 0 else None


def parse_rich_rule(rule: str, service_ports) -> list[Allow]:
    """The connections an accepting rich rule lets in (none for anything else).

    Only rules that end in ``accept`` count; rules with ``NOT`` or a source
    port are skipped (they don't describe "a phone connects to our port").
    """
    rule = rule.strip()
    if not rule.endswith("accept") or " NOT" in rule or "source-port" in rule:
        return []
    source = None
    address = rule_attr(rule, "address")
    if address is not None:
        try:
            source = ipaddress.ip_network(address, strict=False)
        except ValueError:
            return []
    if " service " in f" {rule} ":
        name = rule_attr(rule, "name")
        ports = service_ports(name) if name else []
    elif " port " in f" {rule} ":
        port, proto = rule_attr(rule, "port"), rule_attr(rule, "protocol")
        ports = parse_ports([(port, proto)]) if port and proto else []
    elif any(f" {kind} " in f" {rule} " for kind in ("protocol", "icmp-block", "icmp-type",
                                                    "masquerade", "forward-port")):
        return []
    else:  # "rule family=ipv4 source address=X accept": everything from X
        ports = [("tcp", 0, 65535), ("udp", 0, 65535)]
    return [Allow(proto, lo, hi, source) for proto, lo, hi in ports]


def build_firewall(zone: str, blocks: list[dict], service_ports) -> Firewall:
    """Combine a zone's settings and its policies' settings (``getZoneSettings2``
    / ``getPolicySettings`` dicts) into what they let in."""
    fw = Firewall(zone)
    for block in blocks:
        if str(block.get("target", "")).upper() == "ACCEPT":
            fw.accept_all = True
        ports = parse_ports(block.get("ports", []))
        for service in block.get("services", []):
            ports.extend(service_ports(service))
        fw.allows.extend(Allow(proto, lo, hi) for proto, lo, hi in ports)
        # Zones call their rich rules "rules_str", policies "rich_rules".
        for rule in list(block.get("rules_str", [])) + list(block.get("rich_rules", [])):
            fw.allows.extend(parse_rich_rule(rule, service_ports))
    return fw


def _system_bus():
    from gi.repository import Gio
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def _call(conn, interface: str, method: str, args=None):
    from gi.repository import Gio
    reply = conn.call_sync(FIREWALLD, FIREWALLD_PATH, interface, method, args, None,
                           Gio.DBusCallFlags.NONE, TIMEOUT_MS, None)
    return reply.unpack()[0]


def firewalld_running(conn) -> bool:
    from gi.repository import Gio, GLib
    try:
        reply = conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                               "org.freedesktop.DBus", "NameHasOwner",
                               GLib.Variant("(s)", (FIREWALLD,)), None,
                               Gio.DBusCallFlags.NONE, TIMEOUT_MS, None)
        return bool(reply.unpack()[0])
    except Exception:  # noqa: BLE001 - no system bus: nothing to ask
        return False


def load_firewalld(iface: str, conn=None) -> Firewall | None:
    """What firewalld lets in on ``iface``, or None if firewalld isn't running.

    Raises RuntimeError if firewalld is running but didn't answer.
    """
    from gi.repository import GLib
    try:
        conn = conn or _system_bus()
    except Exception:  # noqa: BLE001
        return None
    if not firewalld_running(conn):
        return None
    try:
        zone = _call(conn, f"{INTERFACE}.zone", "getZoneOfInterface",
                     GLib.Variant("(s)", (iface,))) if iface else ""
        if not zone:
            zone = _call(conn, INTERFACE, "getDefaultZone")
        blocks = [_call(conn, f"{INTERFACE}.zone", "getZoneSettings2", GLib.Variant("(s)", (zone,)))]
        try:
            active = _call(conn, f"{INTERFACE}.policy", "getActivePolicies")
        except GLib.Error:  # firewalld < 0.9 has no policies
            active = {}
        for name, zones in active.items():
            ingress, egress = zones.get("ingress_zones", []), zones.get("egress_zones", [])
            if (zone in ingress or "ANY" in ingress) and "HOST" in egress:
                blocks.append(_call(conn, f"{INTERFACE}.policy", "getPolicySettings",
                                    GLib.Variant("(s)", (name,))))
        cache: dict[str, list] = {}

        def service_ports(name: str) -> list:
            if name not in cache:
                try:
                    settings = _call(conn, INTERFACE, "getServiceSettings2", GLib.Variant("(s)", (name,)))
                    cache[name] = parse_ports(settings.get("ports", []))
                except GLib.Error:
                    cache[name] = []
            return cache[name]

        return build_firewall(zone, blocks, service_ports)
    except GLib.Error as exc:
        raise RuntimeError(exc.message) from exc


# --- ufw ----------------------------------------------------------------------------------------

def ufw_conf_enabled(conf: str) -> bool | None:
    for line in conf.splitlines():
        line = line.strip()
        if line.startswith("ENABLED="):
            return line.split("=", 1)[1].strip().strip('"').lower() == "yes"
    return None


def os_release_uses_ufw(text: str) -> bool:
    """Ubuntu, Debian and their derivatives use ufw."""
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key in ("ID", "ID_LIKE") and {"ubuntu", "debian"} & set(value.strip('"').split()):
            return True
    return False


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def detect_ufw() -> tuple[bool, bool | None]:
    """(ufw present, enabled — None when it can't be read)."""
    if in_flatpak():  # the sandbox can't see /etc/ufw, but can see the host's os-release
        return os_release_uses_ufw(_read(HOST_OS_RELEASE) or ""), None
    if not any(os.path.exists(p) for p in UFW_PATHS):
        return False, None
    conf = _read(UFW_CONF)
    return True, (ufw_conf_enabled(conf) if conf is not None else None)


# --- the check ---------------------------------------------------------------------------------

@dataclass
class Check:
    state: str
    port: int
    backend: str = ""        # "firewalld", "ufw" or ""
    zone: str = ""
    iface: str = ""
    subnet: str = ""         # e.g. "192.168.0.0/23"; "" when unknown
    detail: str = ""         # why the state is UNKNOWN (translated; shown in Settings)

    def fix_argvs(self) -> list[list[str]]:
        """The commands (without sudo) that let the local network reach the port."""
        if self.backend == "firewalld":
            zone = [f"--zone={self.zone}"] if self.zone else []
            if self.subnet:
                rule = (f'rule family="ipv4" source address="{self.subnet}" '
                        f'port port="{self.port}" protocol="tcp" accept')
                add = ["firewall-cmd", "--permanent", *zone, f"--add-rich-rule={rule}"]
            else:
                add = ["firewall-cmd", "--permanent", *zone, f"--add-port={self.port}/tcp"]
            return [add, ["firewall-cmd", "--reload"]]
        if self.backend == "ufw":
            source = self.subnet or "any"
            return [["ufw", "allow", "from", source, "to", "any", "port", str(self.port),
                     "proto", "tcp", "comment", RULE_COMMENT]]
        return []

    def undo_argvs(self) -> list[list[str]]:
        """The commands that remove what ``fix_argvs`` added."""
        fix = self.fix_argvs()
        if self.backend == "firewalld" and fix:
            add = fix[0]
            undo = [arg.replace("--add-", "--remove-", 1) if arg.startswith("--add-") else arg
                    for arg in add]
            return [undo, ["firewall-cmd", "--reload"]]
        if self.backend == "ufw" and fix:
            return [["ufw", "delete", *fix[0][1:-2]]]  # rules are matched without the comment
        return []

    @property
    def fix_command(self) -> str:
        return _as_shell(self.fix_argvs())

    @property
    def undo_command(self) -> str:
        return _as_shell(self.undo_argvs())


def _as_shell(argvs: list[list[str]]) -> str:
    return " && ".join("sudo " + shlex.join(argv) for argv in argvs)


def check(port: int, address: str | None = None, *, routes: str | None = None,
          load=load_firewalld, ufw=detect_ufw) -> Check:
    """Can a phone on the network of ``address`` (this computer's LAN address,
    as in the remote's link) connect to TCP ``port``? Blocks briefly on D-Bus:
    call it off the main loop."""
    if address is None:
        from citeline.remote import lan_addresses
        addresses = lan_addresses()
        address = addresses[0] if addresses else None
    route = route_for(address, routes) if address else None
    if route is None:
        return Check(UNKNOWN, port, detail=_("no network connection found"))
    subnet = str(route.subnet) if route.subnet else ""
    try:
        fw = load(route.iface)
    except RuntimeError as exc:
        return Check(UNKNOWN, port, "firewalld", iface=route.iface, subnet=subnet,
                     detail=_("firewalld didn't answer ({error})").format(error=exc))
    if fw is not None:
        sample = route.gateway or (next(route.subnet.hosts(), None) if route.subnet else None)
        if sample is None:
            sample = ipaddress.IPv4Address("192.168.0.1")
        state = OPEN if fw.allows_port("tcp", port, sample) else BLOCKED
        return Check(state, port, "firewalld", fw.zone, route.iface, subnet)
    present, enabled = ufw()
    if present and enabled is not False:
        return Check(MAYBE, port, "ufw", iface=route.iface, subnet=subnet)
    return Check(OPEN, port, "ufw" if present else "", iface=route.iface, subnet=subnet)


# --- fixing it -----------------------------------------------------------------------------------

def can_fix_here(result: Check) -> bool:
    """Can we run the fix with a password prompt (pkexec)? Not from the Flatpak:
    its sandbox can't change the host's firewall."""
    if in_flatpak() or not result.fix_argvs() or shutil.which("pkexec") is None:
        return False
    return shutil.which(result.fix_argvs()[0][0]) is not None


def pkexec_argv(result: Check) -> list[str]:
    """One pkexec call (one password prompt) that runs every fix command."""
    script = " && ".join(shlex.join(argv) for argv in result.fix_argvs())
    return ["pkexec", "/bin/sh", "-c", script]

