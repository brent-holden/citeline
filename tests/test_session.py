"""PromptSession (playback, modes, timing) and VoiceActivity, without GTK widgets."""

import pytest

from citeline import session as s
from citeline.script import Script
from citeline.scroll_controller import ScrollController
from citeline.settings import SettingsStore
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
    assert pump_until(lambda: not session.countdown_active, timeout_ms=10000)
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


# --- audit: interactions and edge cases ------------------------------------------------------------

def test_time_left_in_activated_mode_uses_pace_once_known(settings):
    clock = Clock()
    session = make(settings, clock)        # 120 words over 1200 px, 120 wpm
    session.set_mode(s.ACTIVATED)
    assert session.time_text() == "1:00 left"    # no pace yet: the set speed
    session.play()
    session.activity.speaking = True
    session.tick(0)
    for _ in range(10):                    # 10 s of talking at 120 wpm -> 20 words
        clock.advance(1)
        session.tick(1)
    assert session.pace_wpm() == pytest.approx(120)
    assert session.words_read() == 20
    assert session.time_text() == "0:50 left · 120 wpm"


def test_activated_pace_counts_the_silences(settings):
    clock = Clock()
    session = make(settings, clock)
    session.set_mode(s.ACTIVATED)
    session.play()
    session.tick(0)
    for second in range(10):               # talking only every other second
        clock.advance(1)
        session.activity.speaking = second % 2 == 0
        session.tick(1)
    assert session.pace_wpm() == pytest.approx(60)    # half the set speed
    assert session.seconds_left() == pytest.approx((WORDS - 10) * 60 / 60)


def test_time_left_in_voice_mode_counts_matcher_words(settings):
    session = make(settings)
    session.set_mode(s.VOICE)
    session.voice.matcher.position = 60    # half way through the script, by voice
    assert session.words_read() == 60
    assert session.time_text() == "0:30 left"  # at the set speed until a pace is known


def test_voice_mode_without_script_words_has_no_time(settings):
    session = make(settings)
    session.set_mode(s.VOICE)
    session.set_script(Script(""))
    assert session.seconds_left() is None and session.time_text() == ""


def test_time_left_follows_speed_changes(settings):
    session = make(settings)
    session.set_speed(240)
    assert session.time_text() == "0:30 left"
    session.change_speed(+1000)             # clamped
    assert session.wpm == 400


def test_speed_change_while_running_changes_the_scroll_rate(settings):
    session = make(settings)
    session.play()
    session.tick(1.0)
    assert session.controller.position_px == pytest.approx(20)
    session.set_speed(240)
    assert session.is_running
    session.tick(1.0)
    assert session.controller.position_px == pytest.approx(60)


def test_switching_mode_during_the_countdown_cancels_it_and_starts(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    digits = []
    session.on_countdown = digits.append
    session.play()
    assert session.countdown_active and not session.activity.running
    session.set_mode(s.ACTIVATED)
    assert not session.countdown_active and digits[-1] is None
    assert session.is_running and session.activity.running
    assert session.controller.is_playing
    # the cancelled countdown never fires later
    from tests.loop import pump_for
    pump_for(3300)
    assert digits.count(None) == 1


def test_switching_to_voice_during_the_countdown_listens(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.play()
    session.set_mode(s.VOICE)
    assert not session.countdown_active
    assert session.voice.listening and session.is_running
    assert not session.controller.is_playing


def test_activated_mode_opens_the_mic_only_after_the_countdown(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    session.play()
    assert session.countdown_active and not session.activity.running
    assert pump_until(lambda: not session.countdown_active, timeout_ms=10000)
    assert session.activity.running and session.is_running


def test_countdown_finishing_reports_running_when_it_hides(settings):
    """Views decide whether to tuck their controls away when the countdown hides."""
    settings.set("countdown_enabled", True)
    session = make(settings)
    seen = []
    session.on_countdown = lambda digit: digit is None and seen.append(session.is_running)
    session.play()
    assert pump_until(lambda: not session.countdown_active, timeout_ms=10000)
    assert seen == [True]


def test_cancelling_the_countdown_reports_not_running_when_it_hides(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    seen = []
    session.on_countdown = lambda digit: digit is None and seen.append(session.is_running)
    session.play()
    session.pause()
    assert seen == [False]


def test_set_script_during_the_countdown_cancels_it(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.play()
    session.set_script(Script("a b c"))
    assert not session.countdown_active and not session.is_running
    from tests.loop import pump_for
    pump_for(3300)
    assert not session.controller.is_playing


def test_set_script_while_listening_stops_the_mic(settings):
    session = make(settings)
    session.set_mode(s.VOICE)
    session.play()
    assert session.voice.listening
    session.set_script(Script("new words here"))
    assert not session.voice.listening and not session.is_running
    assert session.voice.matcher.words == ["new", "words", "here"]
    assert session.mode == s.VOICE


def test_set_script_resets_timing(settings):
    clock = Clock()
    session = make(settings, clock)
    session.play()
    for _ in range(6):
        clock.advance(1)
        session.tick(1)
    assert session.elapsed_seconds > 0 and session.pace_wpm() is not None
    session.set_script(Script(TEXT))
    assert session.elapsed_seconds == 0 and session.pace_wpm() is None


def test_set_script_in_activated_mode_closes_the_mic(settings):
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    session.play()
    session.set_script(Script("a b"))
    assert not session.activity.running and not session.is_running


def test_apply_settings_switches_mode_while_running_without_saving(settings):
    session = make(settings)
    session.play()
    settings.set("scroll_mode", s.ACTIVATED)   # Settings dialog, written to the store
    session.apply_settings()
    assert session.mode == s.ACTIVATED
    assert session.is_running and session.activity.running
    assert SettingsStore(path=settings.path).get("scroll_mode") == s.SPEED  # not re-saved here


def test_apply_settings_ignores_an_unknown_mode(settings):
    session = make(settings)
    settings.set("scroll_mode", "warp")
    session.apply_settings()
    assert session.mode == s.SPEED


def test_apply_settings_keeps_paused_when_paused(settings):
    session = make(settings)
    settings.set("scroll_mode", s.VOICE)
    session.apply_settings()
    assert not session.is_running and "start" not in session.voice.calls
    assert session.voice.state == "paused"


def test_switching_mode_while_paused_stays_paused(settings):
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    assert not session.is_running and not session.activity.running
    session.set_mode(s.VOICE)
    assert not session.is_running and not session.voice.listening


def test_leaving_activated_mode_closes_the_mic(settings):
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    session.play()
    session.set_mode(s.SPEED)
    assert not session.activity.running
    assert session.is_running and session.controller.is_playing


def test_switching_mode_keeps_the_position(settings):
    session = make(settings)
    session.jump_to_fraction(0.4)
    session.set_mode(s.ACTIVATED)
    session.set_mode(s.SPEED)
    assert session.controller.progress_fraction == pytest.approx(0.4)


def test_switching_mode_forgets_the_pace(settings):
    clock = Clock()
    session = make(settings, clock)
    session.play()
    for _ in range(6):
        clock.advance(1)
        session.tick(1)
    assert session.pace_wpm() is not None
    session.set_mode(s.ACTIVATED)
    assert session.pace_wpm() is None


def test_voice_error_while_listening_stops_running(settings):
    session = make(settings)
    session.set_mode(s.VOICE)
    session.play()
    session.voice.on_status("error", "microphone unplugged")
    assert not session.is_running


def test_voice_status_in_another_mode_does_not_stop_running(settings):
    session = make(settings)
    session.play()
    session.voice.on_status("error", "stale callback")
    assert session.is_running


def test_activity_error_stops_running_and_updates_views(settings):
    """Regression: a mic that fails in "While I talk" left the session "running".

    It could never scroll, yet the play button showed pause and the mic meter
    stayed up (nothing told the views it had changed).
    """
    session = make(settings)
    session.set_mode(s.ACTIVATED)
    session.play()
    changes = []
    session.on_changed = lambda: changes.append(session.is_running)
    session.activity.running = False
    session.activity.on_error("device unplugged")
    assert not session.is_running and not session.controller.is_playing
    assert changes and changes[-1] is False
    session.play()                          # pressing play retries the mic
    assert session.is_running and session.activity.running
    assert session.activity_error is None


def test_activity_that_fails_to_open_is_not_running(settings):
    class Broken(FakeActivity):
        def start(self, mic):
            self.on_error("GStreamer is not installed")

    controller = ScrollController(wpm=120)
    controller.set_total_height(1200)
    session = s.PromptSession(settings, FakeView(), controller, voice_factory=FakeVoice,
                              activity_factory=Broken, clock=Clock())
    session.set_script(Script(TEXT))
    session.set_mode(s.ACTIVATED)
    session.play()
    assert not session.is_running
    assert session.activity_error == "GStreamer is not installed"


def test_play_twice_is_harmless(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    digits = []
    session.on_countdown = digits.append
    session.play()
    session.play()
    assert digits == [3]
    session.pause()


def test_restart_while_running_keeps_running(settings):
    session = make(settings)
    session.play()
    session.tick(2)
    session.restart()
    assert session.controller.progress_fraction == 0 and session.is_running
    session.tick(1)
    assert session.controller.position_px == pytest.approx(20)


def test_restart_does_not_repeat_the_countdown_while_running(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.jump_to_fraction(0.5)
    session.play()                       # mid-script: no countdown
    session.restart()
    assert not session.countdown_active and session.controller.is_playing


def test_jump_in_speed_mode_leaves_the_voice_matcher_alone(settings):
    session = make(settings)
    session.jump_to_fraction(0.25)
    assert not any(isinstance(c, tuple) for c in session.voice.calls)
    assert session.view.draws > 0


def test_sections_and_stepping_without_headings(settings):
    session = make(settings)
    session.view.sections = []
    assert session.sections == []
    assert session.step_section(+1) is False
    assert session.step_section(-1) is False


class SectionView(FakeView):
    """Three headings at 0.0, 0.4 and 0.8 of the script."""

    sections = ["A", "B", "C"]
    fractions = [0.1, 0.4, 0.8]

    def section_fraction(self, index):
        return self.fractions[index]

    def section_at(self, fraction, direction):
        if direction > 0:
            ahead = [i for i, f in enumerate(self.fractions) if f > fraction + 1e-9]
            return ahead[0] if ahead else None
        behind = [i for i, f in enumerate(self.fractions) if f < fraction - 1e-9]
        return behind[-1] if behind else None


def make_sectioned(settings):
    controller = ScrollController(wpm=120)
    controller.set_total_height(1000)
    session = s.PromptSession(settings, SectionView(), controller, voice_factory=FakeVoice,
                              activity_factory=FakeActivity, clock=Clock())
    session.set_script(Script(TEXT))
    return session


def test_step_section_forward_back_and_to_the_top(settings):
    session = make_sectioned(settings)
    assert session.sections == ["A", "B", "C"]
    assert session.step_section(+1)
    assert session.controller.progress_fraction == pytest.approx(0.1)
    assert session.step_section(+1) and session.step_section(+1)
    assert session.controller.progress_fraction == pytest.approx(0.8)
    assert session.step_section(+1) is False             # no further section
    session.jump_to_fraction(0.05)                       # before the first heading
    assert session.step_section(-1)
    assert session.controller.progress_fraction == 0.0   # back to the top
    assert session.step_section(-1) is False             # already there


def test_jump_to_section_ignores_bad_indices(settings):
    session = make_sectioned(settings)
    session.jump_to_section(5)
    session.jump_to_section(-1)
    assert session.controller.progress_fraction == 0.0
    session.jump_to_section(2)
    assert session.controller.progress_fraction == pytest.approx(0.8)


def test_jumping_to_a_section_while_running_keeps_running(settings):
    session = make_sectioned(settings)
    session.play()
    session.jump_to_section(1)
    assert session.is_running and session.controller.is_playing


def test_sections_empty_before_a_script(settings):
    controller = ScrollController(wpm=120)
    session = s.PromptSession(settings, SectionView(), controller, voice_factory=FakeVoice,
                              activity_factory=FakeActivity, clock=Clock())
    assert session.sections == []


def test_session_reads_voice_settings_at_creation(settings):
    settings.set("microphone", "alsa_input.dock")
    settings.set("voice_language", "fr")
    settings.set("voice_model", "kroko-fr")
    session = make(settings)
    assert session.voice.microphone == "alsa_input.dock"
    assert (session.voice.language, session.voice.model_id) == ("fr", "kroko-fr")


def test_activated_mode_listens_on_the_chosen_microphone(settings):
    session = make(settings)
    settings.set("microphone", "alsa_input.usb-yeti")
    session.set_mode(s.ACTIVATED)
    session.play()
    assert session.activity.mic == "alsa_input.usb-yeti"


def test_elapsed_and_pace_do_not_advance_during_the_countdown(settings):
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.play()
    session.tick(1.0)
    assert session.elapsed_seconds == 0 and session.controller.position_px == 0
    session.pause()


def test_voice_activity_restart_forgets_old_speech():
    clock = Clock()
    meters = []
    activity = s.VoiceActivity(meter_factory=lambda *a: meters.append(FakeMeter(*a)) or meters[-1],
                               clock=clock)
    activity.start("")
    meters[0].on_level(0.9)
    assert activity.speaking
    activity.stop()
    activity.start("")
    assert not activity.speaking            # talking before the restart doesn't count
    assert len(meters) == 2


def test_voice_activity_level_at_threshold_counts_as_speech():
    meters = []
    activity = s.VoiceActivity(meter_factory=lambda *a: meters.append(FakeMeter(*a)) or meters[-1],
                               clock=Clock())
    activity.start("")
    meters[0].on_level(s.SPEAKING_LEVEL)
    assert activity.speaking


def test_voice_activity_bad_device_reports_the_message():
    errors = []

    def factory(*_):
        raise ValueError("no such source")

    activity = s.VoiceActivity(on_error=errors.append, meter_factory=factory)
    activity.start("alsa_input.gone")
    assert not activity.running and errors == ["no such source"]


def test_voice_activity_stop_when_not_running_is_harmless():
    activity = s.VoiceActivity(meter_factory=lambda *a: FakeMeter(*a))
    activity.stop()
    assert not activity.running and not activity.speaking


def test_countdown_follows_the_clock_not_the_tick_count(settings, monkeypatch):
    """Late timer ticks (a busy machine) mustn't stretch the 3-2-1 beyond 3 s."""
    from citeline import session as module
    clock = {"us": 1_000_000}
    monkeypatch.setattr(module.GLib, "get_monotonic_time", lambda: clock["us"])
    settings.set("countdown_enabled", True)
    session = make(settings)
    session.play()
    assert session.countdown_active
    GLib_source = session._countdown_source
    clock["us"] += 2_000_000          # one tick arriving 2 s late
    assert session._on_countdown_tick() is True and session.countdown_active
    clock["us"] += 1_100_000          # the next, past 3 s in total
    assert session._on_countdown_tick() is False
    assert not session.countdown_active and session.controller.is_playing
    from gi.repository import GLib
    GLib.source_remove(GLib_source)  # the real timer is still scheduled
