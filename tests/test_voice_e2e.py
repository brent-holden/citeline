"""Voice follow end to end, on recorded speech through the real audio pipeline.

A model's sample clip is played into the same GStreamer pipeline the
microphone uses (a file source in place of pulsesrc), recognised by the real
sherpa-onnx model, matched against a script and followed by VoiceFollow —
nothing faked between the audio and the scroll position. The file is read
faster than real time (nothing in the pipeline is live or syncs to a clock).
Skips without sherpa-onnx, the test models, GStreamer or a display.
"""

import pytest

from citeline.speech.model import CHINESE_SMALL, ENGLISH_20M, JAPANESE_VOSK
from tests.loop import pump_until
from tests.speech_fixtures import require_model

SILENCE_S = 1.5  # a pause after the clip, so the recogniser ends the utterance

CLIP_TEXT = ("After early nightfall the yellow lamps would light up here and there "
             "the squalid quarter of the brothels.")
ZH_TEXT = "对我做了介绍，那么我想说的是呢，大家如果对我的研究感兴趣呢。"
JA_TEXT = ("国があなたのために何ができるかを問うのではなく、"
           "あなたが国のために何ができるかを問いてください。")

CASES = [
    # (model, language, clip in the model dir, what's said, script before / after it)
    pytest.param(ENGLISH_20M, "en", "test_wavs/0.wav", CLIP_TEXT,
                 "Good evening, and welcome. Tonight I will read you a short passage "
                 "from an old novel, so settle in.\n\n",
                 "\n\nThank you for listening, and good night to you all.", id="en"),
    pytest.param(CHINESE_SMALL, "zh", "test_wavs/0.wav", ZH_TEXT,
                 "各位朋友晚上好，欢迎来到今天的讲座。\n\n",
                 "\n\n谢谢大家的聆听，我们下次再见。", id="zh"),
    pytest.param(JAPANESE_VOSK, "ja", "test_wavs/ja.wav", JA_TEXT,
                 "皆さん、こんばんは。今日は有名な演説を紹介します。\n\n",
                 "\n\nご清聴ありがとうございました。また会いましょう。", id="ja"),
]

PCM = "audio/x-raw,format=S16LE,rate=16000,channels=1"


def import_gst():
    try:
        from citeline.speech.listener import Gst, _init_gst
    except (ImportError, ValueError):
        pytest.skip("GStreamer typelib not installed")
    _init_gst()
    return Gst


def clip_source(path: str) -> str:
    """A Listener source: the WAV file, then SILENCE_S of silence, as one stream."""
    Gst = import_gst()
    missing = [e for e in ("filesrc", "wavparse", "audiotestsrc", "concat",
                           "audioconvert", "audioresample")
               if Gst.ElementFactory.find(e) is None]
    if missing:
        pytest.skip(f"GStreamer element(s) missing: {', '.join(missing)}")
    buffers = int(SILENCE_S * 10)
    return (f"filesrc location={path} ! wavparse ! audioconvert ! audioresample ! {PCM} ! c. "
            f"audiotestsrc wave=silence num-buffers={buffers} samplesperbuffer=1600 ! {PCM} ! c. "
            "concat name=c")


def play_to_end(listener, failed=lambda: False, timeout_ms=20000):
    """Run the main loop until the listener has heard the whole source (EOS)
    and every transcript it posted has been delivered, or failed()."""
    from gi.repository import GLib

    done = []
    assert pump_until(lambda: listener._pipeline is not None, timeout_ms), "never started"
    listener._pipeline.get_bus().connect("message::eos", lambda *_: done.append(True))
    assert pump_until(lambda: done or failed(), timeout_ms), "the clip never finished playing"
    ctx = GLib.MainContext.default()
    while ctx.pending():  # transcripts idle_add'ed before EOS
        ctx.iteration(False)


@pytest.mark.parametrize("spec, language, clip, said, before, after", CASES)
def test_listener_transcribes_a_recording_through_the_pipeline(
        monkeypatch, spec, language, clip, said, before, after):
    root = require_model(monkeypatch, spec)
    import_gst()  # skip, not fail, without the GStreamer typelib
    from citeline.speech.listener import Listener
    from citeline.speech.matcher import Matcher

    texts, ends, errors = [], [], []
    listener = Listener(spec, on_transcript=texts.append, language=language,
                        on_utterance_end=lambda: ends.append(len(texts)),
                        on_error=errors.append, source=clip_source(f"{root}/{clip}"))
    listener.start()
    try:
        play_to_end(listener, lambda: errors)
    finally:
        listener.stop()
    assert not errors
    assert ends, "the pause after the clip should end the utterance"
    heard = texts[ends[0] - 1]  # the utterance's final transcript
    # Words heard, in order: nearly all of the clip (small models slip a little).
    matcher = Matcher(said)
    matcher.feed(heard)
    assert matcher.position >= 0.8 * len(matcher.words), heard
    if language == "en":
        assert "YELLOW LAMPS WOULD LIGHT UP" in heard


@pytest.mark.parametrize("spec, language, clip, said, before, after", CASES)
def test_voice_follow_tracks_a_recording_to_the_right_place(
        monkeypatch, spec, language, clip, said, before, after):
    from tests.display_check import have_display
    if not have_display():
        pytest.skip("no display")
    model_root = require_model(monkeypatch, spec)
    import_gst()  # skip, not fail, without the GStreamer typelib
    from gi.repository import Gtk

    from citeline import voice_follow as vf
    from citeline.prompt_view import PromptView
    from citeline.script import Script
    from citeline.scroll_controller import ScrollController
    from citeline.speech.engine import engine_available
    from citeline.speech.listener import capture_available

    source = clip_source(f"{model_root}/{clip}")
    text = before + said + after
    controller = ScrollController()
    view = PromptView(Script(text), controller, font_size=30)
    view.render(Gtk.Snapshot(), 500, 300)  # lay it out: the clip starts lines down
    statuses = []
    voice = vf.VoiceFollow(
        view, controller, on_status=lambda s, d: statuses.append((s, d)),
        language=language, model_id=spec.id,
        source_resolver=lambda _mic: (source, None),  # the "microphone"
        engine_check=lambda: engine_available() or capture_available(source))
    assert voice.spec is spec
    voice.start()
    try:
        play_to_end(voice._listener, lambda: voice.state == vf.ERROR)
    finally:
        voice.stop()
    assert vf.ERROR not in [s for s, _ in statuses], statuses
    assert (vf.LISTENING, "") in statuses

    # Followed past the spoken words, and not into the script after them.
    words = voice.matcher.words
    first = len(vf.matcher_for(before).words)
    last = first + len(vf.matcher_for(said).words)
    pos = voice.matcher.position
    assert last - 2 <= pos <= last, (pos, first, last, [w.text for w in words[first:last]])
    # The highlight ends at the last word followed, inside the spoken passage.
    spoken = text.encode()[:view.spoken_end].decode()
    assert len(before) < len(spoken) <= len(before) + len(said)

    # The scroll eases to the line being read, well below the top.
    target = voice.target_px()
    assert target > 0
    for _ in range(240):
        voice.tick(1 / 60)
    assert abs(controller.position_px - target) < 1.0
