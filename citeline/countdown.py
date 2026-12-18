"""Countdown timer shown before scrolling starts."""


class Countdown:
    """A simple countdown driven by explicit ticks (no wall clock)."""

    def __init__(self, seconds: float = 3.0) -> None:
        self._duration = max(0.0, float(seconds))
        self._remaining = self._duration
        self._active = False
        self._finished = False

    @property
    def is_active(self) -> bool:
        return self._active

    def start(self) -> None:
        self._remaining = self._duration
        self._active = True
        self._finished = False

    def tick(self, dt: float) -> "float | None":
        """Advance the countdown by dt seconds.

        Returns the remaining seconds (>= 0), or None once finished.
        Ticking before start() just reports the full duration.
        """
        if self._finished:
            return None
        if not self._active:
            return self._duration
        self._remaining -= dt
        if self._remaining <= 0.0:
            self._remaining = 0.0
            self._active = False
            self._finished = True
            return None
        return self._remaining
