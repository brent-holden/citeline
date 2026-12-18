"""Microphone -> recognizer, delivering transcripts on the GLib main loop.

Audio is captured with GStreamer (pulsesrc works on PipeWire via
pipewire-pulse, and inside Flatpak via --socket=pulseaudio), converted to
16 kHz mono, and decoded on GStreamer's streaming thread. Results are posted
back to the main loop with GLib.idle_add.
"""

import array
import threading

import gi

gi.require_version("Gst", "1.0")

from gi.repository import GLib, Gst  # noqa: E402

from citeline.i18n import _, ngettext  # noqa: E402
from citeline.speech.engine import SAMPLE_RATE, Recognizer  # noqa: E402

DEFAULT_SOURCE = "pulsesrc"
CAPS = f"audio/x-raw,format=S16LE,rate={SAMPLE_RATE},channels=1"

_gst_ready = False


def _init_gst() -> None:
    global _gst_ready
    if not _gst_ready:
        Gst.init(None)
        _gst_ready = True


def capture_available(source: str = DEFAULT_SOURCE) -> str | None:
    """None if the GStreamer elements we need exist, else the reason."""
    _init_gst()
    element = source.split()[0]
    missing = [e for e in (element, "audioconvert", "audioresample", "level", "appsink")
               if Gst.ElementFactory.find(e) is None]
    if missing:
        return ngettext("GStreamer element missing: {elements}", "GStreamer elements missing: {elements}",
                        len(missing)).format(elements=", ".join(missing))
    return None


class Listener:
    """Listens while started; calls back on the main loop.

    on_transcript(text): the current utterance's transcript changed.
    on_utterance_end(): the recognizer finished an utterance (after the
        final on_transcript for it).
    on_error(message): capture or recognition failed; listening stopped.
    on_ready(): the recognizer is loaded and audio is flowing in.
    on_level(fraction): input level 0..1 (-60..0 dBFS peak), ~10x a second.

    `recognizer_factory` and `source` exist for tests (e.g. audiotestsrc).
    """

    def __init__(self, spec, on_transcript, on_utterance_end=None, on_error=None,
                 on_ready=None, source: str = DEFAULT_SOURCE, recognizer_factory=None,
                 language: str = "", on_level=None, hotwords=()) -> None:
        self.spec = spec
        self.on_transcript = on_transcript
        self.on_utterance_end = on_utterance_end
        self.on_error = on_error
        self.on_ready = on_ready
        self.on_level = on_level
        self.source = source
        hotwords = tuple(hotwords)
        self._factory = recognizer_factory or (
            lambda: Recognizer(spec, language, hotwords=hotwords))
        self._recognizer = None
        self._pipeline = None
        self._lock = threading.Lock()
        self._generation = 0      # bumps on stop/reset; stale results are dropped
        self._want_reset = False
        self._last_text = ""
        self._loading = False
        self.samples_seen = 0

    @property
    def listening(self) -> bool:
        return self._pipeline is not None or self._loading

    # --- control (main thread) -----------------------------------------------------

    def start(self) -> None:
        if self.listening:
            return
        if self._recognizer is None:
            # Loading the model takes ~0.5 s: keep it off the UI thread.
            self._loading = True
            generation = self._generation
            threading.Thread(target=self._load, args=(generation,), daemon=True,
                             name="speech-load").start()
        else:
            self._start_pipeline()

    def stop(self) -> None:
        with self._lock:
            self._generation += 1
        self._loading = False
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
            bus = self._pipeline.get_bus()
            bus.remove_signal_watch()
            self._pipeline = None

    def reset(self) -> None:
        """Forget the utterance in progress (e.g. after the user jumps)."""
        with self._lock:
            self._generation += 1
            self._want_reset = True
            self._last_text = ""

    # --- internals ---------------------------------------------------------------------

    def _load(self, generation: int) -> None:
        try:
            recognizer = self._factory()
        except Exception as exc:
            GLib.idle_add(self._loaded, generation, None, str(exc) or exc.__class__.__name__)
            return
        GLib.idle_add(self._loaded, generation, recognizer, None)

    def _loaded(self, generation, recognizer, error):
        if recognizer is not None:
            self._recognizer = recognizer
        if not self._loading:
            return GLib.SOURCE_REMOVE  # stopped while loading
        self._loading = False
        if error:
            self._fail(_("Couldn't load the speech model: {error}").format(error=error))
        else:
            self._start_pipeline()
        return GLib.SOURCE_REMOVE

    def _start_pipeline(self) -> None:
        _init_gst()
        problem = capture_available(self.source)
        if problem:
            self._fail(problem)
            return
        try:
            pipeline = Gst.parse_launch(
                f"{self.source} ! audioconvert ! "
                "level interval=100000000 post-messages=true ! "
                f"audioresample ! {CAPS} ! "
                "appsink name=sink emit-signals=true sync=false max-buffers=50 drop=true"
            )
        except GLib.Error as exc:
            self._fail(_("Couldn't open the microphone: {error}").format(error=exc.message))
            return
        sink = pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_sample)
        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self._on_bus_error)
        bus.connect("message::element", self._on_bus_element)
        bus.connect("message::eos", lambda *_: None)
        self._pipeline = pipeline
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self.stop()
            self._fail(_("Couldn't start the microphone"))
            return
        if self.on_ready:
            self.on_ready()

    def _on_bus_element(self, _bus, message) -> None:
        s = message.get_structure()
        if s is None or s.get_name() != "level" or not self.on_level:
            return
        peaks = s.get_value("peak")
        if peaks:
            self.on_level(max(0.0, min(1.0, (max(peaks) + 60.0) / 60.0)))

    def _on_bus_error(self, _bus, message) -> None:
        err, _debug = message.parse_error()
        self.stop()
        self._fail(_("Microphone error: {error}").format(error=err.message))

    def _fail(self, message: str) -> None:
        if self.on_error:
            self.on_error(message)

    def _on_sample(self, sink):  # GStreamer streaming thread
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.EOS
        buffer = sample.get_buffer()
        ok, info = buffer.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.OK
        try:
            pcm = array.array("h", bytes(info.data))
        finally:
            buffer.unmap(info)
        samples = [s / 32768.0 for s in pcm]
        self.samples_seen += len(samples)

        with self._lock:
            if self._want_reset:
                self._recognizer.reset()
                self._want_reset = False
                self._last_text = ""
            current = self._generation  # results are tagged; _deliver drops stale ones
        text, ended = self._recognizer.feed(samples)
        if text != self._last_text or ended:
            self._last_text = "" if ended else text
            GLib.idle_add(self._deliver, current, text, ended)
        return Gst.FlowReturn.OK

    def _deliver(self, generation, text, ended):
        if generation != self._generation:
            return GLib.SOURCE_REMOVE  # from before a stop/reset
        if text:
            self.on_transcript(text)
        if ended and self.on_utterance_end:
            self.on_utterance_end()
        return GLib.SOURCE_REMOVE
