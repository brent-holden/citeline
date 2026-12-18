"""PromptSession (playback, modes, timing) and VoiceActivity, without GTK widgets."""

import pytest

from teleprompter import session as s
from teleprompter.script import Script
from teleprompter.scroll_controller import ScrollController
from teleprompter.settings import SettingsStore
from tests.loop import pump_until

WORDS = 120
TEXT = " ".join(f"word{i}" for i in range(WORDS))


class Clock:
    def __init__(self):
        self.now = 1_000_000

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += int(seconds * 1e6)


class FakeView:
    def __init__(self):
        self.script = None
        self.draws = 0

    def queue_draw(self):
        self.draws += 1


class FakeMatcher:
    def __init__(self):
        self.position = 0
        self.words = []


class FakeVoice:
    def __init__(self, view, controller, on_status, language, model_id, microphone, on_level):
        self.on_status, self.on_level = on_status, on_level
        self.microphone, self.language, self.model_id = microphone, language, model_id
        self.listening = False
        self.state = "off"
        self.matcher = FakeMatcher()
        self.fail = None
        self.calls = []
        self.ticks = 0

    def set_script(self, text):
        self.matcher.words = text.split()
        self.matcher.position = 0

    def start(self):
        self.calls.append("start")
        if self.fail:
            self.state = "error"
            self.on_status("error", self.fail)
            return
        self.listening = True
        self.state = "listening"

    def stop(self):
        self.calls.append("stop")
        self.listening = False

    def disable(self):
        self.calls.append("disable")
        self.listening = False
        self.state = "off"

    def _set(self, state, detail=""):
        self.state = state

    def restart(self):
        self.calls.append("restart")
        self.matcher.position = 0

    def jump_to_fraction(self, f):
        self.calls.append(("jump", f))

    def set_microphone(self, mic):
        self.microphone = mic

    def set_model(self, language, model_id):
        self.language, self.model_id = language, model_id

    def tick(self, dt):
        self.ticks += 1
        return True


class FakeActivity:
    def __init__(self, on_level=None, on_error=None):
        self.on_level, self.on_error = on_level, on_error
        self.running = False
        self.speaking = False
        self.mic = None

    def start(self, mic):
        self.running, self.mic = True, mic

    def stop(self):
        self.running = False


@pytest.fixture
def settings(tmp_path):
    st = SettingsStore(path=str(tmp_path / "s.ini"))
    st.set("countdown_enabled", False)
    return st


def make(settings, clock=None):
    controller = ScrollController(wpm=120)
    controller.set_total_height(1200)
    session = s.PromptSession(settings, FakeView(), controller, voice_factory=FakeVoice,
                              activity_factory=FakeActivity, clock=clock or Clock())
    session.set_script(Script(TEXT))
    return session


# --- format_duration ------------------------------------------------------------------------

@pytest.mark.parametrize("seconds,text", [
    (0, "0:00"), (5.4, "0:05"), (59.6, "1:00"), (61, "1:01"), (3599, "59:59"),
    (3600, "1:00:00"), (3725, "1:02:05"), (-3, "0:00"),
])
def test_format_duration(seconds, text):
    assert s.format_duration(seconds) == text


# --- speed mode ---------------------------------------------------------------------------------

def test_defaults_to_speed_mode(settings):
    session = make(settings)
    assert session.mode == s.SPEED
    assert not session.is_running


def test_unknown_saved_mode_falls_back_to_speed(settings):
    settings.set("scroll_mode", "bogus")
    assert make(settings).mode == s.SPEED


def test_play_scrolls_and_pause_stops(settings):
    session = make(settings)
    changes = []
    session.on_changed = lambda: changes.append(1)
    session.play()
    assert session.is_running and session.controller.is_playing
    assert session.tick(1.0)                      # 120 words at 120 wpm over 1200 px: 20 px/s
    assert session.controller.position_px == pytest.approx(20)
    session.pause()
    assert not session.is_running and not session.controller.is_playing
    assert not session.tick(1.0)
    assert changes


def test_toggle(settings):
    session = make(settings)
    session.toggle()
    assert session.is_running
    session.toggle()
    assert not session.is_running


def test_countdown_runs_before_scrolling(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    digits = []
    session.on_countdown = digits.append
    session.play()
    assert session.countdown_active and session.is_running
    assert not session.controller.is_playing
    assert pump_until(lambda: not session.countdown_active, timeout_ms=5000)
    assert session.controller.is_playing
    assert digits[0] == 3 and digits[-1] is None
    assert set(digits[:-1]) <= {1, 2, 3}


def test_countdown_only_at_the_top(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.jump_to_fraction(0.5)
    session.play()
    assert not session.countdown_active and session.controller.is_playing


def test_pause_cancels_the_countdown(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    digits = []
    session.on_countdown = digits.append
    session.play()
    session.pause()
    assert not session.countdown_active and not session.is_running
    assert digits[-1] is None


def test_change_speed_reports_and_set_speed_does_not(settings):
    session = make(settings)
    reported = []
    session.on_speed_changed = reported.append
    session.change_speed(+20)
    assert session.wpm == 140 and reported == [140]
    session.set_speed(90)
    assert session.wpm == 90 and reported == [140]


def test_restart_and_jump(settings):
    session = make(settings)
    session.jump_to_fraction(0.5)
    assert session.controller.progress_fraction == pytest.approx(0.5)
    session.restart()
    assert session.controller.progress_fraction == 0
    assert "restart" in session.voice.calls


def test_set_script_pauses_and_rewinds(settings):
    session = make(settings)
    session.play()
    session.jump_to_fraction(0.3)
    session.set_script(Script("one two three"))
    assert not session.is_running
    assert session.controller.progress_fraction == 0
    assert session.controller.word_count == 3
    assert session.view.script.text == "one two three"
    assert session.voice.matcher.words == ["one", "two", "three"]


# --- activated mode -------------------------------------------------------------------------------

def test_activated_mode_scrolls_only_while_talking(settings):
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    session.play()
    assert session.activity.running
    assert session.activity.mic == settings.get("microphone")
    assert not session.tick(1.0)                # silent: stays put
    assert session.controller.position_px == 0
    session.activity.speaking = True
    assert session.tick(1.0)
    assert session.controller.position_px == pytest.approx(20)
    session.pause()
    assert not session.activity.running


def test_activity_error_is_reported(settings):
    session = make(settings)
    statuses = []
    session.on_voice_status = lambda state, text: statuses.append((state, text))
    session.set_mode(s.ACTIVATED)
    session.play()
    session.activity.on_error("device busy")
    assert session.activity_error == "device busy"
    assert statuses[-1][0] == "error" and "device busy" in statuses[-1][1]


# --- voice mode ---------------------------------------------------------------------------------------

def test_voice_mode_listens_instead_of_scrolling(settings):
    settings.set("countdown_enabled", True)  # never counts down in voice mode
    session = make(settings)
    session.set_mode(s.VOICE)
    assert session.voice.state == "paused"
    session.play()
    assert session.voice.listening and session.is_running
    assert not session.countdown_active and not session.controller.is_playing
    assert session.tick(0.1) and session.voice.ticks == 1
    session.pause()
    assert not session.voice.listening and not session.is_running


def test_voice_start_failure_is_not_running(settings):
    session = make(settings)
    session.set_mode(s.VOICE)
    session.voice.fail = "sherpa-onnx is not installed"
    statuses = []
    session.on_voice_status = lambda state, text: statuses.append(state)
    session.play()
    assert not session.is_running
    assert statuses == ["error"]


def test_switching_mode_while_running_hands_over(settings):
    session = make(settings)
    session.play()
    session.set_mode(s.VOICE)
    assert session.is_running and session.voice.listening
    assert not session.controller.is_playing
    session.set_mode(s.SPEED)
    assert session.is_running and session.controller.is_playing
    assert "disable" in session.voice.calls and not session.voice.listening


def test_set_mode_saves_unless_asked_not_to(settings):
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    assert SettingsStore(path=settings.path).get("scroll_mode") == s.ACTIVATED
    session.set_mode(s.VOICE, save=False)
    assert settings.get("scroll_mode") == s.ACTIVATED


def test_set_mode_ignores_unknown(settings):
    session = make(settings)
    session.set_mode("warp")
    assert session.mode == s.SPEED


def test_toggle_voice_returns_to_the_previous_timed_mode(settings):
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    assert session.toggle_voice() == s.VOICE
    assert session.toggle_voice() == s.ACTIVATED
    session.set_mode(s.SPEED)
    session.toggle_voice()
    assert session.toggle_voice() == s.SPEED


def test_starting_in_voice_mode_toggles_back_to_speed(settings):
    settings.set("scroll_mode", s.VOICE)
    session = make(settings)
    assert session.mode == s.VOICE
    assert session.toggle_voice() == s.SPEED


def test_apply_settings_updates_voice_and_mode(settings):
    session = make(settings)
    settings.set("microphone", "alsa_input.usb-dock")
    settings.set("voice_language", "de")
    settings.set("voice_model", "kroko-de")
    settings.set("scroll_mode", s.VOICE)
    session.apply_settings()
    assert session.voice.microphone == "alsa_input.usb-dock"
    assert (session.voice.language, session.voice.model_id) == ("de", "kroko-de")
    assert session.mode == s.VOICE


def test_voice_jump_moves_the_matcher(settings):
    session = make(settings)
    session.set_mode(s.VOICE)
    session.jump_to_fraction(0.25)
    assert ("jump", 0.25) in session.voice.calls


def test_level_is_forwarded(settings):
    session = make(settings)
    levels = []
    session.on_level = levels.append
    session.voice.on_level(0.4)
    session.activity.on_level(0.2)
    assert levels == [0.4, 0.2]


# --- timing ---------------------------------------------------------------------------------------

def test_time_left_at_fixed_speed(settings):
    session = make(settings)          # 120 words at 120 wpm
    assert session.seconds_left() == pytest.approx(60)
    assert session.time_text() == "1:00 left"
    session.jump_to_fraction(0.5)
    assert session.seconds_left() == pytest.approx(30)


def test_no_time_without_words(settings):
    session = make(settings)
    session.set_script(Script(""))
    assert session.seconds_left() is None
    assert session.time_text() == ""


def test_elapsed_counts_only_while_running(settings):
    session = make(settings)
    session.tick(5)
    assert session.elapsed_seconds == 0
    session.play()
    session.tick(2)
    session.tick(1.5)
    assert session.elapsed_seconds == pytest.approx(3.5)
    session.restart()
    assert session.elapsed_seconds == 0


def test_pace_uses_words_actually_read_in_voice_mode(settings):
    clock = Clock()
    session = make(settings, clock)
    session.set_mode(s.VOICE)
    session.play()
    assert session.pace_wpm() is None
    session.tick(0.1)
    for _ in range(10):                # 10 s, 3 words per second -> 180 wpm
        clock.advance(1)
        session.voice.matcher.position += 3
        session.tick(1)
    assert session.pace_wpm() == pytest.approx(180)
    left = (WORDS - 30) * 60 / 180
    assert session.seconds_left() == pytest.approx(left)
    assert session.time_text() == f"{s.format_duration(left)} left · 180 wpm"


def test_pace_needs_five_seconds(settings):
    clock = Clock()
    session = make(settings, clock)
    session.set_mode(s.VOICE)
    session.play()
    session.tick(0.1)
    clock.advance(3)
    session.voice.matcher.position = 10
    session.tick(3)
    assert session.pace_wpm() is None
    assert session.seconds_left() == pytest.approx((WORDS - 10) * 60 / 120)  # falls back to wpm


def test_pace_window_keeps_recent_samples(settings):
    clock = Clock()
    session = make(settings, clock)
    session.set_mode(s.VOICE)
    session.play()
    for second in range(100):          # 1 word/s for 60 s, then 2 words/s
        clock.advance(1)
        session.voice.matcher.position += 1 if second < 60 else 2
        session.tick(1)
    assert len(session._pace) <= 32    # only the last 30 s are kept
    assert session.pace_wpm() == pytest.approx(120)


def test_speed_mode_shows_no_pace(settings):
    session = make(settings)
    session.play()
    for _ in range(10):
        session._clock.advance(1)
        session.tick(1)
    assert session.pace_wpm() is not None
    assert "wpm" not in session.time_text()


# --- VoiceActivity ------------------------------------------------------------------------------------

class FakeMeter:
    def __init__(self, mic, on_level, on_error):
        self.mic, self.on_level, self.on_error = mic, on_level, on_error
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


def test_voice_activity_detects_speech_with_hold():
    clock = Clock()
    meters = []
    levels = []
    activity = s.VoiceActivity(on_level=levels.append,
                               meter_factory=lambda *a: meters.append(FakeMeter(*a)) or meters[-1],
                               clock=clock)
    activity.start("alsa_input.dock")
    assert activity.running and meters[0].started and meters[0].mic == "alsa_input.dock"
    assert not activity.speaking
    meters[0].on_level(0.1)                     # room noise
    assert not activity.speaking
    meters[0].on_level(0.5)                     # talking
    assert activity.speaking
    clock.advance(0.5)
    assert activity.speaking                    # short gap between words
    clock.advance(0.5)
    assert not activity.speaking
    assert levels == [0.1, 0.5]
    activity.start("other")                     # already running: no second meter
    assert len(meters) == 1
    activity.stop()
    assert meters[0].stopped and not activity.running and not activity.speaking


def test_voice_activity_meter_error_stops_and_reports():
    errors = []
    meters = []
    activity = s.VoiceActivity(on_error=errors.append,
                               meter_factory=lambda *a: meters.append(FakeMeter(*a)) or meters[-1])
    activity.start("")
    meters[0].on_error("device unplugged")
    assert errors == ["device unplugged"] and not activity.running


def test_voice_activity_without_gstreamer():
    errors = []

    def factory(*_):
        raise ImportError("")

    activity = s.VoiceActivity(on_error=errors.append, meter_factory=factory)
    activity.start("")
    assert not activity.running
    assert errors == ["GStreamer is not installed"]
