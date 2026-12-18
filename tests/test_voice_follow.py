"""Voice follow: transcripts -> highlight + scroll, and the drop-down's mic mode.

Uses a fake listener (no microphone); real recognition is covered in
test_speech_engine.py.
"""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import Gtk  # noqa: E402

from teleprompter import voice_follow as vf  # noqa: E402
from teleprompter.dropdown import DropdownWindow  # noqa: E402
from teleprompter.prompt_view import PromptView  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.scroll_controller import ScrollController  # noqa: E402
from teleprompter.settings import SettingsStore  # noqa: E402
from teleprompter.speech import model  # noqa: E402
from tests.loop import pump_for  # noqa: E402

TEXT = ("Good morning everyone, and thanks for joining. Today I want to walk you through "
        "how our team rebuilt the deployment pipeline. ") * 8


class FakeListener:
    instances = []

    def __init__(self, spec, on_transcript, on_utterance_end, on_error, on_ready, language="",
                 on_level=None, hotwords=()):
        self.on_level = on_level
        self.hotwords = list(hotwords)
        self.spec, self.language = spec, language
        self.on_transcript, self.on_utterance_end = on_transcript, on_utterance_end
        self.on_error, self.on_ready = on_error, on_ready
        self.listening = False
        self.resets = 0
        FakeListener.instances.append(self)

    def start(self):
        self.listening = True
        self.on_ready()

    def stop(self):
        self.listening = False

    def reset(self):
        self.resets += 1

    def say(self, sentence):
        words = sentence.split()
        for i in range(1, len(words) + 1):
            self.on_transcript(" ".join(words[:i]))
        self.on_utterance_end()


@pytest.fixture(autouse=True)
def model_installed(monkeypatch):
    monkeypatch.setattr(vf, "is_installed", lambda spec: True)
    FakeListener.instances.clear()


def make_view(width=600, height=300):
    controller = ScrollController()
    view = PromptView(Script(TEXT), controller, font_size=30)
    snap = Gtk.Snapshot()
    view.render(snap, width, height)  # lay it out
    return view, controller


def make_voice(view, controller, statuses=None, engine_check=lambda: None, **kw):
    kw.setdefault("source_resolver", lambda m: ("pulsesrc", None))  # no real devices
    kw.setdefault("listener_factory", FakeListener)
    return vf.VoiceFollow(
        view, controller, on_status=(lambda s, d: statuses.append((s, d))) if statuses is not None else None,
        engine_check=engine_check, **kw)


def spoken_text(view):
    return TEXT.encode()[:view.spoken_end].decode()


def test_speech_highlights_spoken_words():
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    assert voice.listening and statuses[-1][0] == vf.LISTENING
    FakeListener.instances[0].say("good morning everyone and thanks")
    assert spoken_text(view) == "Good morning everyone, and thanks"
    attrs = view._layout.get_attributes()
    assert attrs is not None


def test_scroll_follows_voice_to_the_line_being_read():
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    listener = FakeListener.instances[0]
    for _ in range(4):
        listener.say(TEXT.split(". ")[0])  # repeating won't advance; say new text instead
    listener.say("good morning everyone and thanks for joining today I want to walk you through "
                 "how our team rebuilt the deployment pipeline good morning everyone and thanks "
                 "for joining today I want to walk you through how our team rebuilt")
    target = voice.target_px()
    assert target > 0
    for _ in range(120):
        voice.tick(1 / 60)
    assert abs(controller.position_px - target) < 1.0


def test_click_jump_reanchors_and_resets_listener():
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    listener = FakeListener.instances[0]
    voice.jump_to_fraction(0.5)
    assert listener.resets == 1
    position = voice.matcher.position
    assert position > 0
    assert view.spoken_end == voice.matcher.words[position - 1].end


def test_restart_clears_highlight():
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    FakeListener.instances[0].say("good morning everyone")
    voice.restart()
    assert view.spoken_end == 0 and voice.matcher.position == 0


def test_engine_problem_is_reported_not_raised():
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses, engine_check=lambda: "sherpa-onnx is not installed")
    voice.start()
    assert not voice.listening
    assert statuses[-1] == (vf.ERROR, "sherpa-onnx is not installed")


def test_missing_model_downloads_then_listens(monkeypatch):
    view, controller = make_view()
    installed = []
    monkeypatch.setattr(vf, "is_installed", lambda spec: bool(installed))
    jobs = []
    monkeypatch.setattr(vf.Download, "start", lambda spec, p, d: jobs.append((p, d)))
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    assert statuses[-1] == (vf.DOWNLOADING, "0%")
    progress, done = jobs[0]
    progress(0.5)
    assert statuses[-1] == (vf.DOWNLOADING, "50%")
    installed.append(True)
    done(None)
    assert statuses[-1][0] == vf.LISTENING


def test_download_error_is_reported(monkeypatch):
    view, controller = make_view()
    monkeypatch.setattr(vf, "is_installed", lambda spec: False)
    monkeypatch.setattr(vf.Download, "start", lambda spec, p, d: d("network down"))
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    assert statuses[-1][0] == vf.ERROR and "network down" in statuses[-1][1]
    assert not voice.listening


def text_colors(view, width=600, height=300):
    """Colours of every glyph run actually drawn (walks the render tree)."""
    from gi.repository import Gsk
    snap = Gtk.Snapshot()
    view.render(snap, width, height)
    colors = []

    def walk(node):
        if isinstance(node, Gsk.TextNode):
            c = node.get_color()
            colors.append((round(c.red, 2), round(c.green, 2), round(c.blue, 2), round(c.alpha, 2)))
        elif isinstance(node, Gsk.ContainerNode):
            for i in range(node.get_n_children()):
                walk(node.get_child(i))
        elif hasattr(node, "get_child"):
            walk(node.get_child())

    walk(snap.to_node())
    return colors


def test_spoken_words_are_drawn_in_the_highlight_colour():
    view, _ = make_view()
    white = (1.0, 1.0, 1.0, 1.0)
    assert set(text_colors(view)) == {white}
    words = TEXT.split()
    upto = len(" ".join(words[:3]).encode())          # "Good morning everyone,"
    latest = (upto - len(words[2].encode()), upto)
    view.set_spoken(upto, latest)
    colors = set(text_colors(view))
    amber = (1.0, 0.79, 0.3)
    assert amber + (0.6,) in colors   # earlier spoken words, softened
    assert amber + (1.0,) in colors   # the word just said, full strength
    assert white in colors            # the rest still unread


# --- drop-down integration -----------------------------------------------------------------

@pytest.fixture
def dropdown(tmp_path):
    settings = SettingsStore(path=str(tmp_path / "s.ini"))
    d = DropdownWindow(settings)
    d.voice._listener_factory = FakeListener
    d.voice._engine_check = lambda: None
    d.voice._resolve = lambda m: ("pulsesrc", None)
    d.set_script(Script(TEXT))
    yield d
    d.destroy()


def test_mic_toggle_switches_to_voice_mode(dropdown):
    assert not dropdown.voice_mode
    assert dropdown.faster_button.get_visible()
    dropdown.mic_button.set_active(True)
    assert dropdown.voice_mode
    assert not dropdown.faster_button.get_visible()
    assert dropdown.wpm_label.get_text() == "Voice"
    assert dropdown.settings.get("scroll_mode") == "voice"
    assert SettingsStore(path=dropdown.settings.path).get("scroll_mode") == "voice"


def test_space_listens_instead_of_scrolling(dropdown):
    dropdown.mic_button.set_active(True)
    dropdown.toggle_playback()
    assert dropdown.voice.listening and not dropdown.controller.is_playing
    assert not dropdown.countdown_active
    assert dropdown.is_running
    assert dropdown.wpm_label.get_text() == "Listening"
    assert dropdown.play_button.get_icon_name() == "media-playback-pause-symbolic"
    dropdown.toggle_playback()
    assert not dropdown.voice.listening and not dropdown.is_running


def test_hiding_stops_listening(dropdown):
    dropdown.mic_button.set_active(True)
    dropdown.slide_down()
    dropdown.toggle_playback()
    assert FakeListener.instances[-1].listening
    dropdown.slide_up()
    pump_for(400)
    assert not dropdown.voice.listening
    assert not FakeListener.instances[-1].listening


def test_toggling_mic_while_scrolling_hands_over(dropdown):
    dropdown.settings.set("countdown_enabled", False)
    dropdown.toggle_playback()
    assert dropdown.controller.is_playing
    dropdown.mic_button.set_active(True)
    assert not dropdown.controller.is_playing and dropdown.voice.listening
    dropdown.mic_button.set_active(False)
    assert dropdown.controller.is_playing and not dropdown.voice.listening
    assert dropdown.prompt_view.spoken_end == 0


def test_voice_error_shows_status(dropdown):
    dropdown.voice._engine_check = lambda: "sherpa-onnx is not installed"
    dropdown.mic_button.set_active(True)
    dropdown.toggle_playback()
    assert dropdown.status_label.get_visible()
    assert "sherpa-onnx" in dropdown.status_label.get_text()
    assert dropdown.wpm_label.get_text() == "Mic off"


def test_settings_turn_voice_on(dropdown):
    dropdown.settings.set("scroll_mode", "voice")
    dropdown.apply_settings()
    assert dropdown.voice_mode


# --- microphone selection ------------------------------------------------------------------

def test_listener_uses_the_chosen_microphone():
    view, controller = make_view()
    voice = vf.VoiceFollow(view, controller, listener_factory=FakeListener, engine_check=lambda: None,
                           microphone="alsa_input.usb-brio",
                           source_resolver=lambda m: (f"pulsesrc device={m}" if m else "pulsesrc", None))
    voice.start()
    assert FakeListener.instances[0].source == "pulsesrc device=alsa_input.usb-brio"


def test_switching_microphone_while_listening_restarts_on_the_new_one():
    view, controller = make_view()
    voice = vf.VoiceFollow(view, controller, listener_factory=FakeListener, engine_check=lambda: None,
                           source_resolver=lambda m: (f"pulsesrc device={m}" if m else "pulsesrc", None))
    voice.start()
    listener = FakeListener.instances[0]
    assert listener.source == "pulsesrc"
    voice.set_microphone("alsa_input.usb-brio")
    assert listener.listening and listener.source == "pulsesrc device=alsa_input.usb-brio"
    assert voice.listening


def test_unplugged_microphone_falls_back_with_a_notice():
    view, controller = make_view()
    statuses = []
    voice = vf.VoiceFollow(view, controller, on_status=lambda s, d: statuses.append((s, d)),
                           listener_factory=FakeListener, engine_check=lambda: None,
                           microphone="alsa_input.gone",
                           source_resolver=lambda m: ("pulsesrc", "The selected microphone isn't connected"))
    voice.start()
    assert FakeListener.instances[0].source == "pulsesrc"
    assert statuses[-1] == (vf.LISTENING, "The selected microphone isn't connected")


def test_dropdown_shows_fallback_notice_and_follows_settings(dropdown):
    dropdown.voice._resolve = lambda m: ("pulsesrc", "The selected microphone isn't connected")
    dropdown.settings.set("microphone", "alsa_input.gone")
    dropdown.apply_settings()
    assert dropdown.voice.microphone == "alsa_input.gone"
    dropdown.mic_button.set_active(True)
    dropdown.toggle_playback()
    assert dropdown.status_label.get_visible()
    assert "isn't connected" in dropdown.status_label.get_text()


# --- language / model ----------------------------------------------------------------------

def test_model_switch_while_listening_uses_a_new_recognizer():
    from teleprompter.speech.model import CHINESE_SMALL, ENGLISH_20M
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    first = FakeListener.instances[-1]
    assert first.spec is ENGLISH_20M and first.language == "en"
    voice.set_model("zh")
    assert not first.listening
    second = FakeListener.instances[-1]
    assert second is not first and second.spec is CHINESE_SMALL and second.language == "zh"
    assert second.listening and voice.listening


def test_dropdown_follows_language_setting(dropdown):
    from teleprompter.speech.model import MULTILINGUAL
    dropdown.settings.set("voice_language", "it")
    dropdown.apply_settings()
    assert dropdown.voice.spec is MULTILINGUAL and dropdown.voice.language == "it"


# --- making sure it can hear you ---------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 0

    def __call__(self):
        return self.t


def dock_voice(statuses, levels=None):
    from teleprompter.speech.microphones import Choice, Microphone
    dock = Microphone("dock.iec958", "Logi Dock Digital Stereo (IEC958)", True)
    clock = Clock()
    view, controller = make_view()
    voice = make_voice(view, controller, statuses, clock=clock,
                       on_level=(levels.append if levels is not None else None),
                       source_resolver=lambda m: Choice("pulsesrc", dock, None))
    voice.start()
    return voice, clock, FakeListener.instances[-1]


def run_levels(clock, listener, level, seconds):
    for _ in range(int(seconds * 10)):
        clock.t += 100_000
        listener.on_level(level)


def test_listens_on_the_system_default_without_switching():
    statuses = []
    voice, clock, listener = dock_voice(statuses)
    assert listener.source == "pulsesrc"
    run_levels(clock, listener, 0.6, 5)
    assert voice.active_mic.name.startswith("Logi Dock")
    assert statuses[-1] == (vf.LISTENING, "")


def test_warns_when_the_mic_hears_nothing():
    statuses = []
    voice, clock, listener = dock_voice(statuses)
    run_levels(clock, listener, 0.0, 7)
    assert statuses[-1][1].startswith("Not hearing anything from Logi Dock")
    n = len(statuses)
    run_levels(clock, listener, 0.0, 7)
    assert len(statuses) == n  # warned once
    run_levels(clock, listener, 0.5, 1)   # sound again: may warn again later
    run_levels(clock, listener, 0.0, 7)
    assert len(statuses) == n + 1


def test_level_reaches_the_ui():
    levels = []
    voice, clock, listener = dock_voice([], levels)
    listener.on_level(0.42)
    assert levels == [0.42]


def test_diagnostics_log(tmp_path, monkeypatch):
    import logging
    records = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = Grab()
    vf.log.addHandler(handler)
    try:
        voice, clock, listener = dock_voice([])
        run_levels(clock, listener, 0.5, 0.2)
        voice.stop()
    finally:
        vf.log.removeHandler(handler)
    assert any(r.startswith("start: model=") and "Logi Dock" in r for r in records)
    assert any(r.startswith("first sound heard") for r in records)
    assert any(r.startswith("stop: loudest level 0.50") for r in records)


def test_hint_when_words_never_match_the_script():
    statuses = []
    view, controller = make_view()
    voice = make_voice(view, controller, statuses)
    voice.start()
    FakeListener.instances[-1].say("zwölf boxkämpfer jagen viktor quer über den großen sylter deich")
    assert statuses[-1] == (vf.LISTENING, vf.NOT_MATCHING)


def test_dropdown_shows_mic_meter_while_listening(dropdown):
    dropdown.mic_button.set_active(True)
    assert not dropdown.mic_indicator.get_visible()
    dropdown.toggle_playback()
    assert dropdown.mic_indicator.get_visible()
    FakeListener.instances[-1].on_level(0.7)
    assert dropdown.mic_level.get_value() == pytest.approx(0.7)
    dropdown.toggle_playback()
    assert not dropdown.mic_indicator.get_visible()


# --- hotwords ------------------------------------------------------------------------------------

def test_listener_gets_the_script_words_without_annotations():
    view, controller = make_view()
    voice = vf.VoiceFollow(view, controller, listener_factory=FakeListener, engine_check=lambda: None,
                           source_resolver=lambda m: ("pulsesrc", None))
    voice.set_script("Hello Kubernetes [pause for effect] fans [slide]")
    voice.start()
    assert FakeListener.instances[-1].hotwords == ["Hello", "Kubernetes", "fans"]


def test_new_script_gets_a_new_recognizer_with_its_words():
    view, controller = make_view()
    voice = vf.VoiceFollow(view, controller, listener_factory=FakeListener, engine_check=lambda: None,
                           source_resolver=lambda m: ("pulsesrc", None))
    voice.set_script("alpha beta")
    voice.start()
    first = FakeListener.instances[-1]
    voice.set_script("alpha beta")       # same words: keep the loaded model
    voice.start()
    assert FakeListener.instances[-1] is first
    voice.set_script("gamma delta")
    voice.start()
    assert FakeListener.instances[-1] is not first
    assert FakeListener.instances[-1].hotwords == ["gamma", "delta"]


# --- markdown scripts ---------------------------------------------------------------------------

MD_TEXT = ("# Opening\n**Good morning** everyone, [smile] and *thanks* for _joining_. "
           "Today [pause] I want to walk you through how our team rebuilt the pipeline. ") * 4


def make_md_view(text=MD_TEXT, width=600, height=300):
    controller = ScrollController()
    view = PromptView(Script(text), controller, font_size=30)
    view.render(Gtk.Snapshot(), width, height)
    return view, controller


def test_markdown_highlight_lands_on_display_words():
    view, controller = make_md_view()
    voice = make_voice(view, controller)
    voice.start()
    FakeListener.instances[0].say("opening good morning everyone and thanks for joining")
    shown = view.display.text.encode()
    said = shown[:view.spoken_end].decode().replace("\u00a0", " ")
    assert said == "Opening\nGood morning everyone,  smile  and thanks for joining."
    start, end = view._current
    assert shown[start:end].decode() == "joining."


def test_markdown_highlight_with_unicode_and_markup_inside_words():
    text = "Ça **marche** très [pause] _bien_, 中文 **字幕** ok"
    view, controller = make_md_view(text)
    voice = make_voice(view, controller)
    voice.start()
    FakeListener.instances[0].say("ça marche très bien 中 文 字 幕")
    shown = view.display.text.encode()
    start, end = view._current
    assert shown[start:end].decode() == "幕"
    assert shown[:view.spoken_end].decode().replace("\u00a0", " ") == "Ça marche très  pause  bien, 中文 字幕"


def test_markdown_spoken_words_drawn_in_highlight_colour():
    view, controller = make_md_view()
    voice = make_voice(view, controller)
    voice.start()
    FakeListener.instances[0].say("opening good morning everyone")
    colors = set(text_colors(view))
    amber = (1.0, 0.79, 0.3)
    assert amber + (0.6,) in colors and amber + (1.0,) in colors
    assert (1.0, 1.0, 1.0, 1.0) in colors


def test_markdown_click_jump_follows_from_display_line():
    view, controller = make_md_view()
    voice = make_voice(view, controller)
    voice.start()
    voice.jump_to_fraction(0.5)
    position = voice.matcher.position
    word = voice.matcher.words[position]
    line_byte = view.byte_at_fraction(0.5)
    assert word.end > line_byte
    assert view.display.text.encode()[word.start:word.end].decode().strip()


def test_section_jump_in_voice_mode_follows_from_the_heading(dropdown):
    text = "# One\n" + "alpha " * 60 + "\n## Second part\n" + "beta " * 60
    dropdown.set_script(Script(text, "talk.md"))
    dropdown.mic_button.set_active(True)
    dropdown.prompt_view.render(Gtk.Snapshot(), 700, 300)
    dropdown.sections_button.choose(1)
    words = dropdown.voice.matcher.words
    position = dropdown.voice.matcher.position
    shown = dropdown.prompt_view.display.text.encode()
    assert shown[words[position].start:words[position].end].decode() == "Second"


# --- audit: downloads, model switching, warnings ---------------------------------------------

def fake_downloads(monkeypatch, installed):
    """Download.start records jobs; is_installed consults `installed` (a set of spec ids)."""
    jobs = []
    monkeypatch.setattr(vf, "is_installed", lambda spec: spec.id in installed)
    monkeypatch.setattr(vf.Download, "start", lambda spec, p, d: jobs.append((spec, p, d)))
    return jobs


class RealisticListener(FakeListener):
    def start(self):
        if not self.listening:   # like Listener.start(): no second on_ready
            super().start()


def test_switching_model_during_a_download_ignores_the_old_download(monkeypatch):
    from teleprompter.speech.model import ENGLISH_20M, RUSSIAN_SMALL
    installed = {RUSSIAN_SMALL.id}
    jobs = fake_downloads(monkeypatch, installed)
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses, listener_factory=RealisticListener)
    voice.start()                                   # English: needs a download
    assert statuses[-1] == (vf.DOWNLOADING, "0%")
    voice.set_model("ru")                           # Russian is already here
    assert voice.state == vf.LISTENING and FakeListener.instances[-1].spec is RUSSIAN_SMALL
    spec, progress, done = jobs[0]
    assert spec is ENGLISH_20M
    progress(0.5)                                   # the English download carries on...
    assert voice.state == vf.LISTENING, statuses[-1]
    installed.add(ENGLISH_20M.id)
    done(None)                                      # ...and finishes
    assert voice.state == vf.LISTENING, statuses[-3:]   # not "Model 50%" / stuck "Starting…"
    assert len(FakeListener.instances) == 1 and voice.spec is RUSSIAN_SMALL


def test_switching_to_a_missing_model_while_listening_downloads_it(monkeypatch):
    from teleprompter.speech.model import CHINESE_SMALL
    jobs = fake_downloads(monkeypatch, {model.ENGLISH_20M.id})
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    first = FakeListener.instances[-1]
    voice.set_model("zh")
    assert not first.listening and voice.state == vf.DOWNLOADING and voice.listening
    assert jobs[-1][0] is CHINESE_SMALL


def test_same_model_keeps_the_loaded_recognizer():
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    first = FakeListener.instances[-1]
    voice.set_model("en", "")
    voice.set_model("en", model.ENGLISH_20M.id)
    voice.set_model("en", "no-such-model")        # falls back to the same recommended model
    assert FakeListener.instances == [first] and first.listening


def test_switching_model_while_paused_does_not_start_listening():
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.start()
    voice.stop()
    voice.set_model("ru")
    assert not voice.listening and len(FakeListener.instances) == 1
    voice.start()
    assert FakeListener.instances[-1].spec is model.RUSSIAN_SMALL


def test_pausing_during_a_download_stays_paused_when_it_finishes(monkeypatch):
    installed = set()
    jobs = fake_downloads(monkeypatch, installed)
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    voice.stop()
    _spec, _progress, done = jobs[0]
    installed.add(model.ENGLISH_20M.id)
    done(None)
    assert statuses[-1] == (vf.PAUSED, "") and not voice.listening
    assert FakeListener.instances == []


def test_listener_error_stops_listening_and_can_be_retried():
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    listener = FakeListener.instances[-1]
    listener.on_error("Microphone error: device busy")
    assert statuses[-1] == (vf.ERROR, "Microphone error: device busy") and not voice.listening
    voice.start()
    assert voice.state == vf.LISTENING and voice.listening


def test_microphone_change_while_paused_is_used_next_time():
    view, controller = make_view()
    voice = make_voice(view, controller,
                       source_resolver=lambda m: (f"pulsesrc device={m}" if m else "pulsesrc", None))
    voice.set_microphone("brio")
    assert FakeListener.instances == []          # nothing opened
    voice.start()
    assert FakeListener.instances[-1].source == "pulsesrc device=brio"
    listener = FakeListener.instances[-1]
    listener.source = "untouched"
    voice.set_microphone("brio")                 # unchanged: no restart
    assert listener.source == "untouched"


def test_new_script_while_listening_pauses_and_clears_highlight():
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    FakeListener.instances[-1].say("good morning everyone")
    assert view.spoken_end > 0
    voice.set_script("something else entirely")
    assert not voice.listening and view.spoken_end == 0
    assert statuses[-1][0] == vf.PAUSED and voice.matcher.position == 0


def test_disable_turns_everything_off():
    view, controller = make_view()
    statuses = []
    voice = make_voice(view, controller, statuses)
    voice.start()
    FakeListener.instances[-1].say("good morning")
    voice.disable()
    assert statuses[-1] == (vf.OFF, "") and view.spoken_end == 0 and not voice.listening
    voice.toggle()
    assert voice.listening
    voice.toggle()
    assert not voice.listening


def test_target_follows_the_next_word_and_stops_at_the_end():
    view, controller = make_view()
    voice = make_voice(view, controller)
    assert voice.target_px() == 0.0
    voice.matcher.jump_to(len(voice.matcher.words))       # finished
    last = voice.matcher.words[-1]
    assert voice.target_px() == view.line_top_px(last.start)
    empty = make_voice(*make_view())
    empty.set_script("[pause]")
    assert empty.target_px() is None and empty.tick(0.1) is False


def test_silence_warning_waits_for_the_full_interval_and_uses_a_generic_name():
    statuses = []
    clock = Clock()
    view, controller = make_view()
    voice = make_voice(view, controller, statuses, clock=clock)
    voice.start()
    listener = FakeListener.instances[-1]
    run_levels(clock, listener, vf.SILENT_LEVEL - 0.01, vf.SILENCE_WARN_US / 1e6 - 0.5)
    assert statuses[-1] == (vf.LISTENING, "")             # not yet
    run_levels(clock, listener, vf.SILENT_LEVEL - 0.01, 1)
    assert statuses[-1][1] == vf.HEARD_NOTHING.format(mic="the microphone")


def test_quiet_but_audible_input_counts_as_sound():
    statuses = []
    voice, clock, listener = dock_voice(statuses)
    run_levels(clock, listener, vf.SILENT_LEVEL, 10)
    assert statuses[-1] == (vf.LISTENING, "")


def test_no_silence_warning_while_paused():
    statuses = []
    voice, clock, listener = dock_voice(statuses)
    voice.stop()
    run_levels(clock, listener, 0.0, 10)
    assert statuses[-1][0] == vf.PAUSED


def test_silence_clock_restarts_with_each_start():
    statuses = []
    voice, clock, listener = dock_voice(statuses)
    voice.stop()
    clock.t += 60_000_000            # a minute paused
    voice.start()
    run_levels(clock, listener, 0.0, 1)
    assert statuses[-1] == (vf.LISTENING, "")


def test_mismatch_hint_needs_enough_words_and_comes_once():
    statuses = []
    view, controller = make_view()
    voice = make_voice(view, controller, statuses)
    voice.start()
    listener = FakeListener.instances[-1]
    listener.say("zwölf boxkämpfer jagen viktor quer über den")   # seven words
    assert statuses[-1] == (vf.LISTENING, "")
    listener.say("zwölf boxkämpfer jagen viktor quer über den großen sylter deich")
    assert statuses[-1] == (vf.LISTENING, vf.NOT_MATCHING)
    n = len(statuses)
    listener.say("zwölf boxkämpfer jagen viktor quer über den großen sylter deich")
    assert len(statuses) == n                                     # once per session
    voice.stop()
    voice.start()                                                  # new session: may hint again
    FakeListener.instances[-1].say("zwölf boxkämpfer jagen viktor quer über den großen sylter deich")
    assert statuses[-1] == (vf.LISTENING, vf.NOT_MATCHING)


def test_no_mismatch_hint_when_a_long_utterance_matches():
    statuses = []
    view, controller = make_view()
    voice = make_voice(view, controller, statuses)
    voice.start()
    listener = FakeListener.instances[-1]
    listener.say("good morning everyone and thanks for joining today I want to walk you through")
    assert voice.matcher.position == 14
    assert all(d != vf.NOT_MATCHING for _s, d in statuses)


def test_hotwords_leave_out_long_notes_that_span_words():
    view, controller = make_view()
    voice = make_voice(view, controller)
    voice.set_script("Meet Prynne [look up at camera two now] and Hester [smile]")
    voice.start()
    assert FakeListener.instances[-1].hotwords == ["Meet", "Prynne", "and", "Hester"]
