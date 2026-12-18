"""Placement: monitor choice, offset, and the slide animation (with fakes)."""

import pytest

from teleprompter import placement as pl
from teleprompter.overlay import SLIDE_MS
from teleprompter.settings import SettingsStore
from tests.loop import pump_until


class Rect:
    def __init__(self, x, y, width, height):
        self.x, self.y, self.width, self.height = x, y, width, height


class FakeMonitor:
    def __init__(self, connector, x, width, scale=1, top=0, model="Display"):
        self.connector, self.geo, self.scale = connector, Rect(x, 0, width, 1080), scale
        self.work = Rect(x, top, width, 1080 - top)
        self.model = model

    def get_connector(self):
        return self.connector

    def get_geometry(self):
        return self.geo

    def get_scale_factor(self):
        return self.scale

    def get_workarea(self):
        return self.work

    def get_model(self):
        return self.model

    def get_description(self):
        return None


class FakeDisplay:
    def __init__(self, monitors):
        self.monitors = monitors

    def get_monitors(self):
        return self.monitors


class FakeWindow:
    def __init__(self, monitors, scale=1):
        self.display, self.scale = FakeDisplay(monitors), scale

    def get_display(self):
        return self.display

    def get_scale_factor(self):
        return self.scale


class FakeX11:
    def __init__(self, pointer=None):
        self._pointer = pointer
        self.moves = []
        self.overlays = []

    def pointer(self):
        return self._pointer

    def move(self, xid, x, y):
        self.moves.append((xid, x, y))

    def make_overlay(self, xid):
        self.overlays.append(xid)


LEFT = FakeMonitor("eDP-1", 0, 1920, top=32, model="Laptop")
RIGHT = FakeMonitor("DP-2", 1920, 2560, top=0, model="ASUS PA329CV")


@pytest.fixture
def settings(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    s.set("dropdown_width", 720)
    s.set("dropdown_height", 220)
    return s


def placed(settings, pointer=None, monitors=(LEFT, RIGHT)):
    p = pl.Placement(FakeWindow(list(monitors)), settings)
    p.x11 = FakeX11(pointer)
    p.xid = 42
    return p


def test_monitor_label():
    assert pl.monitor_label(RIGHT) == "ASUS PA329CV (DP-2)"
    assert pl.monitor_label(FakeMonitor("HDMI-1", 0, 10, model=None)) == "HDMI-1"
    assert pl.monitor_label(FakeMonitor(None, 0, 10, model=None)) == "Monitor"


def test_inactive_until_set_up(settings):
    p = pl.Placement(FakeWindow([LEFT]), settings)
    assert not p.active
    p.reposition()  # no-op, no crash
    p.nudge(10)


def test_monitor_under_the_pointer(settings):
    assert placed(settings, pointer=(2500, 100)).monitor() is RIGHT
    assert placed(settings, pointer=(100, 100)).monitor() is LEFT


def test_monitor_falls_back_to_the_first(settings):
    assert placed(settings, pointer=None).monitor() is LEFT


def test_chosen_monitor_wins_over_the_pointer(settings):
    settings.set("dropdown_monitor", "DP-2")
    assert placed(settings, pointer=(100, 100)).monitor() is RIGHT


def test_unplugged_chosen_monitor_falls_back_to_the_pointer(settings):
    settings.set("dropdown_monitor", "HDMI-9")
    assert placed(settings, pointer=(2500, 100)).monitor() is RIGHT


def test_compute_centres_under_the_top_bar_with_offset(settings):
    p = placed(settings, pointer=(100, 100))
    pos = p.compute()
    assert pos.x == (1920 - 720) // 2 and pos.shown_y == 32 and pos.hidden_y == 32 - 220
    settings.set("dropdown_offset", 250)
    assert p.compute().x == (1920 - 720) // 2 + 250


def test_reposition_and_nudge(settings):
    p = placed(settings, pointer=(100, 100))
    p.reposition()
    assert p.x11.moves[-1] == (42, 600, 32)
    p.nudge(40)
    assert p.x11.moves[-1] == (42, 640, 32)


def test_slide_in_and_out(settings):
    p = placed(settings, pointer=(100, 100))
    done = []
    p.slide_in(True, lambda: done.append("in"))
    assert p.x11.moves[0] == (42, 600, 32 - 220)  # starts hidden
    assert pump_until(lambda: done, timeout_ms=SLIDE_MS * 10)
    assert p.x11.moves[-1] == (42, 600, 32) and p.current_y == 32
    p.slide_out(lambda: done.append("out"))
    assert pump_until(lambda: len(done) == 2, timeout_ms=SLIDE_MS * 10)
    assert p.x11.moves[-1][2] == 32 - 220


def test_newer_slide_supersedes_older(settings):
    p = placed(settings, pointer=(100, 100))
    done = []
    p.slide_in(True, lambda: done.append("in"))
    p.slide_out(lambda: done.append("out"))
    assert pump_until(lambda: done, timeout_ms=SLIDE_MS * 10)
    pump_until(lambda: False, timeout_ms=SLIDE_MS * 2)
    assert done == ["out"]


def test_reposition_waits_for_a_slide(settings):
    p = placed(settings, pointer=(100, 100))
    p.slide_in(True, lambda: None)
    count = len(p.x11.moves)
    p.reposition()
    assert len(p.x11.moves) == count


def test_setup_off_x11_returns_false(settings, monkeypatch):
    monkeypatch.setattr(pl, "x11_xid", lambda surface: None)

    class W(FakeWindow):
        def get_surface(self):
            return None

    p = pl.Placement(W([LEFT]), settings)
    assert p.setup() is False and not p.active


def test_setup_makes_an_overlay(settings, monkeypatch):
    monkeypatch.setattr(pl, "x11_xid", lambda surface: 7)

    class W(FakeWindow):
        def get_surface(self):
            return object()

    p = pl.Placement(W([LEFT]), settings)
    p.x11 = FakeX11()
    assert p.setup() and p.active and p.x11.overlays == [7]
    assert p.setup() and p.x11.overlays == [7]  # once
