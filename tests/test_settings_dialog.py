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
