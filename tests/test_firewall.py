"""Firewall check for the phone remote: parsing, a fake firewalld, the fix commands."""

import ipaddress

import pytest
from gi.repository import Gio, GLib

from teleprompter import firewall
from tests.test_shortcuts import bus  # noqa: F401  (private dbus-daemon fixture)
from tests.test_tray import connect

# wlp0s20f3: 192.168.0.0/23 via 192.168.0.1; wt0: a VPN on 100.90.0.0/16
ROUTES = """\
Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
wlp0s20f3\t00000000\t0100A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0
wt0\t00005A64\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
wlp0s20f3\t0000A8C0\t00000000\t0001\t0\t0\t600\t00FEFFFF\t0\t0\t0
"""


# --- routes ---------------------------------------------------------------------------------

def test_route_for_a_lan_address():
    route = firewall.route_for("192.168.1.20", ROUTES)
    assert route.iface == "wlp0s20f3"
    assert route.subnet == ipaddress.ip_network("192.168.0.0/23")
    assert route.gateway == ipaddress.ip_address("192.168.0.1")


def test_route_for_a_vpn_address_has_no_gateway():
    route = firewall.route_for("100.90.3.4", ROUTES)
    assert route.iface == "wt0" and str(route.subnet) == "100.90.0.0/16" and route.gateway is None


def test_route_for_an_address_on_no_link_uses_the_default_route():
    route = firewall.route_for("10.9.9.9", ROUTES)
    assert route.iface == "wlp0s20f3" and route.subnet is None


def test_route_for_without_routes_or_with_junk():
    assert firewall.route_for("192.168.1.20", "Iface\tDestination\n") is None
    assert firewall.route_for("not-an-ip", ROUTES) is None
    assert firewall.parse_routes("header\nbad line\neth0 zz zz 0 0 0 0 zz\n") == []


# --- rules ------------------------------------------------------------------------------------

def no_services(_name):
    return []


def test_parse_ports():
    assert firewall.parse_ports([("8765", "tcp"), ("1025-65535", "udp"), ("x", "tcp"),
                                 ("1", "sctp")]) == [("tcp", 8765, 8765), ("udp", 1025, 65535)]


def test_rich_rules():
    def services(name):
        return [("tcp", 7000, 7000)] if name == "airway" else []

    rule = 'rule family="ipv4" source address="192.168.0.0/23" service name="airway" accept'
    assert firewall.parse_rich_rule(rule, services) == [
        firewall.Allow("tcp", 7000, 7000, ipaddress.ip_network("192.168.0.0/23"))]
    rule = 'rule family="ipv4" port port="8765" protocol="tcp" accept'
    assert firewall.parse_rich_rule(rule, no_services) == [firewall.Allow("tcp", 8765, 8765)]
    everything = firewall.parse_rich_rule('rule family="ipv4" source address="10.0.0.0/8" accept',
                                          no_services)
    assert {a.proto for a in everything} == {"tcp", "udp"} and everything[0].hi == 65535
    for ignored in ('rule family="ipv4" source address="10.0.0.0/8" port port="1" protocol="tcp" reject',
                    'rule family="ipv4" source NOT address="10.0.0.0/8" accept',
                    'rule family="ipv4" source address="192.168.0.0/23" source-port port="5353" '
                    'protocol="udp" accept',
                    'rule protocol value="icmp" accept',
                    'rule family="ipv4" source address="bogus" accept'):
        assert firewall.parse_rich_rule(ignored, no_services) == [], ignored


def test_build_firewall_from_zone_and_policy():
    zone = {"target": "default", "services": ["dhcpv6-client"], "ports": [],
            "rules_str": ['rule family="ipv4" source address="192.168.0.0/23" port port="7000" '
                          'protocol="tcp" accept']}
    policy = {"target": "CONTINUE", "services": ["mdns"], "ports": [("8000-8010", "tcp")],
              "rich_rules": []}

    def services(name):
        return {"mdns": [("udp", 5353, 5353)], "dhcpv6-client": [("udp", 546, 546)]}.get(name, [])

    fw = firewall.build_firewall("home", [zone, policy], services)
    lan, other = "192.168.1.9", "10.1.1.1"
    assert fw.allows_port("tcp", 7000, lan) and not fw.allows_port("tcp", 7000, other)
    assert fw.allows_port("udp", 5353, other) and fw.allows_port("tcp", 8005, other)
    assert not fw.allows_port("tcp", 8765, lan)
    assert not fw.allows_port("tcp", 7000, "fe80::1")  # an IPv4 rule doesn't cover IPv6


def test_accepting_zone_or_policy_lets_everything_in():
    assert firewall.build_firewall("trusted", [{"target": "ACCEPT"}], no_services).allows_port(
        "tcp", 8765, "192.168.1.9")


# --- the check ----------------------------------------------------------------------------------

def blocked_fw(_iface):
    return firewall.Firewall("home")


def open_fw(_iface):
    return firewall.Firewall("FedoraWorkstation", allows=[firewall.Allow("tcp", 1025, 65535)])


def no_ufw():
    return False, None


def test_check_open():
    result = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=open_fw, ufw=no_ufw)
    assert result.state == firewall.OPEN and result.zone == "FedoraWorkstation"


def test_check_blocked_and_the_fix():
    result = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=blocked_fw, ufw=no_ufw)
    assert (result.state, result.backend, result.zone, result.iface, result.subnet) == (
        firewall.BLOCKED, "firewalld", "home", "wlp0s20f3", "192.168.0.0/23")
    rule = 'rule family="ipv4" source address="192.168.0.0/23" port port="8765" protocol="tcp" accept'
    assert result.fix_argvs() == [
        ["firewall-cmd", "--permanent", "--zone=home", f"--add-rich-rule={rule}"],
        ["firewall-cmd", "--reload"]]
    assert result.fix_command == (
        f"sudo firewall-cmd --permanent --zone=home '--add-rich-rule={rule}' "
        "&& sudo firewall-cmd --reload")
    assert result.undo_argvs()[0][-1] == f"--remove-rich-rule={rule}"


def test_fix_without_a_subnet_opens_the_port():
    result = firewall.check(8765, "10.9.9.9", routes=ROUTES, load=blocked_fw, ufw=no_ufw)
    assert result.state == firewall.BLOCKED
    assert result.fix_argvs()[0][-1] == "--add-port=8765/tcp"
    assert result.undo_argvs()[0][-1] == "--remove-port=8765/tcp"


def test_check_ufw():
    on = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=lambda _i: None,
                        ufw=lambda: (True, True))
    assert on.state == firewall.MAYBE and on.backend == "ufw"
    assert on.fix_argvs() == [["ufw", "allow", "from", "192.168.0.0/23", "to", "any", "port", "8765",
                               "proto", "tcp", "comment", "teleprompter"]]
    assert on.undo_argvs() == [["ufw", "delete", "allow", "from", "192.168.0.0/23", "to", "any",
                                "port", "8765", "proto", "tcp"]]
    unreadable = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=lambda _i: None,
                                ufw=lambda: (True, None))
    assert unreadable.state == firewall.MAYBE
    off = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=lambda _i: None,
                         ufw=lambda: (True, False))
    assert off.state == firewall.OPEN and off.fix_command  # (not offered: it's open)


def test_check_without_any_firewall_or_network():
    none = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=lambda _i: None, ufw=no_ufw)
    assert none.state == firewall.OPEN and none.backend == "" and none.fix_argvs() == []
    offline = firewall.check(8765, "192.168.1.20", routes="Iface\n", load=open_fw, ufw=no_ufw)
    assert offline.state == firewall.UNKNOWN and "network" in offline.detail


def test_check_when_firewalld_does_not_answer():
    def broken(_iface):
        raise RuntimeError("Timeout was reached")

    result = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=broken, ufw=no_ufw)
    assert result.state == firewall.UNKNOWN and "Timeout" in result.detail


def test_ufw_detection_helpers():
    assert firewall.ufw_conf_enabled("# c\nENABLED=yes\n") is True
    assert firewall.ufw_conf_enabled('ENABLED="no"\n') is False
    assert firewall.ufw_conf_enabled("LOGLEVEL=low\n") is None
    assert firewall.os_release_uses_ufw('ID=linuxmint\nID_LIKE="ubuntu debian"\n')
    assert not firewall.os_release_uses_ufw("ID=fedora\n")


def test_pkexec_runs_every_command_in_one_prompt():
    result = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=blocked_fw, ufw=no_ufw)
    argv = firewall.pkexec_argv(result)
    assert argv[:3] == ["pkexec", "/bin/sh", "-c"]
    assert "firewall-cmd --reload" in argv[3] and "sudo" not in argv[3]


def test_no_fix_now_inside_the_flatpak(monkeypatch):
    result = firewall.check(8765, "192.168.1.20", routes=ROUTES, load=blocked_fw, ufw=no_ufw)
    monkeypatch.setattr(firewall, "in_flatpak", lambda: True)
    assert not firewall.can_fix_here(result)
    monkeypatch.setattr(firewall, "in_flatpak", lambda: False)
    monkeypatch.setattr(firewall.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert firewall.can_fix_here(result)


# --- a fake firewalld on a private bus ----------------------------------------------------------

FIREWALLD_XML = """
<node>
  <interface name="org.fedoraproject.FirewallD1">
    <method name="getDefaultZone"><arg type="s" direction="out"/></method>
    <method name="getServiceSettings2">
      <arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
  </interface>
  <interface name="org.fedoraproject.FirewallD1.zone">
    <method name="getZoneOfInterface">
      <arg type="s" direction="in"/><arg type="s" direction="out"/></method>
    <method name="getZoneSettings2">
      <arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
  </interface>
  <interface name="org.fedoraproject.FirewallD1.policy">
    <method name="getActivePolicies"><arg type="a{sa{sas}}" direction="out"/></method>
    <method name="getPolicySettings">
      <arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
  </interface>
</node>
"""
FAKE_NAME = "org.fedoraproject.FirewallD1.Fake"


class FakeFirewalld:
    """Like a home network on Fedora: the Wi-Fi is in "home", which allows
    almost nothing; a policy lets mDNS and a LAN-only service through."""

    def __init__(self, conn, zone_of_iface="home"):
        self.zone_of_iface = zone_of_iface
        self.calls = []
        node = Gio.DBusNodeInfo.new_for_xml(FIREWALLD_XML)
        for iface in node.interfaces:
            conn.register_object(firewall.FIREWALLD_PATH, iface, self._call, None, None)
        owned = []
        self._own = Gio.bus_own_name_on_connection(conn, FAKE_NAME, Gio.BusNameOwnerFlags.NONE,
                                                   lambda *_: owned.append(True), None)
        from tests.loop import pump_until
        assert pump_until(lambda: owned)

    def _call(self, conn, sender, path, iface, method, params, invocation):
        args = params.unpack()
        self.calls.append((method, args))
        sv = lambda d: {k: GLib.Variant(t, v) for k, (t, v) in d.items()}  # noqa: E731
        if method == "getZoneOfInterface":
            out = GLib.Variant("(s)", (self.zone_of_iface,))
        elif method == "getDefaultZone":
            out = GLib.Variant("(s)", ("FedoraWorkstation",))
        elif method == "getZoneSettings2":
            zones = {
                "home": {"target": ("s", "default"), "services": ("as", ["dhcpv6-client"]),
                         "ports": ("a(ss)", []), "rules_str": ("as", [])},
                "FedoraWorkstation": {"target": ("s", "default"), "services": ("as", []),
                                      "ports": ("a(ss)", [("1025-65535", "tcp")])},
            }
            out = GLib.Variant("(a{sv})", (sv(zones[args[0]]),))
        elif method == "getActivePolicies":
            out = GLib.Variant("(a{sa{sas}})", ({
                "lan": {"ingress_zones": ["home"], "egress_zones": ["HOST"]},
                "outbound": {"ingress_zones": ["HOST"], "egress_zones": ["ANY"]},
            },))
        elif method == "getPolicySettings":
            out = GLib.Variant("(a{sv})", (sv({
                "target": ("s", "CONTINUE"), "services": ("as", ["mdns"]),
                "rich_rules": ("as", ['rule family="ipv4" source address="192.168.0.0/23" '
                                      'service name="web" accept'])}),))
        else:  # getServiceSettings2
            ports = {"mdns": [("5353", "udp")], "web": [("8000-8010", "tcp")]}.get(args[0], [])
            out = GLib.Variant("(a{sv})", ({"ports": GLib.Variant("a(ss)", ports)},))
        invocation.return_value(out)


@pytest.fixture
def fake_firewalld(bus, monkeypatch):  # noqa: F811
    """The fake serves on its own connection; the checks use another (as the app's do)."""
    monkeypatch.setattr(firewall, "FIREWALLD", FAKE_NAME)
    return connect(bus), connect(bus)


def off_main_loop(fn):
    """Run fn on a thread, as the app does, so the main loop can serve the fake."""
    import threading
    from tests.loop import pump_until
    out = []
    thread = threading.Thread(target=lambda: out.append(fn()), daemon=True)
    thread.start()
    assert pump_until(lambda: out, timeout_ms=5000)
    return out[0]


def test_reads_zone_policies_and_services_over_dbus(fake_firewalld):
    server, client = fake_firewalld
    fake = FakeFirewalld(server)
    fw = off_main_loop(lambda: firewall.load_firewalld("wlp0s20f3", client))
    assert fw.zone == "home"
    assert fw.allows_port("udp", 5353, "192.168.0.1")      # the policy's service
    assert fw.allows_port("tcp", 8005, "192.168.0.1")      # the policy's rich rule…
    assert not fw.allows_port("tcp", 8005, "10.0.0.1")     # …only from the LAN
    assert not fw.allows_port("tcp", 8765, "192.168.0.1")
    policies = [args[0] for method, args in fake.calls if method == "getPolicySettings"]
    assert policies == ["lan"]  # not the HOST -> ANY one


def test_unbound_interface_uses_the_default_zone(fake_firewalld):
    server, client = fake_firewalld
    FakeFirewalld(server, zone_of_iface="")
    fw = off_main_loop(lambda: firewall.load_firewalld("eth9", client))
    assert fw.zone == "FedoraWorkstation" and fw.allows_port("tcp", 8765, "192.168.0.1")


def test_check_end_to_end_over_dbus(fake_firewalld):
    server, client = fake_firewalld
    FakeFirewalld(server)
    result = off_main_loop(lambda: firewall.check(
        8765, "192.168.1.20", routes=ROUTES,
        load=lambda iface: firewall.load_firewalld(iface, client), ufw=no_ufw))
    assert result.state == firewall.BLOCKED and result.zone == "home"


def test_no_firewalld_on_the_bus(bus, monkeypatch):  # noqa: F811
    monkeypatch.setattr(firewall, "FIREWALLD", "org.fedoraproject.FirewallD1.Nobody")
    assert firewall.load_firewalld("wlp0s20f3", connect(bus)) is None
