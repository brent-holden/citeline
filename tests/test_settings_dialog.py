import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import Gtk  # noqa: E402

from teleprompter.settings import SettingsStore  # noqa: E402
from teleprompter.settings_dialog import SettingsDialog  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.window import MainWindow  # noqa: E402


def make_dialog(tmp_path):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    return SettingsDialog(store), store


def test_dialog_writes_settings(tmp_path):
    d, store = make_dialog(tmp_path)
    d.font_size_spin.set_value(96)
    assert store.get("font_size") == 96


def test_line_spacing_updates_store(tmp_path):
    d, store = make_dialog(tmp_path)
    d.line_spacing_spin.set_value(2.0)
    assert store.get("line_spacing") == pytest.approx(2.0)


def test_countdown_switch_updates_store(tmp_path):
    d, store = make_dialog(tmp_path)
    assert store.get("countdown_enabled") is True  # default
    d.countdown_switch.set_active(False)
    assert store.get("countdown_enabled") is False


def test_wpm_spin_updates_store(tmp_path):
    d, store = make_dialog(tmp_path)
    d.default_wpm_spin.set_value(220)
    assert store.get("default_wpm") == 220


def test_settings_changes_apply_to_live_view(tmp_path):
    w = MainWindow(
        script=Script("one two three"),
        settings_path=str(tmp_path / "win.ini"),
    )
    d = SettingsDialog(w.settings, on_change=w._on_setting_changed)
    d.font_size_spin.set_value(96)
    assert w.prompt_view._font_size == 96
    assert w.settings.get("font_size") == 96


class FakeMicMonitor:
    available = True
    mics = []

    def __init__(self, on_changed=None):
        self.on_changed = on_changed

    def list(self):
        return list(self.mics)

    def start(self):
        pass

    def stop(self):
        pass


class Mic:  # stands in for speech.microphones.Microphone (no GStreamer needed)

    def __init__(self, id, name, is_default):
        self.id, self.name, self.is_default = id, name, is_default


@pytest.fixture
def fake_mics(monkeypatch):
    FakeMicMonitor.mics = [
        Mic("alsa_input.dock", "Logi Dock Digital", True),
        Mic("alsa_input.brio", "MX Brio", False),
    ]
    monkeypatch.setattr(SettingsDialog, "mic_monitor_factory", staticmethod(FakeMicMonitor))
    return FakeMicMonitor


def mic_labels(d):
    model = d.mic_row.get_model()
    return [model.get_string(i) for i in range(model.get_n_items())]


def test_microphone_list_starts_with_system_default(tmp_path, fake_mics):
    d, store = make_dialog(tmp_path)
    assert mic_labels(d) == ["System default (Logi Dock Digital)", "Logi Dock Digital", "MX Brio"]
    assert d.mic_row.get_selected() == 0
    assert store.get("microphone") == ""


def test_choosing_a_microphone_saves_it(tmp_path, fake_mics):
    d, store = make_dialog(tmp_path)
    d.mic_row.set_selected(2)
    assert store.get("microphone") == "alsa_input.brio"
    assert SettingsStore(path=store.path).get("microphone") == "alsa_input.brio"
    d.mic_row.set_selected(0)
    assert store.get("microphone") == ""


def test_saved_but_unplugged_microphone_is_kept(tmp_path, fake_mics):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    store.set("microphone", "alsa_input.headset")
    d = SettingsDialog(store)
    assert mic_labels(d)[-1] == "alsa_input.headset (not connected)"
    assert d.selected_microphone() == "alsa_input.headset"
    assert store.get("microphone") == "alsa_input.headset"  # not silently reset


def test_hotplug_refreshes_the_list(tmp_path, fake_mics):
    d, store = make_dialog(tmp_path)
    d.mic_row.set_selected(2)  # MX Brio
    fake_mics.mics.append(Mic("alsa_input.usb-yeti", "Yeti", False))
    d._mic_monitor.on_changed()
    assert "Yeti" in mic_labels(d)
    assert d.selected_microphone() == "alsa_input.brio"  # selection survives


def test_dialog_works_without_gstreamer(tmp_path, monkeypatch):
    def no_gst(on_changed):
        raise ValueError("Namespace Gst not available")
    monkeypatch.setattr(SettingsDialog, "mic_monitor_factory", staticmethod(no_gst))
    d, store = make_dialog(tmp_path)
    assert mic_labels(d) == ["System default"]
    assert "GStreamer" in d.test_row.get_subtitle()
    assert not d.test_button.get_sensitive()


# --- language & model ---------------------------------------------------------------------

def combo_labels(row):
    model = row.get_model()
    return [model.get_string(i) for i in range(model.get_n_items())]


@pytest.fixture
def no_models(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEPROMPTER_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(SettingsDialog, "mic_monitor_factory", staticmethod(FakeMicMonitor))


def test_language_defaults_to_english_with_recommended_model(tmp_path, no_models):
    d, store = make_dialog(tmp_path)
    assert d.selected_language() == "en"
    labels = combo_labels(d.model_choice_row)
    assert labels[0].startswith("Recommended: English (Zipformer 20M")
    assert any("Multilingual" in label for label in labels)
    assert d.selected_model() == ""


def test_choosing_a_language_lists_its_models_and_saves(tmp_path, no_models):
    d, store = make_dialog(tmp_path)
    d.language_row.set_selected(d._languages.index("zh"))
    assert store.get("voice_language") == "zh"
    labels = combo_labels(d.model_choice_row)
    assert labels[0].startswith("Recommended: 中文")
    assert any("English, mixed" in label for label in labels)
    d.model_choice_row.set_selected(1)
    assert store.get("voice_model") == "sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05"
    # switching language drops a model that doesn't speak it
    d.language_row.set_selected(d._languages.index("de"))
    assert store.get("voice_model") == ""
    assert "Deutsch" in combo_labels(d.model_choice_row)[0]


def test_language_list_covers_every_supported_language(tmp_path, no_models):
    from teleprompter.speech.model import SUPPORTED_LANGUAGES
    d, _ = make_dialog(tmp_path)
    assert sorted(d._languages) == sorted(SUPPORTED_LANGUAGES)
    assert "Italiano (Italian)" in combo_labels(d.language_row)


def test_installed_model_shows_check_and_can_be_removed(tmp_path, no_models, monkeypatch):
    from teleprompter.speech import engine, model
    monkeypatch.setattr(engine, "engine_available", lambda: None)  # as if sherpa-onnx is installed
    from tests.test_speech_model import fake_archive
    model.install_from_archive(model.ENGLISH_20M, fake_archive(model.ENGLISH_20M))
    d, _ = make_dialog(tmp_path)
    assert combo_labels(d.model_choice_row)[0].endswith("✓")
    assert d.remove_button.get_visible() and not d.model_button.get_visible()
    d._remove_model()
    assert not model.is_installed(model.ENGLISH_20M)
    assert not combo_labels(d.model_choice_row)[0].endswith("✓")
    assert d.model_button.get_visible()


def test_without_sherpa_installed_models_can_still_be_removed(tmp_path, no_models, monkeypatch):
    from teleprompter.speech import engine, model
    from tests.test_speech_model import fake_archive
    monkeypatch.setattr(engine, "engine_available", lambda: "sherpa-onnx is not installed")
    model.install_from_archive(model.ENGLISH_20M, fake_archive(model.ENGLISH_20M))
    d, _ = make_dialog(tmp_path)
    assert "not installed" in d.model_row.get_subtitle()
    assert d.remove_button.get_visible() and not d.model_button.get_visible()


def test_scroll_mode_choice_saves_and_syncs_voice_switch(tmp_path):
    d, store = make_dialog(tmp_path)
    assert store.get("scroll_mode") == "speed" and not d.voice_switch.get_active()
    d.scroll_mode_drop.set_selected(2)  # Follow my words
    assert store.get("scroll_mode") == "voice" and d.voice_switch.get_active()
    d.voice_switch.set_active(False)
    assert store.get("scroll_mode") == "speed"
    d.scroll_mode_drop.set_selected(1)
    assert store.get("scroll_mode") == "activated" and not d.voice_switch.get_active()


def test_show_time_and_offset_save(tmp_path):
    d, store = make_dialog(tmp_path)
    d.show_time_switch.set_active(False)
    d.offset_spin.set_value(-200)
    assert store.get("show_time") is False
    assert store.get("dropdown_offset") == -200


def test_monitor_choice_keeps_an_unplugged_monitor(tmp_path):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    store.set("dropdown_monitor", "HDMI-9")
    d = SettingsDialog(store)
    assert d._monitors[d.monitor_drop.get_selected()][0] == "HDMI-9"
    d.monitor_drop.set_selected(0)
    assert store.get("dropdown_monitor") == ""


# --- phone remote -------------------------------------------------------------------------

@pytest.fixture
def lan(monkeypatch):
    from teleprompter import remote
    monkeypatch.setattr(remote, "lan_addresses", lambda: ["192.168.1.5", "10.0.0.7"])


def test_phone_remote_is_off_by_default(tmp_path, lan):
    d, store = make_dialog(tmp_path)
    assert store.get("remote_enabled") is False and store.get("remote_token") == ""
    assert not d.remote_switch.get_active()
    assert d.remote_urls == []
    assert not d.remote_links_group.get_visible()
    assert not d.remote_options_group.get_visible()


def test_enabling_phone_remote_makes_a_token_and_shows_links(tmp_path, lan):
    changes = []
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    d = SettingsDialog(store, on_change=lambda k, v: changes.append(k))
    d.remote_switch.set_active(True)
    token = store.get("remote_token")
    assert len(token) >= 20
    assert SettingsStore(path=store.path).get("remote_token") == token  # saved
    assert store.get("remote_enabled") is True and "remote_enabled" in changes
    assert d.remote_urls == [f"http://192.168.1.5:8765/?t={token}", f"http://10.0.0.7:8765/?t={token}"]
    assert [row.get_title() for row in d.remote_url_rows] == d.remote_urls
    assert d.remote_links_group.get_visible() and d.remote_options_group.get_visible()
    assert d._qr_modules is not None and d.remote_qr_row.get_visible()
    d.remote_switch.set_active(False)
    assert store.get("remote_enabled") is False
    assert store.get("remote_token") == token  # the same link works when re-enabled
    assert d.remote_urls == [] and d.remote_url_rows == []


def test_new_link_changes_the_token(tmp_path, lan):
    changes = []
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    d = SettingsDialog(store, on_change=lambda k, v: changes.append((k, v)))
    d.remote_switch.set_active(True)
    old = store.get("remote_token")
    old_qr = d._qr_modules
    d.remote_new_link.emit("clicked")
    new = store.get("remote_token")
    assert new and new != old
    assert SettingsStore(path=store.path).get("remote_token") == new
    assert ("remote_token", new) in changes
    assert all(url.endswith(f"?t={new}") for url in d.remote_urls)
    assert d._qr_modules != old_qr


def test_remote_links_use_the_actual_port_and_show_errors(tmp_path, lan):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    status = {"value": (8767, None)}
    d = SettingsDialog(store, remote_status=lambda: status["value"])
    d.remote_switch.set_active(True)
    assert d.remote_urls[0].startswith("http://192.168.1.5:8767/")  # 8765 was busy
    status["value"] = (None, "no free port in 8765–8774")
    d.remote_port_spin.set_value(9000)
    assert store.get("remote_port") == 9000
    assert "no free port" in d.remote_switch_row.get_subtitle()


def test_copy_link_puts_it_on_the_clipboard(tmp_path, lan):
    d, store = make_dialog(tmp_path)
    d.remote_switch.set_active(True)
    d._copy(d.remote_urls[0])  # the real clipboard call works
    copied = []
    d._copy = copied.append
    # the row's copy button
    row = d.remote_url_rows[0]
    button = next(w for w in _descendants(row) if isinstance(w, Gtk.Button)
                  and w.get_icon_name() == "edit-copy-symbolic")
    button.emit("clicked")
    assert copied == [d.remote_urls[0]]


def _descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from _descendants(child)
        child = child.get_next_sibling()


def test_global_shortcuts_switch_saves_and_lists_the_keys(tmp_path):
    d, store = make_dialog(tmp_path)
    assert d.global_shortcuts_switch.get_active() is True  # on by default
    d.global_shortcuts_switch.set_active(False)
    assert store.get("global_shortcuts") is False
    from gi.repository import Adw

    assert isinstance(d.global_shortcuts_switch, Adw.SwitchRow)  # a normal pill switch
    assert "Ctrl+Alt+Space" in d.shortcuts_row.get_subtitle()
    assert "Ctrl+Alt+P" in d.shortcuts_row.get_subtitle()


# --- audit: prompter and behaviour settings (not voice) --------------------------------------------

def dialog_with(tmp_path, fake_mics, **values):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    for key, value in values.items():
        store.set(key, value)
    changes = []
    d = SettingsDialog(store, on_change=lambda k, v: changes.append((k, v)))
    return d, store, changes


def test_dialog_opens_showing_the_saved_values(tmp_path, fake_mics):
    d, _, changes = dialog_with(tmp_path, fake_mics, display_mode="window", dropdown_width=900,
                                dropdown_height=300, dropdown_font_size=40, dropdown_offset=-150,
                                show_time=False, scroll_mode="activated", countdown_enabled=False,
                                default_wpm=175)
    assert d._modes[d.display_mode_drop.get_selected()][0] == "window"
    assert d.dropdown_width_spin.get_value() == 900
    assert d.dropdown_height_spin.get_value() == 300
    assert d.dropdown_font_spin.get_value() == 40
    assert d.offset_spin.get_value() == -150
    assert not d.show_time_switch.get_active()
    assert d._scroll_modes[d.scroll_mode_drop.get_selected()] == "activated"
    assert not d.voice_switch.get_active()
    assert not d.countdown_switch.get_active()
    assert d.default_wpm_spin.get_value() == 175
    assert changes == []                         # opening changes nothing


def test_voice_saved_mode_turns_the_voice_switch_on(tmp_path, fake_mics):
    d, _, changes = dialog_with(tmp_path, fake_mics, scroll_mode="voice")
    assert d.voice_switch.get_active()
    assert d._scroll_modes[d.scroll_mode_drop.get_selected()] == "voice"
    assert changes == []


def test_voice_switch_on_from_while_i_talk_goes_to_voice_and_off_to_speed(tmp_path, fake_mics):
    d, store, changes = dialog_with(tmp_path, fake_mics, scroll_mode="activated")
    d.voice_switch.set_active(True)
    assert store.get("scroll_mode") == "voice"
    d.voice_switch.set_active(False)
    assert store.get("scroll_mode") == "speed"   # the switch is a shortcut, not a toggle back
    assert [v for k, v in changes if k == "scroll_mode"] == ["voice", "speed"]


def test_display_mode_and_size_settings_save_and_notify(tmp_path, fake_mics):
    d, store, changes = dialog_with(tmp_path, fake_mics)
    d.display_mode_drop.set_selected(1)
    d.dropdown_width_spin.set_value(1000)
    d.dropdown_height_spin.set_value(400)
    d.dropdown_font_spin.set_value(36)
    saved = SettingsStore(path=store.path)
    assert saved.get("display_mode") == "window"
    assert (saved.get("dropdown_width"), saved.get("dropdown_height")) == (1000, 400)
    assert saved.get("dropdown_font_size") == 36
    assert [k for k, _ in changes] == ["display_mode", "dropdown_width", "dropdown_height",
                                       "dropdown_font_size"]


def test_sizes_and_offset_are_clamped_to_their_ranges(tmp_path, fake_mics):
    d, store, _ = dialog_with(tmp_path, fake_mics)
    d.offset_spin.set_value(99999)
    assert store.get("dropdown_offset") == 4000
    d.offset_spin.set_value(-99999)
    assert store.get("dropdown_offset") == -4000
    d.dropdown_width_spin.set_value(10)
    assert store.get("dropdown_width") == 360
    d.default_wpm_spin.set_value(1000)
    assert store.get("default_wpm") == 400


def test_out_of_range_saved_offset_shows_clamped(tmp_path, fake_mics):
    d, _, _ = dialog_with(tmp_path, fake_mics, dropdown_offset=9000)
    assert d.offset_spin.get_value() == 4000


def test_offset_and_show_time_notify_with_values(tmp_path, fake_mics):
    d, store, changes = dialog_with(tmp_path, fake_mics)
    d.offset_spin.set_value(120)
    d.show_time_switch.set_active(False)
    assert ("dropdown_offset", 120) in changes and ("show_time", False) in changes
    assert SettingsStore(path=store.path).get("show_time") is False


def test_monitor_choices_list_every_connected_monitor(tmp_path, fake_mics, monkeypatch):
    from teleprompter import settings_dialog
    monkeypatch.setattr(settings_dialog, "_monitor_choices",
                        lambda: [("eDP-1", "Laptop (eDP-1)"), ("DP-2", "ASUS PA329CV (DP-2)")])
    d, store, changes = dialog_with(tmp_path, fake_mics, dropdown_monitor="DP-2")
    model = d.monitor_drop.get_model()
    names = [model.get_string(i) for i in range(model.get_n_items())]
    assert names == ["The one under the pointer", "Laptop (eDP-1)", "ASUS PA329CV (DP-2)"]
    assert d.monitor_drop.get_selected() == 2
    d.monitor_drop.set_selected(1)
    assert store.get("dropdown_monitor") == "eDP-1"
    assert ("dropdown_monitor", "eDP-1") in changes
    d.monitor_drop.set_selected(0)
    assert store.get("dropdown_monitor") == ""


def test_real_monitor_choices_have_connectors(tmp_path):
    from teleprompter.settings_dialog import _monitor_choices
    for connector, label in _monitor_choices():
        assert connector and label


def test_dialog_changes_reach_the_live_in_window_session(tmp_path, fake_mics):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    store.set("countdown_enabled", False)
    w = MainWindow(settings=store, script=Script("word " * 140))
    d = SettingsDialog(store, on_change=w._on_setting_changed)
    w.start_playback()
    d.show_time_switch.set_active(False)
    assert not w.time_label.get_visible()
    d.default_wpm_spin.set_value(280)
    assert store.get("default_wpm") == 280
    assert w.controller.is_playing


def test_scroll_mode_from_the_dialog_switches_the_live_session(tmp_path, fake_mics):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    w = MainWindow(settings=store, script=Script("one two three"))
    w.session.voice._engine_check = lambda: "not in tests"
    d = SettingsDialog(store, on_change=w._on_setting_changed)
    d.scroll_mode_drop.set_selected(2)
    assert w.session.mode == "voice" and w.mic_button.get_active()
    d.voice_switch.set_active(False)
    assert w.session.mode == "speed" and not w.mic_button.get_active()


def test_dialog_scroll_mode_updates_the_editor_buttons(tmp_path, fake_mics):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    w = MainWindow(settings=store)
    d = SettingsDialog(store, on_change=w._on_setting_changed)
    d.scroll_mode_drop.set_selected(1)
    assert w.mode_buttons["activated"].get_active()
    assert store.get("scroll_mode") == "activated"


# --- firewall check for the phone remote ----------------------------------------------------

def firewall_dialog(tmp_path, monkeypatch, result_for):
    from teleprompter import firewall
    from tests.loop import pump_until

    seen = []

    def check(port, address):
        seen.append((port, address))
        return result_for(firewall, port)

    monkeypatch.setattr(SettingsDialog, "firewall_check", staticmethod(check))
    d, store = make_dialog(tmp_path)
    d.remote_switch.set_active(True)
    assert pump_until(lambda: d.firewall_result is not None)
    return d, seen


def test_firewall_check_runs_for_the_link(tmp_path, lan, monkeypatch):
    d, seen = firewall_dialog(tmp_path, monkeypatch, lambda fw, port: fw.Check(
        fw.OPEN, port, "firewalld", "FedoraWorkstation"))
    assert seen == [(8765, "192.168.1.5")]  # the first link's address and port
    assert d.firewall_group.get_visible()
    assert d.firewall_row.get_title() == "The firewall lets your network connect"
    assert "FedoraWorkstation" in d.firewall_row.get_subtitle()
    assert not d.firewall_command_row.get_visible()


def test_blocked_firewall_shows_the_command(tmp_path, lan, monkeypatch):
    from teleprompter import firewall
    monkeypatch.setattr(firewall, "in_flatpak", lambda: True)
    d, _ = firewall_dialog(tmp_path, monkeypatch, lambda fw, port: fw.Check(
        fw.BLOCKED, port, "firewalld", "home", "wlp0s20f3", "192.168.0.0/23"))
    assert d.firewall_row.get_title() == "The firewall blocks the phone remote"
    assert "home" in d.firewall_row.get_subtitle() and "8765" in d.firewall_row.get_subtitle()
    assert d.firewall_command_row.get_visible()
    assert d.firewall_command_row.get_title() == d.firewall_result.fix_command
    assert "sudo firewall-cmd" in d.firewall_command_row.get_title()
    assert "192.168.0.0/23" in d.firewall_command_row.get_subtitle()
    assert not d.firewall_fix_button.get_visible()  # the Flatpak can't change the firewall
    copied = []
    d._copy = copied.append
    button = next(w for w in _descendants(d.firewall_command_row) if isinstance(w, Gtk.Button)
                  and w.get_icon_name() == "edit-copy-symbolic")
    button.emit("clicked")
    assert copied == [d.firewall_result.fix_command]


def test_fix_now_outside_the_flatpak(tmp_path, lan, monkeypatch):
    from teleprompter import firewall
    monkeypatch.setattr(firewall, "can_fix_here", lambda result: True)
    d, _ = firewall_dialog(tmp_path, monkeypatch, lambda fw, port: fw.Check(
        fw.BLOCKED, port, "firewalld", "home", "wlp0s20f3", "192.168.0.0/23"))
    assert d.firewall_fix_button.get_visible()
    assert "Fix Now" in d.firewall_command_row.get_subtitle()


def test_fix_now_runs_pkexec_and_checks_again(tmp_path, lan, monkeypatch):
    from teleprompter import firewall
    from tests.loop import pump_until
    states = iter([firewall.BLOCKED, firewall.OPEN])
    d, seen = firewall_dialog(tmp_path, monkeypatch, lambda fw, port: fw.Check(
        next(states), port, "firewalld", "home", "wlp0s20f3", "192.168.0.0/23"))
    monkeypatch.setattr(firewall, "pkexec_argv", lambda result: ["true"])  # "authorised, done"
    d.firewall_fix_button.emit("clicked")
    assert pump_until(lambda: d.firewall_result.state == firewall.OPEN)
    assert len(seen) == 2


def test_fix_now_cancelled(tmp_path, lan, monkeypatch):
    from teleprompter import firewall
    from tests.loop import pump_until
    d, _ = firewall_dialog(tmp_path, monkeypatch, lambda fw, port: fw.Check(
        fw.BLOCKED, port, "firewalld", "home", "wlp0s20f3", "192.168.0.0/23"))
    monkeypatch.setattr(firewall, "pkexec_argv", lambda result: ["sh", "-c", "exit 126"])
    d.firewall_fix_button.emit("clicked")
    assert pump_until(lambda: d.firewall_row.get_subtitle() == "Cancelled")
    assert d.firewall_fix_button.get_sensitive()


def test_ufw_maybe_and_unknown(tmp_path, lan, monkeypatch):
    d, _ = firewall_dialog(tmp_path, monkeypatch, lambda fw, port: fw.Check(
        fw.MAYBE, port, "ufw", subnet="192.168.0.0/23"))
    assert "ufw" in d.firewall_row.get_title()
    assert "sudo ufw allow" in d.firewall_command_row.get_title()


def test_firewall_check_failure_is_shown_not_raised(tmp_path, lan, monkeypatch):
    def boom(fw, port):
        raise OSError("no system bus")
    d, _ = firewall_dialog(tmp_path, monkeypatch, boom)
    assert d.firewall_row.get_title() == "Couldn't check the firewall"
    assert d.firewall_row.get_subtitle() == "No system bus"
    assert not d.firewall_command_row.get_visible()


def test_firewall_hidden_while_the_remote_is_off(tmp_path, lan):
    d, _ = make_dialog(tmp_path)
    assert not d.firewall_group.get_visible()


# --- system-wide shortcuts: set up from Settings, never by themselves ------------------------

class FakeShortcutsApp:
    """The Application's side of the shortcuts, as the dialog sees it."""

    def __init__(self, state="needs-setup", bound=None):
        self.state, self.bound = state, bound or {}
        self.listeners, self.calls = [], []

    def shortcuts_state(self):
        return self.state, self.bound

    def setup_shortcuts(self):
        self.calls.append("setup")

    def configure_shortcuts(self):
        self.calls.append("configure")

    def add_shortcuts_listener(self, fn):
        self.listeners.append(fn)

    def remove_shortcuts_listener(self, fn):
        self.listeners.remove(fn)

    def become(self, state, bound=None):
        self.state, self.bound = state, bound or {}
        for fn in list(self.listeners):
            fn()


def shortcuts_dialog(tmp_path, app):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    return SettingsDialog(store, shortcuts=app), store


def test_shortcuts_not_set_up_offers_set_up(tmp_path):
    app = FakeShortcutsApp("needs-setup")
    d, _ = shortcuts_dialog(tmp_path, app)
    assert "Not set up yet" in d.shortcuts_row.get_subtitle()
    assert d.shortcuts_button.get_visible() and d.shortcuts_button.get_label() == "Set Up…"
    d.shortcuts_button.emit("clicked")
    assert app.calls == ["setup"]


def test_bound_shortcuts_are_listed_and_can_be_changed(tmp_path):
    app = FakeShortcutsApp("needs-setup")
    d, _ = shortcuts_dialog(tmp_path, app)
    app.become("ready", {"play-pause": "Super+Space", "faster": ""})
    subtitle = d.shortcuts_row.get_subtitle()
    assert "Super+Space play/pause" in subtitle and "Ctrl+Alt+Up faster" in subtitle
    assert "show/hide" not in subtitle  # not bound
    assert d.shortcuts_button.get_label() == "Change…"
    d.shortcuts_button.emit("clicked")
    assert app.calls == ["configure"]


def test_shortcuts_unavailable_or_starting_hide_the_button(tmp_path):
    app = FakeShortcutsApp("unavailable")
    d, _ = shortcuts_dialog(tmp_path, app)
    assert "doesn't offer" in d.shortcuts_row.get_subtitle()
    assert not d.shortcuts_button.get_visible()
    app.become("starting")
    assert d.shortcuts_row.get_subtitle() == "Checking…" and not d.shortcuts_button.get_visible()


def test_switching_shortcuts_off_hides_the_button(tmp_path):
    app = FakeShortcutsApp("ready", {"play-pause": "Ctrl+Alt+Space"})
    d, store = shortcuts_dialog(tmp_path, app)
    d.global_shortcuts_switch.set_active(False)
    assert store.get("global_shortcuts") is False
    assert d.shortcuts_row.get_subtitle().startswith("Off (")
    assert not d.shortcuts_button.get_visible()


def test_closing_the_dialog_stops_listening(tmp_path):
    app = FakeShortcutsApp()
    d, _ = shortcuts_dialog(tmp_path, app)
    assert app.listeners == [d._refresh_shortcuts]
    d.emit("closed")
    assert app.listeners == []


def test_switches_are_switch_rows_and_controls_are_centred(tmp_path):
    """On/off settings use Adw.SwitchRow (the standard pill switch); other row
    controls are vertically centred instead of stretched to the row's height."""
    from gi.repository import Adw
    d, _ = make_dialog(tmp_path)
    for switch in (d.show_time_switch, d.countdown_switch, d.start_at_login_switch,
                   d.global_shortcuts_switch, d.voice_switch, d.remote_switch):
        assert isinstance(switch, Adw.SwitchRow), switch.get_title()
    for widget in (d.font_size_spin, d.default_wpm_spin, d.remote_port_spin):
        assert widget.get_valign() == Gtk.Align.CENTER
