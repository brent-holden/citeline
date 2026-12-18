"""The About dialog (like Airway's) and version numbers that agree."""

import re
from pathlib import Path

import pytest

from teleprompter import __version__
from tests.display_check import have_display

ROOT = Path(__file__).resolve().parent.parent


def pyproject_version() -> str:
    return re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)


def test_versions_agree():
    version = pyproject_version()
    assert __version__ == version, "teleprompter/__init__.py __version__ is stale"
    spec = (ROOT / "packaging" / "teleprompter.spec").read_text()
    assert re.search(r"^Version:\s+(\S+)", spec, re.M).group(1) == version
    changelog = re.search(r"^\* .* - (\S+)-\d+$", spec, re.M).group(1)
    assert changelog == version, "the spec's newest %changelog entry"
    metainfo = (ROOT / "data" / "io.github.brent_holden.Teleprompter.metainfo.xml").read_text()
    assert re.search(r'<release version="([^"]+)"', metainfo).group(1) == version


@pytest.mark.skipif(not have_display(), reason="no display")
def test_about_dialog_contents():
    from gi.repository import Gtk

    from teleprompter.about import APP_ID, build_about
    about = build_about()
    assert about.get_application_name() == "Teleprompter"
    assert about.get_application_icon() == APP_ID
    assert about.get_version() == __version__ == pyproject_version()
    assert about.get_website() == "https://github.com/brent-holden/teleprompter"
    assert about.get_issue_url() == "https://github.com/brent-holden/teleprompter/issues"
    assert about.get_license_type() == Gtk.License.MIT_X11  # LICENSE is MIT
    assert "Brent Holden" in about.get_copyright()
    assert about.get_developers() == ["Brent Holden", "Claude (Anthropic)"]
    assert "drops down" in about.get_comments()
