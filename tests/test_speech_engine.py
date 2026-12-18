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
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
        return [s / 32768 for s in array.array("h", w.readframes(w.getnframes()))]


def read_wav_rate(path):
    with wave.open(path) as w:
        return w.getframerate()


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


def import_listener():
    try:
        from teleprompter.speech.listener import Listener
    except (ImportError, ValueError):
        pytest.skip("GStreamer typelib not installed")
    return Listener


def test_listener_runs_gstreamer_and_delivers_on_main_loop(model_dir):
    Listener = import_listener()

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
    Listener = import_listener()

    errors = []
    listener = Listener(ENGLISH_20M, on_transcript=lambda t: None, on_error=errors.append,
                        source="filesrc location=/nonexistent.wav ! wavparse")
    listener.start()
    assert pump_until(lambda: errors, timeout_ms=15000)
    assert not listener.listening


# --- other languages: one per recogniser kind ------------------------------------------------

from teleprompter.speech.model import CHINESE_SMALL, JAPANESE_VOSK, RUSSIAN_SMALL  # noqa: E402

LANGUAGE_CASES = [
    # (model, language, clip inside the model dir, the script being read)
    pytest.param(RUSSIAN_SMALL, "ru", "test_wavs/0.wav", "Я тебя люблю.", id="ru-transducer"),
    pytest.param(CHINESE_SMALL, "zh", "test_wavs/0.wav",
                 "对我做了介绍，那么我想说的是呢，大家如果对我的研究感兴趣呢。", id="zh-ctc"),
    pytest.param(JAPANESE_VOSK, "ja", "test_wavs/ja.wav",
                 "国があなたのために何ができるかを問うのではなく、"
                 "あなたが国のために何ができるかを問いてください。", id="ja-kaldi"),
]


@pytest.mark.parametrize("spec, language, clip, script", LANGUAGE_CASES)
def test_other_languages_transcribe_and_track(monkeypatch, spec, language, clip, script):
    from teleprompter.speech.engine import Recognizer

    root = require_model(monkeypatch, spec)
    path = f"{root}/{clip}"
    rate = read_wav_rate(path)
    samples = read_wav(path) + [0.0] * rate * 2
    rec = Recognizer(spec, language)
    matcher = Matcher(script)
    chunk = rate // 10
    for i in range(0, len(samples), chunk):
        text, ended = rec.feed(samples[i:i + chunk], rate)
        if text:
            matcher.feed(text)
        if ended:
            matcher.new_utterance()
    # followed at least 80% of the way (small models misrecognise a little)
    assert matcher.position >= 0.8 * len(matcher.words), (matcher.position, len(matcher.words))


# --- hotwords --------------------------------------------------------------------------------

def transcribe(rec, samples, rate=16000):
    best = ""
    for i in range(0, len(samples), rate // 10):
        text, _ = rec.feed(samples[i:i + rate // 10], rate)
        best = max(best, text, key=len)
    return best


def test_hotwords_fix_a_rare_word(model_dir):
    """Greedy search hears "brothels" as BRAFFLELS; boosting the script's words fixes it."""
    from teleprompter.speech.engine import Recognizer

    samples = read_wav(f"{model_dir}/test_wavs/0.wav") + [0.0] * 16000
    plain = transcribe(Recognizer(ENGLISH_20M), samples)
    boosted_rec = Recognizer(ENGLISH_20M, hotwords=CLIP_TEXT.split())
    assert "▁BRO" in boosted_rec.hotwords.replace(" ", "") or "BRO" in boosted_rec.hotwords
    boosted = transcribe(boosted_rec, samples)
    assert "BROTHELS" not in plain  # the near miss this guards against
    assert "BROTHELS" in boosted
    assert "YELLOW LAMPS" in boosted


def test_hotwords_on_another_transducer(monkeypatch):
    from teleprompter.speech.engine import Recognizer

    root = require_model(monkeypatch, RUSSIAN_SMALL)
    samples = read_wav(f"{root}/test_wavs/0.wav") + [0.0] * 16000
    rec = Recognizer(RUSSIAN_SMALL, "ru", hotwords="Я тебя люблю очень-очень сильно".split())
    matcher = Matcher("Я тебя люблю.")
    matcher.feed(transcribe(rec, samples))
    assert matcher.position >= 2


def test_models_without_hotwords_ignore_them(monkeypatch):
    from teleprompter.speech.engine import Recognizer

    require_model(monkeypatch, CHINESE_SMALL)
    assert Recognizer(CHINESE_SMALL, "zh", hotwords=["Kubernetes"]).hotwords == ""
