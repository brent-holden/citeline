"""VoiceFollow: scroll and highlight the prompter from the speaker's voice.

Ties together the matcher (where in the script you are), the listener
(microphone -> transcripts), the PromptView highlight, and the scroll
position. Languages and models: see speech/model.py.
"""

from gi.repository import GLib

from teleprompter.scroll_controller import approach
from teleprompter.speech.matcher import Matcher
from teleprompter.speech.model import Download, is_installed, model_for

# Status values reported through on_status(state, detail)
OFF, LOADING, DOWNLOADING, LISTENING, PAUSED, ERROR = (
    "off", "loading", "downloading", "listening", "paused", "error")

FOLLOW_RATE = 6.0  # how briskly the scroll catches up with your voice (per second)
SILENCE_WARN_US = 6_000_000   # warn when the mic has heard nothing for this long
MISMATCH_WORDS = 8            # this many recognised words without progress -> hint

HEARD_NOTHING = ("Not hearing anything from {mic}. Check it isn't muted, or pick another "
                 "microphone in Settings → Voice follow.")
SWITCHED = "Switched to {mic} — it can hear you."
NOT_MATCHING = ("I can hear you, but the words don't match the script. Is the language "
                "right? (Settings → Voice follow → Language)")


def _default_listener(spec, language="", **callbacks):
    from teleprompter.speech.listener import Listener
    return Listener(spec, language=language, **callbacks)


GSTREAMER_MISSING = ("GStreamer isn't installed (needed for the microphone): install "
                     "gstreamer1-plugins-good, or gir1.2-gstreamer-1.0 and gstreamer1.0-pulseaudio")


def _default_resolver(setting):
    try:
        from teleprompter.speech.microphones import choose
        return choose(setting)
    except (ImportError, ValueError):  # no GStreamer: plain default source
        return "pulsesrc", None


def _default_scout(mic_id, on_level):
    from teleprompter.speech.microphones import LevelMeter
    return LevelMeter(mic_id, on_level)


def _source_for(mic_id):
    from teleprompter.speech.microphones import source_description
    return source_description(mic_id)


def _default_engine_check():
    from teleprompter.speech.engine import engine_available
    problem = engine_available()
    if problem:
        return problem
    try:
        from teleprompter.speech.listener import capture_available
    except (ImportError, ValueError):  # gi: "Namespace Gst not available"
        return GSTREAMER_MISSING
    return capture_available()


class VoiceFollow:
    def __init__(self, prompt_view, controller, on_status=None, language: str = "en", model_id: str = "",
                 listener_factory=_default_listener, engine_check=_default_engine_check,
                 microphone: str = "", source_resolver=_default_resolver,
                 scout_factory=_default_scout, on_level=None,
                 clock=GLib.get_monotonic_time) -> None:
        self.view = prompt_view
        self.controller = controller
        self.on_status = on_status
        self.language = language
        self.spec = model_for(language, model_id)
        self._listener_factory = listener_factory
        self._engine_check = engine_check
        self._resolve = source_resolver
        self.microphone = microphone  # setting: "" auto, "@default", or a source name
        self.on_level = on_level      # callback(0..1) for a live input meter
        self._scout_factory = scout_factory
        self._clock = clock
        self._choice = None           # microphones.Choice for this listening session
        self.active_mic = None        # Microphone being listened to (None if unknown)
        self._scouts = {}             # mic id -> LevelMeter on the other mics
        self._autoswitch = None
        self._last_heard_us = 0
        self._warned_silence = False
        self._utterance_words = 0
        self._utterance_start_pos = 0
        self._warned_mismatch = False
        self._listener = None
        self.matcher = Matcher(prompt_view.script.text)
        self.state = OFF
        self.detail = ""
        self._notice = None
        self._want_listen = False

    # --- public ----------------------------------------------------------------------

    @property
    def listening(self) -> bool:
        """True while the mic is (or is about to be) on."""
        return self._want_listen

    def set_script(self, text: str) -> None:
        self.stop()
        self.matcher = Matcher(text)
        self.view.set_spoken(0)
        if self.state != OFF:
            self._set(PAUSED)

    def start(self) -> None:
        """Turn the mic on (downloading the model first if needed)."""
        self._want_listen = True
        problem = self._engine_check()
        if problem:
            self._want_listen = False
            self._set(ERROR, problem)
            return
        if not is_installed(self.spec):
            self._set(DOWNLOADING, "0%")
            Download.start(self.spec, self._on_download_progress, self._on_download_done)
            return
        if self._listener is None:
            self._listener = self._listener_factory(
                self.spec,
                language=self.language,
                on_transcript=self._on_transcript,
                on_utterance_end=self.matcher_new_utterance,
                on_error=self._on_listener_error,
                on_ready=self._on_ready,
                on_level=self._on_active_level,
            )
        choice = self._resolve(self.microphone)
        if isinstance(choice, tuple):  # (source, notice) from simple resolvers
            source, notice = choice
            choice = None
        else:
            source, notice = choice.source, choice.notice
        self._choice = choice
        self.active_mic = choice.mic if choice is not None else None
        self._notice = notice
        self._listener.source = source
        self._reset_monitoring()
        self._set(LOADING)
        self._listener.start()  # calls on_ready -> LISTENING once audio flows

    def set_model(self, language: str, model_id: str = "") -> None:
        """Switch language/model; if listening, carry on with the new one."""
        spec = model_for(language, model_id)
        if (language, spec) == (self.language, self.spec):
            return
        was_listening = self._want_listen
        self.stop()
        self._listener = None  # its recognizer is for the old model
        self.language, self.spec = language, spec
        if was_listening:
            self.start()

    def set_microphone(self, mic_id: str) -> None:
        """Switch microphones; if listening, carry on with the new one."""
        if mic_id == self.microphone:
            return
        self.microphone = mic_id
        if self._want_listen and self._listener is not None:
            self._listener.stop()
            self.start()

    def stop(self) -> None:
        self._want_listen = False
        self._stop_scouts()
        if self._listener is not None:
            self._listener.stop()
        if self.state in (LISTENING, LOADING):
            self._set(PAUSED)

    def toggle(self) -> None:
        self.stop() if self._want_listen else self.start()

    def disable(self) -> None:
        self.stop()
        self.view.set_spoken(0)
        self._set(OFF)

    def restart(self) -> None:
        self.matcher.reset()
        if self._listener is not None:
            self._listener.reset()
        self._update_view()

    def jump_to_fraction(self, fraction: float) -> None:
        """The user clicked a line: follow on from its first word."""
        index = self.matcher.word_at_byte(self.view.byte_at_fraction(fraction))
        self.matcher.jump_to(index)
        if self._listener is not None:
            self._listener.reset()
        self._update_view()

    def matcher_new_utterance(self) -> None:
        self.matcher.new_utterance()
        self._utterance_words = 0
        self._utterance_start_pos = self.matcher.position

    def target_px(self) -> float | None:
        """Scroll offset that puts the next word to say on the reading line."""
        words = self.matcher.words
        if not words:
            return None
        pos = self.matcher.position
        byte = words[pos].start if pos < len(words) else words[-1].start
        return self.view.line_top_px(byte)

    def tick(self, dt: float) -> bool:
        """Ease the scroll toward the voice; True if it moved."""
        target = self.target_px()
        if target is None:
            return False
        current = self.controller.position_px
        if abs(target - current) < 0.25:
            return False
        self.controller.set_position_px(approach(current, target, dt, FOLLOW_RATE))
        return True

    # --- callbacks -------------------------------------------------------------------

    def _on_transcript(self, text: str) -> None:
        before = self.matcher.position
        if self.matcher.feed(text) != before:
            self._update_view()
        # Hearing words that never match usually means the wrong language.
        from teleprompter.speech.matcher import tokens
        self._utterance_words = len(tokens(text))
        if (not self._warned_mismatch and self._utterance_words >= MISMATCH_WORDS
                and self.matcher.position == self._utterance_start_pos):
            self._warned_mismatch = True
            self._set(LISTENING, NOT_MATCHING)

    # --- microphone monitoring ---------------------------------------------------------

    def _mic_name(self) -> str:
        return self.active_mic.name if self.active_mic is not None else "the microphone"

    def _reset_monitoring(self) -> None:
        from teleprompter.speech.microphones import AutoSwitch
        self._stop_scouts()
        self._autoswitch = AutoSwitch()
        self._last_heard_us = self._clock()
        self._warned_silence = False
        self._warned_mismatch = False
        self._utterance_words = 0
        self._utterance_start_pos = self.matcher.position

    def _on_ready(self) -> None:
        self._last_heard_us = self._clock()
        self._set(LISTENING, self._notice or "")
        self._start_scouts()

    def _start_scouts(self) -> None:
        choice = self._choice
        if choice is None or not choice.auto:
            return
        active = self.active_mic.id if self.active_mic is not None else None
        for mic in choice.candidates:
            if mic.id != active and mic.id not in self._scouts:
                scout = self._scout_factory(mic.id, lambda level, m=mic.id: self._on_scout_level(m, level))
                self._scouts[mic.id] = scout
                scout.start()

    def _stop_scouts(self) -> None:
        for scout in self._scouts.values():
            scout.stop()
        self._scouts = {}

    def _on_active_level(self, level: float) -> None:
        if self.on_level:
            self.on_level(level)
        if not self._want_listen or self._autoswitch is None:
            return
        now = self._clock()
        active = self.active_mic.id if self.active_mic is not None else ""
        self._autoswitch.update(active, level, now)
        if level >= self._autoswitch.SILENT:
            self._last_heard_us = now
            self._warned_silence = False
            return
        better = self._autoswitch.pick(active, now) if self._scouts else None
        if better is not None:
            self._switch_to(better)
        elif not self._warned_silence and now - self._last_heard_us >= SILENCE_WARN_US:
            self._warned_silence = True
            self._set(LISTENING, HEARD_NOTHING.format(mic=self._mic_name()))

    def _on_scout_level(self, mic_id: str, level: float) -> None:
        if self._autoswitch is not None:
            self._autoswitch.update(mic_id, level, self._clock())

    def _switch_to(self, mic_id: str) -> None:
        mic = next((m for m in self._choice.candidates if m.id == mic_id), None)
        if mic is None or self._listener is None:
            return
        self._stop_scouts()
        self._listener.stop()
        self.active_mic = mic
        self._listener.source = _source_for(mic.id)
        self._autoswitch.forget()
        self._last_heard_us = self._clock()
        self._notice = SWITCHED.format(mic=mic.name)
        self._listener.start()  # -> _on_ready: shows the notice, restarts scouts

    def _on_listener_error(self, message: str) -> None:
        self._want_listen = False
        self._set(ERROR, message)

    def _on_download_progress(self, fraction: float) -> None:
        self._set(DOWNLOADING, f"{int(fraction * 100)}%")

    def _on_download_done(self, error) -> None:
        if error:
            self._want_listen = False
            self._set(ERROR, f"Couldn't download the speech model: {error}")
        elif self._want_listen:
            self.start()
        else:
            self._set(PAUSED)

    # --- helpers -----------------------------------------------------------------------

    def _update_view(self) -> None:
        pos = self.matcher.position
        if pos == 0:
            self.view.set_spoken(0)
        else:
            word = self.matcher.words[pos - 1]
            self.view.set_spoken(word.end, (word.start, word.end))

    def _set(self, state: str, detail: str = "") -> None:
        self.state, self.detail = state, detail
        if self.on_status:
            self.on_status(state, detail)
