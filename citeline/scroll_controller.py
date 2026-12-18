"""Scroll state machine: maps words-per-minute to pixels-per-second."""

MIN_WPM = 20.0
MAX_WPM = 400.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def approach(current: float, target: float, dt_seconds: float, rate: float = 6.0) -> float:
    """Ease current toward target (exponential smoothing, `rate` per second)."""
    import math
    t = 1.0 - math.exp(-rate * max(0.0, dt_seconds))
    return current + (target - current) * t


class ScrollController:
    """Drives a pixel offset through a script at a words-per-minute rate.

    The whole script should take (word_count / wpm) minutes to read, so the
    speed in pixels is total_height_px * wpm / (60 * word_count).
    """

    def __init__(
        self,
        total_height_px: float = 0.0,
        word_count: int = 0,
        wpm: float = 140.0,
    ) -> None:
        self._total_height_px = max(0.0, float(total_height_px))
        self._word_count = max(0, int(word_count))
        self._wpm = _clamp(float(wpm), MIN_WPM, MAX_WPM)
        self._position_px = 0.0
        self._is_playing = False

    # --- read-only state -------------------------------------------------

    @property
    def wpm(self) -> float:
        return self._wpm

    @property
    def pixels_per_second(self) -> float:
        """Scroll speed in px/s; 0.0 when there is nothing to scroll."""
        if self._word_count <= 0 or self._total_height_px <= 0.0:
            return 0.0
        return self._total_height_px * self._wpm / (60.0 * self._word_count)

    @property
    def position_px(self) -> float:
        return self._position_px

    @property
    def progress_fraction(self) -> float:
        if self._total_height_px <= 0.0:
            return 0.0
        return self._position_px / self._total_height_px

    @property
    def is_playing(self) -> bool:
        return self._is_playing

    @property
    def word_count(self) -> int:
        return self._word_count

    # --- mutations --------------------------------------------------------

    def set_speed(self, wpm: float) -> None:
        """Set the reading speed in words/minute, clamped to 20..400."""
        self._wpm = _clamp(float(wpm), MIN_WPM, MAX_WPM)

    def set_total_height(self, px: float) -> None:
        """Set the laid-out script height, keeping the progress fraction."""
        fraction = self.progress_fraction
        self._total_height_px = max(0.0, float(px))
        self._position_px = fraction * self._total_height_px

    def set_word_count(self, n: int) -> None:
        self._word_count = max(0, int(n))

    def tick(self, dt_seconds: float) -> None:
        """Advance the position by dt seconds; no-op unless playing."""
        if not self._is_playing:
            return
        self._position_px = _clamp(
            self._position_px + self.pixels_per_second * dt_seconds,
            0.0,
            self._total_height_px,
        )

    def play(self) -> None:
        self._is_playing = True

    def pause(self) -> None:
        self._is_playing = False

    def toggle(self) -> None:
        self._is_playing = not self._is_playing

    def set_position_px(self, px: float) -> None:
        """Place the scroll offset directly (voice follow drives this)."""
        self._position_px = _clamp(float(px), 0.0, self._total_height_px)

    def jump_to_fraction(self, fraction: float) -> None:
        """Jump to a position given as a fraction of the script, 0..1."""
        fraction = _clamp(float(fraction), 0.0, 1.0)
        self._position_px = fraction * self._total_height_px
