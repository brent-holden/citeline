"""Shared pytest fixtures."""

import pytest


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Point XDG_CONFIG_HOME at a temp dir so tests never touch real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    # drafts and recent files (library.py); speech models use their own override
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
