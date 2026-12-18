"""Shared pytest fixtures."""

import os

import pytest


def pytest_configure(config):
    """Refuse to run on the live desktop: hundreds of windows would flash up,
    and app tests would reach the real session bus (notifications, portals)."""
    if os.environ.get("TELEPROMPTER_TESTS_ON_DESKTOP"):
        return
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    on_desktop = bool(os.environ.get("WAYLAND_DISPLAY")) or bus == f"unix:path=/run/user/{os.getuid()}/bus"
    if on_desktop:
        raise pytest.UsageError(
            "Tests would run on your desktop session. Use scripts/test.sh (Xvfb + a private "
            "D-Bus session), or set TELEPROMPTER_TESTS_ON_DESKTOP=1 to do it anyway.")


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Point XDG_CONFIG_HOME at a temp dir so tests never touch real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    # drafts and recent files (library.py); speech models use their own override
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))


@pytest.fixture(autouse=True)
def no_real_portal(monkeypatch):
    """Never let a test bind shortcuts in the desktop's real GlobalShortcuts portal.

    The app starts global shortcuts by default; pointed at a name nobody owns,
    they fail fast (and silently). Portal tests pass the fake's name explicitly.
    """
    from teleprompter import shortcuts

    monkeypatch.setattr(shortcuts, "PORTAL_BUS_NAME", "io.github.brent_holden.Teleprompter.NoPortal")


@pytest.fixture(autouse=True)
def no_real_background_portal(monkeypatch):
    """Never let a test change the desktop's real login autostart."""
    from teleprompter import autostart

    monkeypatch.setattr(autostart, "PORTAL_BUS_NAME", "io.github.brent_holden.Teleprompter.NoPortal")
