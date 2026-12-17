"""VoiceFollow: scroll and highlight the prompter from the speaker's voice.

Ties together the matcher (where in the script you are), the listener
(microphone -> transcripts), the PromptView highlight, and the scroll
position. Languages and models: see speech/model.py.
"""

from teleprompter.scroll_controller import approach
from teleprompter.speech.matcher import Matcher
from teleprompter.speech.model import Download, is_installed, model_for

# Status values reported through on_status(state, detail)
OFF, LOADING, DOWNLOADING, LISTENING, PAUSED, ERROR = (
    "off", "loading", "downloading", "listening", "paused", "error")

FOLLOW_RATE = 6.0  # how briskly the scroll catches up with your voice (per second)


def _default_listener(spec, language="", **callbacks):
    from teleprompter.speech.listener import Listener
    return Listener(spec, language=language, **callbacks)


GSTREAMER_MISSING = ("GStreamer isn't installed (needed for the microphone): install "
                     "gstreamer1-plugins-good, or gir1.2-gstreamer-1.0 and gstreamer1.0-pulseaudio")


def _default_resolver(mic_id):
    try:
        from teleprompter.speech.microphones import resolve
    except (ImportError, ValueError):
        return "pulsesrc", None
    return resolve(mic_id)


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
                 microphone: str = "", source_resolver=_default_resolver) -> None:
        self.view = prompt_view
        self.controller = controller
        self.on_status = on_status
        self.language = language
        self.spec = model_for(language, model_id)
        self._listener_factory = listener_factory
        self._engine_check = engine_check
        self._resolve = source_resolver
        self.microphone = microphone  # PulseAudio source name; "" = system default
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
                on_ready=lambda: self._set(LISTENING, self._notice or ""),
            )
        source, self._notice = self._resolve(self.microphone)
        self._listener.source = source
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
