"""PromptSession: one reading run, independent of where it's displayed.

Owns the scroll controller's playback (countdown, play/pause, speed, jumps),
the scroll *mode*, and timing (elapsed, time left, pace). The drop-down and
the in-window prompter are views over a session; global shortcuts, the tray
and the phone remote drive whichever session is active through the same API.

Scroll modes:
  SPEED     scroll at a fixed words-per-minute rate
  ACTIVATED scroll at that rate only while you're talking (mic level)
  VOICE     follow the words you say (speech recognition, voice_follow.py)
"""

import math

from gi.repository import GLib

from citeline.countdown import Countdown
from citeline.i18n import N_, _
from citeline.voice_follow import VoiceFollow

SPEED, ACTIVATED, VOICE = "speed", "activated", "voice"
MODES = (SPEED, ACTIVATED, VOICE)
# Shown translated: _(MODE_LABELS[mode])
MODE_LABELS = {
    SPEED: N_("Fixed speed"),
    ACTIVATED: N_("While I talk"),
    VOICE: N_("Follow my words"),
}

COUNTDOWN_INTERVAL_MS = 100
SPEAKING_LEVEL = 0.30        # ~ -42 dBFS: talking, not room noise
SPEAKING_HOLD_US = 700_000   # keep scrolling through short gaps between words
PACE_WINDOW_US = 30_000_000  # measure speaking pace over the last 30 s


def format_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


def _default_level_meter(setting, on_level, on_error):
    from citeline.speech.microphones import LevelMeter, choose
    return LevelMeter("", on_level, on_error, source=choose(setting).source)


class VoiceActivity:
    """Is someone talking? Watches the microphone level (no speech model needed)."""

    def __init__(self, on_level=None, on_error=None, meter_factory=_default_level_meter,
                 clock=GLib.get_monotonic_time) -> None:
        self.on_level = on_level
        self.on_error = on_error
        self._factory = meter_factory
        self._clock = clock
        self._meter = None
        self._last_speech_us = None

    @property
    def running(self) -> bool:
        return self._meter is not None

    def start(self, microphone: str) -> None:
        if self._meter is not None:
            return
        self._last_speech_us = None
        try:
            self._meter = self._factory(microphone, self._on_level, self._on_error)
            self._meter.start()
        except (ImportError, ValueError) as exc:
            self._meter = None
            self._on_error(str(exc) or _("GStreamer is not installed"))

    def stop(self) -> None:
        if self._meter is not None:
            self._meter.stop()
            self._meter = None
        self._last_speech_us = None

    @property
    def speaking(self) -> bool:
        return (self._last_speech_us is not None
                and self._clock() - self._last_speech_us <= SPEAKING_HOLD_US)

    def _on_level(self, level: float) -> None:
        if level >= SPEAKING_LEVEL:
            self._last_speech_us = self._clock()
        if self.on_level:
            self.on_level(level)

    def _on_error(self, message: str) -> None:
        self.stop()
        if self.on_error:
            self.on_error(message)


class PromptSession:
    """Playback + mode + timing for one prompter view.

    Callbacks (all optional, called on the main loop):
      on_changed()                 something visible changed (icons, labels)
      on_countdown(n_or_None)      show digit n, or hide the countdown
      on_voice_status(state, text) voice follow / mic status (see voice_follow)
      on_level(0..1)               live mic level while listening
      on_speed_changed(wpm)        the user changed speed through this session
    """

    def __init__(self, settings, prompt_view, controller, voice_factory=VoiceFollow,
                 activity_factory=VoiceActivity, clock=GLib.get_monotonic_time) -> None:
        self.settings = settings
        self.view = prompt_view
        self.controller = controller
        self._clock = clock
        self.on_changed = None
        self.on_countdown = None
        self.on_voice_status = None
        self.on_level = None
        self.on_speed_changed = None

        self.mode = settings.get("scroll_mode") if settings.get("scroll_mode") in MODES else SPEED
        self.countdown_active = False
        self._countdown = None
        self._countdown_source = None
        self._running = False              # play pressed (any mode), countdown excluded
        self._elapsed_us = 0
        self._last_tick_us = None
        self._pace = []                    # (time_us, words_read) samples
        self.activity_error = None
        self._timed_mode = self.mode if self.mode != VOICE else SPEED

        self.voice = voice_factory(
            prompt_view, controller, on_status=self._voice_status,
            language=settings.get("voice_language"), model_id=settings.get("voice_model"),
            microphone=settings.get("microphone"), on_level=self._level,
        )
        self.activity = activity_factory(on_level=self._level, on_error=self._activity_failed)

    # --- state ---------------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """Scrolling/listening, or counting down to it."""
        return self._running or self.countdown_active

    @property
    def wpm(self) -> float:
        return self.controller.wpm

    @property
    def elapsed_seconds(self) -> float:
        return self._elapsed_us / 1e6

    def words_read(self) -> int:
        if self.mode == VOICE:
            return self.voice.matcher.position
        return int(round(self.controller.progress_fraction * self.controller.word_count))

    def pace_wpm(self) -> float | None:
        """Measured words per minute over the last 30 s (None until known)."""
        if len(self._pace) < 2:
            return None
        (t0, w0), (t1, w1) = self._pace[0], self._pace[-1]
        if t1 - t0 < 5_000_000:
            return None
        return (w1 - w0) * 60e6 / (t1 - t0)

    def seconds_left(self) -> float | None:
        total = self.controller.word_count if self.mode != VOICE else len(self.voice.matcher.words)
        if total <= 0:
            return None
        rate = self.wpm
        if self.mode != SPEED:
            rate = self.pace_wpm() or self.wpm  # your actual pace once known
        if rate <= 0:
            return None
        return max(0, total - self.words_read()) * 60.0 / rate

    def time_text(self) -> str:
        left = self.seconds_left()
        # Translators: time left to read the script, e.g. "2:05 left"
        parts = [_("{time} left").format(time=format_duration(left))] if left is not None else []
        pace = self.pace_wpm() if self.mode != SPEED else None
        if pace is not None:
            # Translators: your speaking pace in words per minute
            parts.append(_("{wpm} wpm").format(wpm=int(round(pace))))
        return " · ".join(parts)

    # --- script / settings -----------------------------------------------------------------

    def set_script(self, script) -> None:
        self.pause()
        self.view.script = script
        self.controller.set_word_count(script.word_count)
        self.controller.jump_to_fraction(0.0)
        self.voice.set_script(script.text)
        self._elapsed_us = 0
        self._pace = []
        self._changed()

    def apply_settings(self) -> None:
        self.voice.set_microphone(self.settings.get("microphone"))
        self.voice.set_model(self.settings.get("voice_language"), self.settings.get("voice_model"))
        mode = self.settings.get("scroll_mode")
        if mode in MODES and mode != self.mode:
            self.set_mode(mode, save=False)

    def set_mode(self, mode: str, save: bool = True) -> None:
        if mode not in MODES or mode == self.mode:
            return
        was_running = self.is_running
        self._stop_inputs()
        self._cancel_countdown()
        self.controller.pause()
        if self.mode == VOICE:
            self.voice.disable()
        self.mode = mode
        if mode != VOICE:
            self._timed_mode = mode
        self._pace = []
        if save and self.settings.get("scroll_mode") != mode:
            self.settings.set("scroll_mode", mode)
            self.settings.save()
        if was_running:
            self._running = False
            self._start_running()
        elif mode == VOICE:
            self.voice._set("paused")
        self._changed()

    def toggle_voice(self) -> str:
        """Voice follow on, or back to the timed mode used before; returns the new mode."""
        self.set_mode(self._timed_mode if self.mode == VOICE else VOICE)
        return self.mode

    # --- playback --------------------------------------------------------------------------

    def toggle(self) -> None:
        if self.is_running:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        """Start (with the countdown at the top of the script, in timed modes)."""
        if self.is_running:
            return
        at_top = self.controller.progress_fraction == 0.0 and self.words_read() == 0
        if self.mode != VOICE and self.settings.get("countdown_enabled") and at_top:
            self._begin_countdown()
        else:
            self._start_running()
        self._changed()

    def pause(self) -> None:
        self._cancel_countdown()
        self._stop_inputs()
        self.controller.pause()
        self._running = False
        self._last_tick_us = None
        self._changed()

    def restart(self) -> None:
        self.controller.jump_to_fraction(0.0)
        self.voice.restart()
        self._elapsed_us = 0
        self._pace = []
        self.view.queue_draw()
        self._changed()

    def jump_to_fraction(self, fraction: float) -> None:
        self.controller.jump_to_fraction(fraction)
        if self.mode == VOICE:
            self.voice.jump_to_fraction(fraction)
        self._pace = []
        self.view.queue_draw()
        self._changed()

    # --- sections (markdown headings) --------------------------------------------------------

    @property
    def sections(self) -> list:
        """The script's headings (markup.Section), in order."""
        return list(self.view.sections) if self.view.script is not None else []

    def jump_to_section(self, index: int) -> None:
        """Put section index's heading on the reading line."""
        if 0 <= index < len(self.sections):
            self.jump_to_fraction(self.view.section_fraction(index))

    def step_section(self, direction: int) -> bool:
        """Next (direction > 0) or previous section; True if it moved.

        Back from before the first heading goes to the top of the script.
        """
        if not self.sections:
            return False
        index = self.view.section_at(self.controller.progress_fraction, direction)
        if index is not None:
            self.jump_to_section(index)
            return True
        if direction < 0 and self.controller.position_px > 0:
            self.jump_to_fraction(0.0)
            return True
        return False

    def change_speed(self, delta: float) -> None:
        """User changed speed here (keys/buttons/tray/remote): tell listeners."""
        self.set_speed(self.controller.wpm + delta)
        if self.on_speed_changed:
            self.on_speed_changed(self.controller.wpm)

    def set_speed(self, wpm: float) -> None:
        self.controller.set_speed(wpm)
        self._changed()

    def tick(self, dt: float) -> bool:
        """Advance one frame; True if the view needs redrawing."""
        moved = False
        if self._running:
            self._elapsed_us += int(dt * 1e6)
            if self.mode == SPEED or (self.mode == ACTIVATED and self.activity.speaking):
                before = self.controller.position_px
                self.controller.tick(dt)
                moved = self.controller.position_px != before
            self._sample_pace()
        if self.mode == VOICE:
            moved = self.voice.tick(dt) or moved
        return moved

    # --- internals ---------------------------------------------------------------------------

    def _start_running(self) -> None:
        self._running = True
        self._last_tick_us = None
        if self.mode == SPEED:
            self.controller.play()
        elif self.mode == ACTIVATED:
            self.controller.play()  # tick() gates it on speech
            self.activity_error = None
            self.activity.start(self.settings.get("microphone"))
        else:
            self.voice.start()
            if not self.voice.listening:  # failed straight away (no engine, ...)
                self._running = False

    def _stop_inputs(self) -> None:
        if self.mode == VOICE:
            self.voice.stop()
        self.activity.stop()

    def _begin_countdown(self) -> None:
        self._countdown = Countdown(3.0)
        self._countdown.start()
        self._countdown_last_us = GLib.get_monotonic_time()
        self.countdown_active = True
        if self.on_countdown:
            self.on_countdown(3)
        self._countdown_source = GLib.timeout_add(COUNTDOWN_INTERVAL_MS, self._on_countdown_tick)

    def _on_countdown_tick(self) -> bool:
        # Advance by the real time since the last tick, not the nominal interval:
        # on a busy machine timers fire late, and 3-2-1 should still take 3 s.
        now = GLib.get_monotonic_time()
        elapsed = max(0, now - self._countdown_last_us) / 1_000_000
        self._countdown_last_us = now
        remaining = self._countdown.tick(elapsed)
        if remaining is None:
            self._countdown_source = None
            self.countdown_active = False
            self._start_running()  # before hiding it, so views see it running
            if self.on_countdown:
                self.on_countdown(None)
            self._changed()
            return GLib.SOURCE_REMOVE
        if self.on_countdown:
            self.on_countdown(max(1, math.ceil(remaining)))
        return GLib.SOURCE_CONTINUE

    def _cancel_countdown(self) -> None:
        if self._countdown_source is not None:
            GLib.source_remove(self._countdown_source)
            self._countdown_source = None
        was_active, self.countdown_active = self.countdown_active, False
        if was_active and self.on_countdown:
            self.on_countdown(None)  # (no longer running when the view hears it)

    def _sample_pace(self) -> None:
        now = self._clock()
        words = self.words_read()
        if self._pace and self._pace[-1][1] == words and now - self._pace[-1][0] < 1_000_000:
            return
        self._pace.append((now, words))
        cutoff = now - PACE_WINDOW_US
        while len(self._pace) > 2 and self._pace[0][0] < cutoff:
            self._pace.pop(0)

    def _voice_status(self, state: str, detail: str) -> None:
        if state in ("error",) and self.mode == VOICE:
            self._running = False
        if self.on_voice_status:
            self.on_voice_status(state, detail)
        self._changed()

    def _activity_failed(self, message: str) -> None:
        self.activity_error = message
        if self.mode == ACTIVATED:  # can't scroll without the mic: stop, like voice errors
            self._running = False
            self.controller.pause()
        if self.on_voice_status:
            self.on_voice_status("error", _("Couldn't open the microphone: {error}").format(error=message))
        self._changed()

    def _level(self, level: float) -> None:
        if self.on_level:
            self.on_level(level)

    def _changed(self) -> None:
        if self.on_changed:
            self.on_changed()
