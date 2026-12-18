"""Shared pytest fixtures."""

import os

import pytest


def pytest_configure(config):
    """Refuse to run on the live desktop: hundreds of windows would flash up,
    and app tests would reach the real session bus (notifications, portals)."""
    if os.environ.get("CITELINE_TESTS_ON_DESKTOP"):
        return
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    on_desktop = bool(os.environ.get("WAYLAND_DISPLAY")) or bus == f"unix:path=/run/user/{os.getuid()}/bus"
    if on_desktop:
        raise pytest.UsageError(
            "Tests would run on your desktop session. Use scripts/test.sh (Xvfb + a private "
            "D-Bus session), or set CITELINE_TESTS_ON_DESKTOP=1 to do it anyway.")


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Point XDG_CONFIG_HOME at a temp dir so tests never touch real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    # drafts and recent files (library.py); speech models use their own override
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


@pytest.fixture(autouse=True)
def no_real_portal(monkeypatch):
    """Never let a test bind shortcuts in the desktop's real GlobalShortcuts portal.

    The app starts global shortcuts by default; pointed at a name nobody owns,
    they fail fast (and silently). Portal tests pass the fake's name explicitly.
    """
    from citeline import shortcuts

    monkeypatch.setattr(shortcuts, "PORTAL_BUS_NAME", "io.github.brent_holden.Citeline.NoPortal")


@pytest.fixture(autouse=True)
def no_real_background_portal(monkeypatch):
    """Never let a test change the desktop's real login autostart."""
    from citeline import autostart

    monkeypatch.setattr(autostart, "PORTAL_BUS_NAME", "io.github.brent_holden.Citeline.NoPortal")


@pytest.fixture(autouse=True)
def no_real_firewall(monkeypatch):
    """Never let a test read the host's firewall: results would depend on the machine.

    Settings dialogs check the firewall when the phone remote is on; this makes
    that check see "no firewall". Firewall tests pass fakes explicitly.
    """
    from citeline import firewall
    from citeline.settings_dialog import SettingsDialog

    monkeypatch.setattr(firewall, "FIREWALLD", "io.github.brent_holden.Citeline.NoFirewall")
    monkeypatch.setattr(firewall, "UFW_PATHS", ())
    monkeypatch.setattr(SettingsDialog, "firewall_check", staticmethod(
        lambda port, address: firewall.Check(firewall.OPEN, port)))
