"""Citeline was called Teleprompter until 0.7.0. Its folders were named
"teleprompter"; on first start, move them to "citeline" so settings, the
draft, recent scripts and downloaded speech models carry over.

(Inside the Flatpak the old app's files live under a different app ID,
~/.var/app/io.github.brent_holden.Teleprompter, which the new sandbox can't
see; the README says how to move them.)
"""

import logging
import os

log = logging.getLogger(__name__)

OLD, NEW = "teleprompter", "citeline"


def _bases() -> list[str]:
    home = os.path.expanduser("~")
    return [
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"),
        os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"),
        os.environ.get("XDG_CACHE_HOME") or os.path.join(home, ".cache"),
    ]


def migrate(bases: list[str] | None = None) -> list[str]:
    """Rename each <base>/teleprompter to <base>/citeline when only the old one
    exists. Returns the folders moved. Never raises: a failed move just means
    starting with defaults."""
    moved = []
    for base in _bases() if bases is None else bases:
        old, new = os.path.join(base, OLD), os.path.join(base, NEW)
        if os.path.isdir(old) and not os.path.lexists(new):
            try:
                os.rename(old, new)
            except OSError as exc:
                log.warning("couldn't move %s to %s: %s", old, new, exc)
                continue
            log.info("moved %s to %s (renamed from Teleprompter)", old, new)
            moved.append(new)
    return moved
