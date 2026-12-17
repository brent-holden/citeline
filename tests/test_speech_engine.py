"""Real recognition: sherpa-onnx + the English model on recorded speech."""

import array
import wave

import pytest

from teleprompter.speech.matcher import Matcher
from teleprompter.speech.model import ENGLISH_20M
from tests.loop import pump_until
from tests.speech_fixtures import require_model

CLIP_TEXT = ("After early nightfall the yellow lamps would light up here and there "
             "the squalid quarter of the brothels.")


@pytest.fixture
def model_dir(monkeypatch):
    return require_model(monkeypatch)


def read_wav(path):
    with wave.open(path) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1
        return [s / 32768 for s in array.array("h", w.readframes(w.getnframes()))]


def test_recognizer_transcribes_and_tracks(model_dir):
    from teleprompter.speech.engine import Recognizer

    rec = Recognizer(ENGLISH_20M)
    samples = read_wav(f"{model_dir}/test_wavs/0.wav") + [0.0] * 16000 * 2  # trailing silence
    matcher = Matcher("[smile] " + CLIP_TEXT)
    texts, endpoints = [], 0
    for i in range(0, len(samples), 1600):  # 100 ms chunks, like the mic
        text, ended = rec.feed(samples[i:i + 1600])
        if text:
            texts.append(text)
            matcher.feed(text)
        if ended:
            endpoints += 1
            matcher.new_utterance()
    assert "YELLOW LAMPS" in max(texts, key=len)
    assert endpoints >= 1
    assert matcher.position >= len(matcher.words) - 2  # followed (nearly) to the end


def test_listener_runs_gstreamer_and_delivers_on_main_loop(model_dir):
    from teleprompter.speech.listener import Listener

    clip = f"{model_dir}/test_wavs/0.wav"
    texts, ready, errors = [], [], []
    listener = Listener(
        ENGLISH_20M, on_transcript=texts.append, on_ready=lambda: ready.append(True),
        on_error=errors.append, source=f"filesrc location={clip} ! wavparse",
    )
    listener.start()
    assert listener.listening
    assert pump_until(lambda: errors or any("YELLOW LAMPS" in t for t in texts), timeout_ms=15000)
    assert not errors
    assert ready
    listener.stop()
    assert not listener.listening


def test_listener_reports_a_broken_source(model_dir):
    from teleprompter.speech.listener import Listener

    errors = []
    listener = Listener(ENGLISH_20M, on_transcript=lambda t: None, on_error=errors.append,
                        source="filesrc location=/nonexistent.wav ! wavparse")
    listener.start()
    assert pump_until(lambda: errors, timeout_ms=15000)
    assert not listener.listening
