"""VoiceFollow: scroll and highlight the prompter from the speaker's voice.

Ties together the matcher (where in the script you are), the listener
(microphone -> transcripts), the PromptView highlight, and the scroll
position. Languages and models: see speech/model.py.
"""

import logging
import os

from gi.repository import GLib

from citeline.i18n import N_, _
from citeline.markup import render
from citeline.scroll_controller import approach
from citeline.speech.matcher import Matcher
from citeline.speech.model import Download, is_installed, model_for

# Status values reported through on_status(state, detail)
OFF, LOADING, DOWNLOADING, LISTENING, PAUSED, ERROR = (
    "off", "loading", "downloading", "listening", "paused", "error")

FOLLOW_RATE = 6.0  # how briskly the scroll catches up with your voice (per second)
SILENCE_WARN_US = 6_000_000   # warn when the mic has heard nothing for this long
MISMATCH_WORDS = 8            # this many recognised words without progress -> hint

SILENT_LEVEL = 0.12           # ~ -53 dBFS: below this the mic is hearing nothing
# Shown translated (_() where used); {mic} is a microphone's name
HEARD_NOTHING = N_("Not hearing anything from {mic}. Check it isn't muted, or pick another "
                   "microphone in Settings → Voice follow.")
NOT_MATCHING = N_("I can hear you, but the words don't match the script. Is the language "
                  "right? (Settings → Voice follow → Language)")


def matcher_for(text: str) -> Matcher:
    """A matcher over the script as displayed, so word offsets index PromptView's text."""
    shown = render(text)
    return Matcher(shown.text, shown.hidden)


def _default_listener(spec, language="", hotwords=(), **callbacks):
    from citeline.speech.listener import Listener
    return Listener(spec, language=language, hotwords=hotwords, **callbacks)


GSTREAMER_MISSING = N_("GStreamer isn't installed (needed for the microphone): install "
                       "gstreamer1-plugins-good, or gir1.2-gstreamer-1.0 and gstreamer1.0-pulseaudio")


def _default_resolver(setting):
    try:
        from citeline.speech.microphones import choose
        return choose(setting)
    except (ImportError, ValueError):  # no GStreamer: plain default source
        return "pulsesrc", None


def _voice_log() -> logging.Logger:
    """Local diagnostics for "it didn't hear me": ~/.cache/citeline/voice.log.

    Records which microphone and model were used, levels and errors — never
    audio. Transcripts are only logged with CITELINE_DEBUG=1.
    """
    log = logging.getLogger("citeline.voice")
    if not log.handlers:
        from logging.handlers import RotatingFileHandler
        path = os.path.join(GLib.get_user_cache_dir(), "citeline", "voice.log")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            handler = RotatingFileHandler(path, maxBytes=200_000, backupCount=1)
        except OSError:
            handler = logging.NullHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.DEBUG if os.environ.get("CITELINE_DEBUG") else logging.INFO)
        log.propagate = False
    return log


log = _voice_log()


def _default_engine_check():
    from citeline.speech.engine import engine_available
    problem = engine_available()
    if problem:
        return problem
    try:
        from citeline.speech.listener import capture_available
    except (ImportError, ValueError):  # gi: "Namespace Gst not available"
        return _(GSTREAMER_MISSING)
    return capture_available()


class VoiceFollow:
    def __init__(self, prompt_view, controller, on_status=None, language: str = "en", model_id: str = "",
                 listener_factory=_default_listener, engine_check=_default_engine_check,
                 microphone: str = "", source_resolver=_default_resolver,
                 on_level=None, clock=GLib.get_monotonic_time) -> None:
        self.view = prompt_view
        self.controller = controller
        self.on_status = on_status
        self.language = language
        self.spec = model_for(language, model_id)
        self._listener_factory = listener_factory
        self._engine_check = engine_check
        self._resolve = source_resolver
        self.microphone = microphone  # setting: "" = system default, or a source name
        self.on_level = on_level      # callback(0..1) for a live input meter
        self._clock = clock
        self.active_mic = None        # Microphone being listened to (None if unknown)
        self._loudest = 0.0           # peak level this session, for the log
        self._last_heard_us = 0
        self._warned_silence = False
        self._utterance_words = 0
        self._utterance_start_pos = 0
        self._warned_mismatch = False
        self._listener = None
        self.matcher = matcher_for(prompt_view.script.text)
        self._script_words = prompt_view.script.text.split()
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
        if self._listener is not None and text.split() != self._script_words:
            self._listener = None  # its recognizer boosts the old script's words
        self._script_words = text.split()
        self.matcher = matcher_for(text)
        self.view.set_spoken(0)
        if self.state != OFF:
            self._set(PAUSED)

    def _hotwords(self) -> list[str]:
        """Script words, minus [annotations], for the recognizer to boost."""
        words, in_note = [], False
        for w in self._script_words:
            if w.startswith("["):
                in_note = True
            if not in_note:
                words.append(w)
            if w.endswith("]"):
                in_note = False
        return words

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
            spec = self.spec  # if the model changes meanwhile, this download is old news
            Download.start(spec, lambda fraction: self._on_download_progress(fraction, spec),
                           lambda error: self._on_download_done(error, spec))
            return
        if self._listener is None:
            self._listener = self._listener_factory(
                self.spec,
                language=self.language,
                hotwords=self._hotwords(),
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
        self.active_mic = choice.mic if choice is not None else None
        self._notice = notice
        self._listener.source = source
        self._reset_monitoring()
        log.info("start: model=%s language=%s mic=%s source=%s",
                 self.spec.id, self.language, self._mic_name(), source)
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
        if self._want_listen:
            log.info("stop: loudest level %.2f, %d/%d words followed",
                     self._loudest, self.matcher.position, len(self.matcher.words))
        self._want_listen = False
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
        log.debug("heard: %s", text)
        if self.matcher.feed(text) != before:
            self._update_view()
        # Hearing words that never match usually means the wrong language.
        from citeline.speech.matcher import tokens
        self._utterance_words = len(tokens(text))
        if (not self._warned_mismatch and self._utterance_words >= MISMATCH_WORDS
                and self.matcher.position == self._utterance_start_pos):
            self._warned_mismatch = True
            log.info("words not matching the script (language %s?)", self.language)
            self._set(LISTENING, _(NOT_MATCHING))

    # --- microphone monitoring ---------------------------------------------------------

    def _mic_name(self) -> str:
        """The microphone's name (for the log)."""
        return self.active_mic.name if self.active_mic is not None else "the microphone"

    def _mic_display_name(self) -> str:
        return self.active_mic.name if self.active_mic is not None else _("the microphone")

    def _reset_monitoring(self) -> None:
        self._last_heard_us = self._clock()
        self._loudest = 0.0
        self._warned_silence = False
        self._warned_mismatch = False
        self._utterance_words = 0
        self._utterance_start_pos = self.matcher.position

    def _on_ready(self) -> None:
        self._last_heard_us = self._clock()
        log.info("listening (audio flowing)")
        self._set(LISTENING, self._notice or "")

    def _on_active_level(self, level: float) -> None:
        if self.on_level:
            self.on_level(level)
        if not self._want_listen:
            return
        now = self._clock()
        if level > self._loudest:
            if self._loudest < SILENT_LEVEL <= level:
                log.info("first sound heard (level %.2f)", level)
            self._loudest = level
        if level >= SILENT_LEVEL:
            self._last_heard_us = now
            self._warned_silence = False
        elif not self._warned_silence and now - self._last_heard_us >= SILENCE_WARN_US:
            self._warned_silence = True
            log.info("silent for %.0f s on %s", SILENCE_WARN_US / 1e6, self._mic_name())
            self._set(LISTENING, _(HEARD_NOTHING).format(mic=self._mic_display_name()))

    def _on_listener_error(self, message: str) -> None:
        log.info("error: %s", message)
        self._want_listen = False
        self._set(ERROR, message)

    def _on_download_progress(self, fraction: float, spec) -> None:
        if spec is not self.spec:
            return
        self._set(DOWNLOADING, f"{int(fraction * 100)}%")

    def _on_download_done(self, error, spec) -> None:
        if spec is not self.spec:
            return
        if error:
            self._want_listen = False
            self._set(ERROR, _("Couldn't download the speech model: {error}").format(error=error))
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
