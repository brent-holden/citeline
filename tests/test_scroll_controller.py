import pytest
from teleprompter.scroll_controller import ScrollController


def test_speed_mapping():
    # 120 words, 6000 px tall, 120 wpm -> 120 wpm = 2 words/s,
    # 120 words / 2 = 60 s duration -> 6000/60 = 100 px/s
    c = ScrollController(total_height_px=6000, word_count=120, wpm=120)
    assert c.pixels_per_second == pytest.approx(100.0)


def test_empty_script_speed():
    c = ScrollController(total_height_px=6000, word_count=0, wpm=120)
    assert c.pixels_per_second == 0.0
    c.tick(5.0)  # must not raise
    assert c.position_px == 0.0


def test_tick_advances_only_when_playing():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.tick(1.0)
    assert c.position_px == 0.0
    c.play()
    c.tick(2.0)
    assert c.position_px == pytest.approx(2.0 * c.pixels_per_second)


def test_tick_clamps_at_end():
    c = ScrollController(total_height_px=100, word_count=10, wpm=1000)
    c.play()
    c.tick(999.0)
    assert c.position_px == 100.0
    assert c.progress_fraction == 1.0


def test_speed_clamped():
    c = ScrollController(wpm=99999)
    assert c.wpm == 400  # clamped in __init__
    c.set_speed(5)
    assert c.wpm == 20  # clamped in set_speed


def test_set_speed_keeps_position():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.play()
    c.tick(1.0)
    c.pause()
    before = c.position_px
    c.set_speed(300)
    assert c.position_px == before


def test_set_total_height_preserves_fraction():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.jump_to_fraction(0.5)
    c.set_total_height(4000)
    assert c.progress_fraction == pytest.approx(0.5)


def test_jump_then_tick():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.jump_to_fraction(0.9)
    c.pause()
    c.play()
    c.tick(1.0)
    assert c.position_px > 900.0
