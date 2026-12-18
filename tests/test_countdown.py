import pytest
from teleprompter.countdown import Countdown


def test_counts_down():
    c = Countdown(3.0)
    c.start()
    assert c.tick(1.0) == pytest.approx(2.0)
    assert c.tick(2.0) is None
    assert not c.is_active


def test_not_started_returns_full():
    c = Countdown(3.0)
    assert c.tick(0.5) == pytest.approx(3.0)


def test_finished_stays_finished():
    c = Countdown(1.0)
    c.start()
    c.tick(5.0)
    assert c.tick(1.0) is None


def test_restart_after_finishing_counts_again():
    """Regression: start() after a finished countdown returned None straight away."""
    c = Countdown(3.0)
    c.start()
    assert c.tick(4.0) is None
    c.start()
    assert c.is_active
    assert c.tick(1.0) == pytest.approx(2.0)


def test_restart_midway_resets_the_time():
    c = Countdown(3.0)
    c.start()
    c.tick(2.5)
    c.start()
    assert c.tick(0.5) == pytest.approx(2.5)


def test_zero_and_negative_durations_finish_on_the_first_tick():
    for seconds in (0, -2):
        c = Countdown(seconds)
        c.start()
        assert c.tick(0.0) is None and not c.is_active


def test_exactly_reaching_zero_finishes():
    c = Countdown(1.0)
    c.start()
    assert c.tick(0.5) == pytest.approx(0.5)
    assert c.tick(0.5) is None


def test_not_active_before_start():
    assert not Countdown(3.0).is_active
