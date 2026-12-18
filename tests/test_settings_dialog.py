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

    row = d.global_shortcuts_switch.get_ancestor(Adw.ActionRow)
    assert "Ctrl+Alt+Space" in row.get_subtitle()
    assert "Ctrl+Alt+P" in row.get_subtitle()
