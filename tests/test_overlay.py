"""Drop-down placement maths and backend choice (headless)."""

import pytest

from teleprompter.overlay import SLIDE_MS, drop_position, ease_out_cubic, slide_y, want_x11_backend


def test_centered_under_top_bar_at_2x_scale():
    # Brent's screen: 3072x1728 logical at 2x, top bar ends at y=28 (logical).
    # Measured live: Mutter shows a 720x220 panel at (2352, 56) device px.
    pos = drop_position(monitor_x=0, monitor_width=3072, workarea_top=28, scale=2, width=720, height=220)
    assert (pos.x, pos.shown_y) == (2352, 56)
    assert pos.hidden_y == 56 - 440  # fully above the top bar's bottom edge


def test_scale_1():
    pos = drop_position(0, 1920, 32, 1, 600, 200)
    assert (pos.x, pos.shown_y, pos.hidden_y) == (660, 32, -168)


def test_second_monitor_offset():
    # a monitor to the right of a 1920-wide one
    pos = drop_position(monitor_x=1920, monitor_width=2560, workarea_top=0, scale=1, width=720, height=220)
    assert pos.x == 1920 + (2560 - 720) // 2
    assert pos.shown_y == 0


def test_hidden_panel_is_entirely_above_the_shown_line():
    pos = drop_position(0, 1920, 32, 2, 720, 220)
    assert pos.hidden_y + 220 * 2 == pos.shown_y


def test_ease_out_cubic_endpoints_and_clamping():
    assert ease_out_cubic(0) == 0.0
    assert ease_out_cubic(1) == 1.0
    assert ease_out_cubic(-1) == 0.0
    assert ease_out_cubic(2) == 1.0
    assert ease_out_cubic(0.5) > 0.5  # decelerates: more than half way at half time


def test_slide_y_goes_start_to_end_monotonically():
    ys = [slide_y(-384, 56, t) for t in range(0, SLIDE_MS + 50, 10)]
    assert ys[0] == -384
    assert ys[-1] == 56
    assert all(a <= b for a, b in zip(ys, ys[1:]))


def test_slide_y_upwards():
    assert slide_y(56, -384, 0) == 56
    assert slide_y(56, -384, SLIDE_MS) == -384


def test_slide_zero_duration_jumps():
    assert slide_y(0, 100, 0, duration_ms=0) == 100


@pytest.mark.parametrize("env,expected", [
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, True),       # GNOME Wayland + XWayland
    ({"XDG_SESSION_TYPE": "wayland"}, False),                       # no XWayland
    ({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"}, False),          # already X11
    ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0", "GDK_BACKEND": "wayland"}, False),  # user's choice wins
])
def test_want_x11_backend(env, expected):
    assert want_x11_backend(env) is expected


def test_offset_moves_sideways():
    centred = drop_position(0, 1920, 32, 2, 720, 220)
    right = drop_position(0, 1920, 32, 2, 720, 220, offset=300)
    left = drop_position(0, 1920, 32, 2, 720, 220, offset=-300)
    assert right.x == centred.x + 600 and left.x == centred.x - 600
    assert right.shown_y == centred.shown_y


def test_offset_never_pushes_the_panel_off_the_monitor():
    far_right = drop_position(1920, 2560, 0, 1, 720, 220, offset=99999)
    far_left = drop_position(1920, 2560, 0, 1, 720, 220, offset=-99999)
    assert far_right.x == 1920 + 2560 - 720
    assert far_left.x == 1920


def test_panel_wider_than_the_monitor_sits_at_its_left_edge():
    pos = drop_position(1920, 1280, 0, 1, 2000, 220, offset=300)
    assert pos.x == 1920


def test_offset_clamping_at_2x_scale():
    pos = drop_position(0, 1920, 32, 2, 720, 220, offset=5000)
    assert pos.x == (1920 - 720) * 2


def test_monitor_left_of_the_primary():
    # negative monitor_x (a screen to the left of the primary one)
    pos = drop_position(-1920, 1920, 0, 1, 720, 220)
    assert pos.x == -1920 + (1920 - 720) // 2
    far_left = drop_position(-1920, 1920, 0, 1, 720, 220, offset=-9999)
    assert far_left.x == -1920
