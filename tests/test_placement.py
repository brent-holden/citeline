"""Placement: monitor choice, offset, and the slide animation (with fakes)."""

import pytest

from citeline import placement as pl
from citeline import overlay
from citeline.overlay import SLIDE_MS, monitor_workarea
from citeline.settings import SettingsStore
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
    def __init__(self, pointer=None, workareas=()):
        self._pointer = pointer
        self._workareas = list(workareas)  # root (device) pixels
        self.moves = []
        self.overlays = []

    def pointer(self):
        return self._pointer

    def move(self, xid, x, y):
        self.moves.append((xid, x, y))

    def make_overlay(self, xid):
        self.overlays.append(xid)

    def workareas(self):
        return self._workareas


def device_workareas(monitors, scale=1):
    """What Mutter publishes in _GTK_WORKAREAS_D0: one work area per monitor."""
    return [(m.work.x * scale, m.work.y * scale, m.work.width * scale, m.work.height * scale)
            for m in monitors]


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
    p.x11 = FakeX11(pointer, device_workareas(monitors))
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
    p.x11, p.xid = FakeX11(workareas=device_workareas([LEFT], scale=2)), 42
    pos = p.compute()
    assert pos.x == (1920 - 720) // 2 * 2 and pos.shown_y == 64 and pos.hidden_y == 64 - 440


def test_compute_without_a_workarea_uses_the_monitor_top(settings):
    mon = FakeMonitor("VGA-1", 0, 1920, top=32)
    p = placed(settings, monitors=(mon,))
    p.x11 = FakeX11()                         # the WM publishes no work area
    assert p.compute().shown_y == 0


def test_compute_never_asks_gdk_for_the_workarea(settings):
    class Deprecated(FakeMonitor):
        def get_workarea(self):
            raise AssertionError("GdkX11.X11Monitor.get_workarea is deprecated")

    mon = Deprecated("eDP-1", 0, 1920, top=32)
    assert placed(settings, monitors=(mon,)).compute().shown_y == 32


def test_compute_with_a_single_screen_wide_net_workarea(settings):
    # No per-monitor areas: EWMH _NET_WORKAREA spans both monitors, below a 32px bar.
    settings.set("dropdown_monitor", "DP-2")
    p = placed(settings)
    p.x11 = FakeX11(workareas=[(0, 32, 1920 + 2560, 1080 - 32)])
    pos = p.compute()
    assert pos.x == 1920 + (2560 - 720) // 2 and pos.shown_y == 32


# --- monitor_workarea: the WM's work areas clipped to one monitor -------------------------------

def test_monitor_workarea_picks_the_monitors_own_area():
    areas = [(0, 32, 1920, 1048), (1920, 0, 2560, 1080)]
    assert monitor_workarea((0, 0, 1920, 1080), areas, 1) == (0, 32, 1920, 1048)
    assert monitor_workarea((1920, 0, 2560, 1080), areas, 1) == (1920, 0, 2560, 1080)


def test_monitor_workarea_clips_a_screen_wide_area_to_the_monitor():
    screen = [(0, 32, 4480, 1048)]
    assert monitor_workarea((1920, 0, 2560, 1080), screen, 1) == (1920, 32, 2560, 1048)


def test_monitor_workarea_without_areas_is_the_whole_monitor():
    assert monitor_workarea((1920, 0, 2560, 1440), [], 1) == (1920, 0, 2560, 1440)


def test_monitor_workarea_ignores_areas_that_only_touch_the_monitor():
    # The left monitor's area shares an edge with the right monitor but no pixels.
    assert monitor_workarea((1920, 0, 2560, 1080), [(0, 32, 1920, 1048)], 1) == (1920, 0, 2560, 1080)


def test_monitor_workarea_prefers_the_largest_overlap():
    areas = [(1800, 50, 200, 100), (1920, 28, 2560, 1052)]
    assert monitor_workarea((1920, 0, 2560, 1080), areas, 1) == (1920, 28, 2560, 1052)


def test_monitor_workarea_converts_device_pixels_to_logical():
    # Scale 2: the 3072x1728 device-pixel monitor is 1536x864 logical; bar 56 device px.
    assert monitor_workarea((0, 0, 1536, 864), [(0, 56, 3072, 1672)], 2) == (0, 28, 1536, 836)


def test_monitor_workarea_on_a_monitor_below_another():
    areas = [(0, 32, 1920, 1048), (0, 1080, 1920, 1080)]
    assert monitor_workarea((0, 1080, 1920, 1080), areas, 1) == (0, 1080, 1920, 1080)


def test_x11_rect_and_cardinal_helpers():
    assert overlay._rects([0, 32, 1920, 1048, 1920, 0]) == [(0, 32, 1920, 1048)]
    assert overlay._int32(0xFFFFFFF0) == -16 and overlay._int32(56) == 56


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


def test_x11_reads_the_work_areas_from_the_root_window():
    """The real libX11 path, against the test's private Xvfb (no window manager)."""
    import ctypes
    import os

    if not os.environ.get("DISPLAY"):
        pytest.skip("needs an X display (scripts/test.sh provides Xvfb)")
    try:
        x = overlay.X11()
    except OSError:
        pytest.fail(f"DISPLAY={os.environ['DISPLAY']} is set but can't be opened")
    lib, dpy = x._lib, x._dpy
    root = lib.XDefaultRootWindow(dpy)
    lib.XDeleteProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]

    def put(prop, values):
        data = (ctypes.c_long * len(values))(*values)
        lib.XChangeProperty(dpy, root, x._atom(prop), overlay._XA_CARDINAL, 32, 0, data, len(values))

    props = ("_NET_CURRENT_DESKTOP", "_NET_WORKAREA", "_GTK_WORKAREAS_D0", "_GTK_WORKAREAS_D1")
    try:
        for prop in props:
            lib.XDeleteProperty(dpy, root, x._atom(prop))
        assert x.workareas() == []
        put("_NET_WORKAREA", [0, 32, 1920, 1048, 0, 40, 1920, 1040])
        assert x.workareas() == [(0, 32, 1920, 1048)]
        put("_NET_CURRENT_DESKTOP", [1])
        assert x.workareas() == [(0, 40, 1920, 1040)]
        put("_GTK_WORKAREAS_D1", [0, 56, 1920, 1024, 1920, 0, 2560, 1440])
        assert x.workareas() == [(0, 56, 1920, 1024), (1920, 0, 2560, 1440)]
    finally:
        for prop in props:
            lib.XDeleteProperty(dpy, root, x._atom(prop))
        x.flush()
