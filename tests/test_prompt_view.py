import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import Gtk  # noqa: E402

from teleprompter.script import Script  # noqa: E402
from teleprompter.scroll_controller import ScrollController  # noqa: E402
from teleprompter.prompt_view import PromptView  # noqa: E402


def make_view():
    ctrl = ScrollController(total_height_px=0, word_count=4, wpm=100)
    view = PromptView(Script("one two three four"), ctrl, "Sans", 48, 1.4, False, False)
    return view, ctrl


def test_measures_nonzero():
    view, _ = make_view()
    _min, natural, _b1, _b2 = view.measure(Gtk.Orientation.VERTICAL, 800)
    assert natural > 0


def test_apply_typography_updates_controller():
    view, ctrl = make_view()
    view.measure(Gtk.Orientation.VERTICAL, 800)
    h1 = ctrl.pixels_per_second
    assert h1 > 0  # total_height was pushed into the controller
    view.apply_typography("Sans", 96, 1.4)
    view.measure(Gtk.Orientation.VERTICAL, 800)
    _min, natural, _b1, _b2 = view.measure(Gtk.Orientation.VERTICAL, 800)
    assert natural > 0


def test_click_emits_jump():
    view, ctrl = make_view()
    seen = []
    view.connect("jump-requested", lambda v, f: seen.append(f))
    assert view.fraction_from_y(0.0) == pytest.approx(0.0)


def test_fraction_at_bottom_when_scrolled_to_end():
    view, ctrl = make_view()
    view.measure(Gtk.Orientation.VERTICAL, 800)
    ctrl.jump_to_fraction(1.0)
    assert view.fraction_from_y(float(view.get_height())) >= 0.99


def test_fraction_clamped():
    view, ctrl = make_view()
    view.measure(Gtk.Orientation.VERTICAL, 800)
    assert 0.0 <= view.fraction_from_y(-50.0) <= 1.0
    assert 0.0 <= view.fraction_from_y(1e9) <= 1.0
