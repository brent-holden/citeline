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


def test_toggle_flips_playing():
    c = ScrollController()
    c.toggle()
    assert c.is_playing
    c.toggle()
    assert not c.is_playing


def test_jump_and_set_position_are_clamped():
    c = ScrollController(total_height_px=1000, word_count=100)
    c.jump_to_fraction(1.7)
    assert c.position_px == 1000.0
    c.jump_to_fraction(-0.2)
    assert c.position_px == 0.0
    c.set_position_px(5000)
    assert c.position_px == 1000.0
    c.set_position_px(-5)
    assert c.position_px == 0.0


def test_constructor_clamps_bad_values():
    c = ScrollController(total_height_px=-50, word_count=-3, wpm=1)
    assert c.position_px == 0 and c.word_count == 0 and c.wpm == 20
    assert c.pixels_per_second == 0.0 and c.progress_fraction == 0.0


def test_word_count_change_changes_the_rate():
    c = ScrollController(total_height_px=6000, word_count=120, wpm=120)
    c.set_word_count(240)
    assert c.pixels_per_second == pytest.approx(50.0)
    c.set_word_count(-1)
    assert c.word_count == 0 and c.pixels_per_second == 0.0


def test_tick_does_not_go_below_the_top():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.play()
    c.tick(-5.0)
    assert c.position_px == 0.0


def test_speed_change_mid_scroll_changes_the_rate():
    c = ScrollController(total_height_px=6000, word_count=120, wpm=120)
    c.play()
    c.tick(1.0)
    c.set_speed(240)
    c.tick(1.0)
    assert c.position_px == pytest.approx(100 + 200)


def test_approach_eases_toward_the_target():
    from teleprompter.scroll_controller import approach
    assert approach(0, 100, 0) == 0
    assert approach(0, 100, -1) == 0                 # never backwards in time
    one = approach(0, 100, 0.1)
    assert 0 < one < 100
    assert approach(0, 100, 10) == pytest.approx(100, abs=1e-6)
    assert approach(100, 0, 0.1) == pytest.approx(100 - one)  # symmetric
    assert approach(0, 100, 0.1, rate=12) > one
