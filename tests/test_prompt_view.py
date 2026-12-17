import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import Gsk, Gtk  # noqa: E402

from teleprompter.prompt_view import MARGIN_FRACTION, PAD_FRACTION, PromptView  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.scroll_controller import ScrollController  # noqa: E402

W, H = 800, 600
LONG_TEXT = "one two three four five six seven eight nine ten " * 30


def make_view(text="one two three four", **kwargs):
    ctrl = ScrollController(total_height_px=0, word_count=len(text.split()), wpm=100)
    view = PromptView(Script(text), ctrl, "Sans", 48, 1.4, **kwargs)
    return view, ctrl


def render_root(view):
    snapshot = Gtk.Snapshot()
    view.render(snapshot, W, H)
    return snapshot.to_node()


def test_scrolled_text_cannot_paint_outside_viewport():
    # Text scrolled above the top once painted over the header bar.
    view, ctrl = make_view(LONG_TEXT)
    ctrl.jump_to_fraction(0.5)
    root = render_root(view)
    b = root.get_bounds()
    assert (b.origin.x, b.origin.y, b.size.width, b.size.height) == (0, 0, W, H)


def text_bounds(view):
    """Render a W x H frame and return the (x, y, w, h) box the text lands in.

    The frame is a container of [background ColorNode, text nodes...] (one
    text node per laid-out line, or a single TransformNode wrapping them when
    flipped); bounds are already in frame coordinates either way, so the text
    box is the union of everything after the background.
    """
    root = render_root(view)
    if isinstance(root, Gsk.ClipNode):  # GSK drops the clip when nothing overflows
        root = root.get_child()
    n = root.get_n_children()
    assert n >= 2, "expected background + text"
    b = root.get_child(1).get_bounds()
    for i in range(2, n):
        b = b.union(root.get_child(i).get_bounds())
    return b.origin.x, b.origin.y, b.size.width, b.size.height


def test_measure_is_a_cheap_viewport_request():
    view, ctrl = make_view()
    _min, natural, _b1, _b2 = view.measure(Gtk.Orientation.VERTICAL, 800)
    assert natural > 0
    # measuring must not lay out text or disturb the scroll state
    assert ctrl.pixels_per_second == 0.0


def test_render_syncs_controller_height():
    view, ctrl = make_view()
    text_bounds(view)
    assert ctrl.pixels_per_second > 0


def test_text_starts_below_top_padding_and_inside_margin():
    view, _ = make_view()
    x, y, _w, _h = text_bounds(view)
    assert y >= PAD_FRACTION * H
    assert x >= MARGIN_FRACTION * W


def test_text_wraps_inside_side_margins():
    view, _ = make_view(LONG_TEXT)
    x, _y, w, _h = text_bounds(view)
    assert x + w <= W - MARGIN_FRACTION * W + 1


def test_scrolling_moves_text_up():
    view, ctrl = make_view(LONG_TEXT)
    _x, y0, _w, _h = text_bounds(view)
    ctrl.jump_to_fraction(0.5)
    _x, y1, _w, _h = text_bounds(view)
    assert y1 < y0 - 100


@pytest.mark.parametrize("flip_h,flip_v", [(True, False), (False, True), (True, True)])
def test_flipped_text_stays_on_screen(flip_h, flip_v):
    view, _ = make_view(flip_horizontal=flip_h, flip_vertical=flip_v)
    x, y, w, h = text_bounds(view)
    assert 0 <= x and x + w <= W
    assert 0 <= y and y + h <= H


def test_vertical_flip_mirrors_padding_to_bottom():
    view, _ = make_view(flip_vertical=True)
    _x, y, _w, h = text_bounds(view)
    # the first line sits PAD_FRACTION above the bottom instead of below the top
    assert y + h <= H - PAD_FRACTION * H + 1


def test_horizontal_flip_mirrors_margin_to_right():
    view, _ = make_view(flip_horizontal=True)
    x, _y, w, _h = text_bounds(view)
    right_margin_edge = W - MARGIN_FRACTION * W
    # mirrored, the text hugs the right margin the way it normally hugs the left
    assert right_margin_edge - 10 <= x + w <= right_margin_edge + 1


def test_apply_typography_relayouts():
    view, ctrl = make_view(LONG_TEXT)
    _x, _y, _w, h_small = text_bounds(view)
    view.apply_typography("Sans", 96, 1.4)
    _x, _y, _w, h_big = text_bounds(view)
    assert h_big > h_small


def test_click_emits_jump():
    view, _ = make_view()
    seen = []
    view.connect("jump-requested", lambda v, f: seen.append(f))
    view._on_click_released(None, 1, 10.0, 0.0)
    assert seen == [pytest.approx(0.0)]


def test_fraction_clamped():
    view, _ = make_view()
    text_bounds(view)
    assert view.fraction_from_y(-50.0) == 0.0
    assert view.fraction_from_y(1e9) == 1.0
