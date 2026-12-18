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


# --- audit: multi-monitor, HiDPI, offset clamping --------------------------------------------------

def test_chosen_monitor_works_without_a_pointer(settings):
    settings.set("dropdown_monitor", "DP-2")
    assert placed(settings, pointer=None).monitor() is RIGHT


def test_pointer_off_every_monitor_falls_back_to_the_first(settings):
    assert placed(settings, pointer=(99999, 99999)).monitor() is LEFT


def test_pointer_on_the_boundary_belongs_to_the_right_monitor(settings):
    assert placed(settings, pointer=(1919, 0)).monitor() is LEFT
    assert placed(settings, pointer=(1920, 0)).monitor() is RIGHT


def test_pointer_is_in_device_pixels_on_hidpi(settings):
    left = FakeMonitor("eDP-1", 0, 1536, scale=2)       # 3072 device px wide
    right = FakeMonitor("DP-1", 1536, 1920, scale=2)
    p = placed(settings, pointer=(3000, 100), monitors=(left, right))
    assert p.monitor() is left                          # 3000 < 1536 * 2
    p = placed(settings, pointer=(3100, 100), monitors=(left, right))
    assert p.monitor() is right


def test_compute_on_the_chosen_second_monitor(settings):
    settings.set("dropdown_monitor", "DP-2")
    pos = placed(settings, pointer=(100, 100)).compute()
    assert pos.x == 1920 + (2560 - 720) // 2
    assert pos.shown_y == 0 and pos.hidden_y == -220


def test_compute_clamps_the_offset_to_the_monitor(settings):
    settings.set("dropdown_monitor", "DP-2")
    settings.set("dropdown_offset", 4000)
    assert placed(settings).compute().x == 1920 + 2560 - 720
    settings.set("dropdown_offset", -4000)
    assert placed(settings).compute().x == 1920       # not onto the left monitor


def test_compute_uses_the_window_scale(settings):
    p = pl.Placement(FakeWindow([LEFT], scale=2), settings)
    p.x11, p.xid = FakeX11(), 42
    pos = p.compute()
    assert pos.x == (1920 - 720) // 2 * 2 and pos.shown_y == 64 and pos.hidden_y == 64 - 440


def test_compute_without_a_workarea_uses_the_monitor_top(settings):
    class Old(FakeMonitor):
        get_workarea = None

    mon = Old("VGA-1", 0, 1920, top=32)
    pos = placed(settings, monitors=(mon,)).compute()
    assert pos.shown_y == 0


def test_size_changes_are_used_on_reposition(settings):
    p = placed(settings, pointer=(100, 100))
    settings.set("dropdown_width", 1000)
    p.reposition()
    assert p.x11.moves[-1] == (42, (1920 - 1000) // 2, 32)


def test_reposition_follows_a_monitor_change(settings):
    p = placed(settings, pointer=(100, 100))
    p.reposition()
    settings.set("dropdown_monitor", "DP-2")
    p.reposition()
    assert p.x11.moves[-1] == (42, 1920 + (2560 - 720) // 2, 0)
    assert p.current_y == 0


def test_nudge_before_any_position_does_nothing(settings):
    p = placed(settings, pointer=(100, 100))
    p.nudge(50)
    assert p.x11.moves == []


def test_nudge_is_relative_to_the_saved_position_not_cumulative(settings):
    p = placed(settings, pointer=(100, 100))
    p.reposition()
    p.nudge(10)
    p.nudge(30)                               # drag-update reports the total so far
    assert p.x11.moves[-1] == (42, 630, 32)


def test_slide_in_while_hiding_starts_where_it_is(settings):
    p = placed(settings, pointer=(100, 100))
    p.reposition()
    p.current_y = -100                        # half way up
    done = []
    p.slide_in(False, lambda: done.append(1))
    assert p.x11.moves[-1] == (42, 600, -100)
    assert pump_until(lambda: done, timeout_ms=SLIDE_MS * 10)
    assert p.current_y == 32


def test_slide_y_positions_are_monotonic(settings):
    p = placed(settings, pointer=(100, 100))
    done = []
    p.slide_in(True, lambda: done.append(1))
    assert pump_until(lambda: done, timeout_ms=SLIDE_MS * 10)
    ys = [y for _xid, _x, y in p.x11.moves]
    assert ys == sorted(ys)
    assert ys[0] == -188 and ys[-1] == 32


def test_setup_without_libx11_is_not_active(settings, monkeypatch):
    monkeypatch.setattr(pl, "x11_xid", lambda surface: 7)

    def no_display():
        raise OSError("cannot open X display")

    monkeypatch.setattr(pl, "X11", no_display)

    class W(FakeWindow):
        def get_surface(self):
            return object()

    p = pl.Placement(W([LEFT]), settings)
    assert p.setup() is False and not p.active


def test_x11_xid_of_a_non_x11_surface_is_none():
    assert pl.x11_xid(object()) is None


def test_monitor_label_uses_the_description_without_a_model():
    class Described(FakeMonitor):
        def get_description(self):
            return "Built-in display"

    assert pl.monitor_label(Described("eDP-1", 0, 10, model=None)) == "Built-in display (eDP-1)"
