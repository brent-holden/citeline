"""Listener plumbing with a fake recognizer and audiotestsrc (no microphone, no model)."""

import threading

import pytest

import gi

try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst
except (ImportError, ValueError):
    pytest.skip("GStreamer typelib not installed", allow_module_level=True)

from teleprompter.speech.listener import Listener, capture_available  # noqa: E402
from teleprompter.speech.model import ENGLISH_20M  # noqa: E402
from tests.loop import pump_for, pump_until  # noqa: E402

Gst.init(None)

# Packaging containers can have the GStreamer typelib without the plugins (CI has them all).
_NEEDED = ("audiotestsrc", "audioconvert", "audioresample", "level", "appsink", "capsfilter")
if any(Gst.ElementFactory.find(name) is None for name in _NEEDED):
    pytest.skip("GStreamer base/good plugins not installed", allow_module_level=True)

TONE = "audiotestsrc wave=sine volume=0.8 is-live=true"
SILENCE = "audiotestsrc wave=silence is-live=true"


class FakeRecognizer:
    """Returns scripted (text, ended) results, one per audio buffer, then repeats the last."""

    def __init__(self, results=(("", False),)):
        self.results = list(results)
        self.feeds = 0
        self.resets = 0
        self.lock = threading.Lock()

    def feed(self, samples):
        with self.lock:
            i = min(self.feeds, len(self.results) - 1)
            self.feeds += 1
            return self.results[i]

    def reset(self):
        self.resets += 1


def make(recognizer, source=SILENCE, **callbacks):
    got = {"texts": [], "ends": 0, "errors": [], "ready": 0, "levels": []}
    listener = Listener(
        ENGLISH_20M,
        on_transcript=got["texts"].append,
        on_utterance_end=lambda: got.__setitem__("ends", got["ends"] + 1),
        on_error=got["errors"].append,
        on_ready=lambda: got.__setitem__("ready", got["ready"] + 1),
        on_level=got["levels"].append,
        source=source,
        recognizer_factory=(recognizer if callable(recognizer) else (lambda: recognizer)),
        **callbacks,
    )
    return listener, got


def test_transcripts_are_delivered_once_each_with_utterance_ends():
    rec = FakeRecognizer([("good", False), ("good", False), ("good morning", False),
                          ("good morning", True), ("", False)])
    listener, got = make(rec)
    listener.start()
    assert pump_until(lambda: got["ends"] or got["errors"], timeout_ms=5000)
    pump_for(200)
    listener.stop()
    assert not got["errors"] and got["ready"] == 1
    assert got["texts"] == ["good", "good morning", "good morning"]  # repeat suppressed; final re-sent
    assert got["ends"] == 1


def test_results_from_before_a_reset_or_stop_are_dropped():
    listener, got = make(FakeRecognizer())
    gen = listener._generation
    listener._deliver(gen, "current", False)
    assert got["texts"] == ["current"]
    listener.reset()
    listener._deliver(gen, "stale", True)           # queued before the reset
    assert got["texts"] == ["current"] and got["ends"] == 0
    listener.stop()
    listener._deliver(gen + 1, "stale too", True)   # queued before the stop
    assert got["texts"] == ["current"] and got["ends"] == 0


def test_reset_resets_the_recognizer_on_the_streaming_thread():
    rec = FakeRecognizer([("hello", False)])
    listener, got = make(rec)
    listener.start()
    assert pump_until(lambda: got["texts"], timeout_ms=5000)
    listener.reset()
    # the same text after a reset is news again (the utterance started over)
    assert pump_until(lambda: rec.resets == 1 and len(got["texts"]) >= 2, timeout_ms=5000)
    listener.stop()
    assert got["texts"][:2] == ["hello", "hello"]


def test_stop_while_loading_keeps_the_model_but_stays_off():
    gate = threading.Event()
    made = []

    def slow_factory():
        gate.wait(5)
        made.append(FakeRecognizer())
        return made[-1]

    listener, got = make(slow_factory)
    listener.start()
    assert listener.listening
    listener.stop()
    assert not listener.listening
    gate.set()
    # the loaded model reaches the main loop a little after the factory returns
    assert pump_until(lambda: listener._recognizer is not None, timeout_ms=5000)
    pump_for(50)
    assert not listener.listening and got["ready"] == 0 and listener._pipeline is None
    # starting again reuses the loaded model straight away
    listener.start()
    assert listener._pipeline is not None and got["ready"] == 1 and len(made) == 1
    listener.stop()


def test_model_load_failure_is_reported():
    def broken():
        raise RuntimeError("bad model file")

    listener, got = make(broken)
    listener.start()
    assert pump_until(lambda: got["errors"], timeout_ms=5000)
    assert got["errors"] == ["Couldn't load the speech model: bad model file"]
    assert not listener.listening


def test_missing_gstreamer_element_is_reported():
    assert "nosuchsrcelement" in capture_available("nosuchsrcelement device=x")
    listener, got = make(FakeRecognizer(), source="nosuchsrcelement")
    listener.start()
    assert pump_until(lambda: got["errors"], timeout_ms=5000)
    assert "missing" in got["errors"][0] and not listener.listening


def test_input_level_is_reported():
    listener, got = make(FakeRecognizer(), source=TONE)
    listener.start()
    assert pump_until(lambda: len(got["levels"]) >= 3, timeout_ms=5000)
    listener.stop()
    assert all(0.0 <= v <= 1.0 for v in got["levels"]) and max(got["levels"]) > 0.8
    assert listener.samples_seen > 0


def test_start_twice_is_harmless():
    listener, got = make(FakeRecognizer())
    listener.start()
    listener.start()
    assert pump_until(lambda: got["ready"], timeout_ms=5000)
    pump_for(100)
    assert got["ready"] == 1
    listener.stop()
    listener.stop()
    assert not listener.listening
