import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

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
    assert "GStreamer" in d.mic_row.get_subtitle()
    assert not d.test_button.get_sensitive()
