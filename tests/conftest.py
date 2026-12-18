"""Shared pytest fixtures."""

import pytest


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
