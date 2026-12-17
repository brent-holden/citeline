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
