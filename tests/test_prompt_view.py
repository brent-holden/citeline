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


# --- markdown formatting, cue chips, sections ---------------------------------------------

def nodes_of(node, kind):
    found = []

    def walk(n):
        if isinstance(n, kind):
            found.append(n)
        if isinstance(n, Gsk.ContainerNode):
            for i in range(n.get_n_children()):
                walk(n.get_child(i))
        elif hasattr(n, "get_child"):
            walk(n.get_child())

    walk(node)
    return found


def test_plain_text_has_no_formatting():
    view, _ = make_view("one two three\nfour - five * six")
    render_root(view)
    assert view._layout.get_text() == "one two three\nfour - five * six"
    assert view._layout.get_attributes() is None
    assert nodes_of(render_root(view), Gsk.RoundedClipNode) == []


def test_markup_characters_are_hidden():
    view, _ = make_view("# Title\n**bold** and *it* [pause]\n- item")
    render_root(view)
    text = view._layout.get_text()
    assert "*" not in text and "#" not in text and "[" not in text
    assert text.startswith("Title\nbold and it")
    assert "• item" in text
    assert view._layout.get_attributes() is not None


def test_cues_draw_rounded_chips():
    view, _ = make_view("Hello [pause] world [take a breath] end")
    root = render_root(view)
    chips = nodes_of(root, Gsk.RoundedClipNode)
    assert len(chips) == 2
    # each chip sits behind its (dimmed, smaller) label, inside the text column
    runs = [t.get_bounds() for t in nodes_of(root, Gsk.TextNode)]
    for chip in chips:
        b = chip.get_bounds()
        assert MARGIN_FRACTION * W <= b.origin.x and b.origin.x + b.size.width <= W
        assert b.origin.y >= PAD_FRACTION * H - 10
        assert any(b.contains_rect(r) for r in runs), "no text run inside the chip"


def test_cue_text_is_smaller_than_body_text():
    plain, _ = make_view("Hello pause world")
    cued, _ = make_view("Hello [pause] world")
    _x, _y, w_plain, _h = text_bounds(plain)
    _x, _y, w_cued, _h = text_bounds(cued)
    assert w_cued < w_plain + 40   # "pause" at 60% (plus chip padding) instead of full size


def test_headings_are_taller():
    plain, _ = make_view("Title\nbody")
    heading, _ = make_view("# Title\nbody")
    _x, _y, _w, h_plain = text_bounds(plain)
    _x, _y, _w, h_heading = text_bounds(heading)
    assert h_heading > h_plain + 5


SECTIONS_TEXT = ("# One\n" + "alpha " * 60 + "\n## Two\n" + "beta " * 60
                 + "\n# Three\n" + "gamma " * 60)


def test_section_fractions_follow_layout():
    view, ctrl = make_view(SECTIONS_TEXT)
    render_root(view)
    assert [s.title for s in view.sections] == ["One", "Two", "Three"]
    fractions = [view.section_fraction(i) for i in range(3)]
    assert fractions[0] == 0.0 and 0 < fractions[1] < fractions[2] < 1
    # the fraction puts the heading's line at the reading line
    top = view.line_top_px(view.sections[2].byte)
    assert fractions[2] * ctrl._total_height_px == pytest.approx(top)


def test_section_at_next_and_previous():
    view, _ = make_view(SECTIONS_TEXT)
    render_root(view)
    f = [view.section_fraction(i) for i in range(3)]
    assert view.section_at(0.0, +1) == 1
    assert view.section_at(f[1], +1) == 2
    assert view.section_at(f[2], +1) is None
    assert view.section_at(f[2], -1) == 1               # at a heading: the one before
    assert view.section_at((f[1] + f[2]) / 2, -1) == 1  # inside: its own start
    assert view.section_at(0.0, -1) is None


def test_new_script_relayouts():
    view, _ = make_view("one two")
    render_root(view)
    view.script = Script("**three** four")
    render_root(view)
    assert view._layout.get_text() == "three four"


# --- audit: highlighting attributes, geometry before/after layout -------------------------

from gi.repository import Pango  # noqa: E402

from teleprompter import prompt_view as pv  # noqa: E402


def attr_ranges(view, attr_type):
    """[(start, end)] of the layout's attributes of one Pango type."""
    attrs = view._layout.get_attributes()
    if attrs is None:
        return []
    return [(a.start_index, a.end_index) for a in attrs.get_attributes()
            if a.klass.type == attr_type]


def test_highlight_without_a_current_word_softens_everything_spoken():
    view, _ = make_view("one two three four")
    render_root(view)
    view.set_spoken(7)
    assert attr_ranges(view, Pango.AttrType.FOREGROUND) == [(0, 7)]
    assert attr_ranges(view, Pango.AttrType.FOREGROUND_ALPHA) == [(0, 7)]
    assert attr_ranges(view, Pango.AttrType.UNDERLINE) == []


def test_current_word_is_underlined_at_full_strength():
    view, _ = make_view("one two three four")
    render_root(view)
    view.set_spoken(7, (4, 7))
    assert attr_ranges(view, Pango.AttrType.UNDERLINE) == [(4, 7)]
    assert attr_ranges(view, Pango.AttrType.FOREGROUND_ALPHA) == [(0, 4)]   # earlier words dimmed


def test_clearing_the_highlight_restores_plain_text():
    view, _ = make_view("one two three four")
    render_root(view)
    view.set_spoken(7, (4, 7))
    view.set_spoken(-3)                        # clamped to 0
    assert view.spoken_end == 0
    assert view._layout.get_attributes() is None


def test_highlight_survives_relayout_and_typography_changes():
    view, _ = make_view("one two three four")
    view.set_spoken(7, (4, 7))                 # before any layout
    render_root(view)
    assert attr_ranges(view, Pango.AttrType.UNDERLINE) == [(4, 7)]
    view.apply_typography("Sans", 30, 1.2)
    render_root(view)
    assert attr_ranges(view, Pango.AttrType.UNDERLINE) == [(4, 7)]


def test_highlight_and_markup_byte_ranges_coexist_with_unicode():
    text = "# Überblick\n**中文** café [pause] end"
    view, _ = make_view(text)
    render_root(view)
    shown = view.display.text.encode()
    upto = shown.index("café".encode()) + len("café".encode())
    view.set_spoken(upto, (upto - len("café".encode()), upto))
    weights = attr_ranges(view, Pango.AttrType.WEIGHT)
    assert [shown[a:b].decode() for a, b in weights] == ["Überblick", "中文"]
    (a, b), = attr_ranges(view, Pango.AttrType.UNDERLINE)
    assert shown[a:b].decode() == "café"
    scales = attr_ranges(view, Pango.AttrType.SCALE)
    assert [shown[a:b].decode().strip(" ") for a, b in scales] == ["Überblick", "pause"]
    # every attribute boundary falls on a character boundary
    for start, end in weights + scales + [(a, b)]:
        shown[start:end].decode()


def test_highlight_colour_change_reapplies():
    from gi.repository import Gdk
    view, _ = make_view("one two")
    render_root(view)
    view.set_spoken(3, (0, 3))
    red = Gdk.RGBA()
    red.parse("#ff0000")
    view.set_highlight_color(red)
    attrs = view._layout.get_attributes().get_attributes()
    fg = next(a for a in attrs if a.klass.type == Pango.AttrType.FOREGROUND)
    c = fg.as_color().color
    assert (c.red, c.green, c.blue) == (65535, 0, 0)


def test_deep_headings_are_bold_at_body_size():
    view, _ = make_view("#### Four\nbody")
    render_root(view)
    assert attr_ranges(view, Pango.AttrType.WEIGHT) == [(0, 4)]
    scale = next(a for a in view._layout.get_attributes().get_attributes()
                 if a.klass.type == Pango.AttrType.SCALE)
    assert scale.as_float().value == pytest.approx(1.0)
    assert pv.HEADING_SCALE.get(4, 1.0) == 1.0


def test_geometry_before_layout():
    view, _ = make_view(SECTIONS_TEXT)
    assert view.byte_at_fraction(0.5) == 0
    assert view.line_top_px(10) is None
    # section fractions are estimated from byte offsets until laid out
    total = len(view.display.text.encode())
    assert view.section_fraction(1) == pytest.approx(view.sections[1].byte / total)


def test_byte_at_fraction_returns_line_starts():
    view, _ = make_view(LONG_TEXT)
    render_root(view)
    data = view.display.text.encode()
    assert view.byte_at_fraction(0.0) == 0
    assert view.byte_at_fraction(-1.0) == 0
    starts = {line.start_index for line in view._layout.get_lines_readonly()}
    for f in (0.1, 0.33, 0.5, 0.9, 1.0, 2.0):
        b = view.byte_at_fraction(f)
        assert b in starts and 0 <= b <= len(data)
    assert view.byte_at_fraction(0.9) > view.byte_at_fraction(0.1)


def test_byte_at_fraction_and_line_top_with_cjk():
    text = "中文字幕测试，" * 80
    view, _ = make_view(text)
    render_root(view)
    data = view.display.text.encode()
    b = view.byte_at_fraction(0.5)
    assert 0 < b < len(data)
    data[b:].decode()                         # a character boundary
    top = view.line_top_px(b)
    assert top > 0
    # the found line is the one at the fraction's height (within a line's height)
    line_px = view._layout.get_pixel_size().height / view._layout.get_line_count()
    assert abs(top - 0.5 * view._layout_height) <= line_px


def test_line_top_px_clamps_out_of_range_bytes():
    view, _ = make_view(LONG_TEXT)
    render_root(view)
    end = len(view.display.text.encode())
    assert view.line_top_px(-10) == view.line_top_px(0) == 0.0
    assert view.line_top_px(10 ** 9) == view.line_top_px(end)


def test_line_top_px_of_a_heading_after_unicode():
    view, _ = make_view("Ünïcödé 中文\n# Kapitel\nbody")
    render_root(view)
    assert view.line_top_px(view.sections[0].byte) > 0


def test_cue_split_across_lines_gets_no_chip():
    # Cue labels are NBSP-joined so they normally can't wrap; if Pango does break
    # one (char wrapping), no misplaced chip is drawn for it.
    view, _ = make_view("[" + " ".join(["W" * 10] * 3) + "]")
    layout = view._layout_for(135)
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    assert layout.get_line_count() > 1
    view._chips = None
    assert view._chip_rects(layout) == []


def test_cjk_cue_chip_covers_its_label():
    view, _ = make_view("大家好 [微笑] 谢谢")
    root = render_root(view)
    (chip,) = nodes_of(root, Gsk.RoundedClipNode)
    b = chip.get_bounds()
    assert b.size.width > 0 and b.size.height > 0
    runs = [t.get_bounds() for t in nodes_of(root, Gsk.TextNode)]
    assert any(b.contains_rect(r) for r in runs)


def test_chip_cache_is_rebuilt_for_a_new_width():
    view, _ = make_view("Hello [pause] world " * 20)
    view.render(Gtk.Snapshot(), W, H)
    wide = list(view._chips)
    view.render(Gtk.Snapshot(), W // 2, H)
    assert view._chips != wide and len(view._chips) == len(wide)
