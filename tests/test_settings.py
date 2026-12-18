from teleprompter.settings import SettingsStore


def test_defaults(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    assert s.get("font_size") == 48
    assert s.get("flip_horizontal") is False


def test_roundtrip(tmp_path):
    p = str(tmp_path / "s.ini")
    s = SettingsStore(path=p)
    s.set("font_size", 72)
    s.set("flip_vertical", True)
    s.save()
    s2 = SettingsStore(path=p)
    assert s2.get("font_size") == 72
    assert s2.get("flip_vertical") is True


def test_corrupt_file_uses_defaults(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("!!!not ini at all[\n\x00garbage", encoding="utf-8")
    s = SettingsStore(path=str(p))
    assert s.get("default_wpm") == 140


def test_unknown_key_raises(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    try:
        s.get("nonexistent_key")
        raise AssertionError("expected KeyError")
    except KeyError:
        pass


def test_new_defaults(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    assert s.get("scroll_mode") == "speed"
    assert s.get("dropdown_offset") == 0
    assert s.get("dropdown_monitor") == ""
    assert s.get("show_time") is True
    assert s.get("global_shortcuts") is True


def test_voice_follow_true_migrates_to_voice_mode(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nvoice_follow=true\nfont_size=60\n")
    s = SettingsStore(path=str(p))
    assert s.get("scroll_mode") == "voice"
    assert s.get("font_size") == 60
    s.save()
    text = p.read_text()
    assert "voice_follow" not in text and "scroll_mode=voice" in text


def test_voice_follow_false_migrates_to_speed(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nvoice_follow=false\n")
    assert SettingsStore(path=str(p)).get("scroll_mode") == "speed"


def test_existing_scroll_mode_wins_over_old_key(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nvoice_follow=true\nscroll_mode=activated\n")
    assert SettingsStore(path=str(p)).get("scroll_mode") == "activated"


def test_garbage_voice_follow_migrates_to_speed(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nvoice_follow=maybe\n")
    assert SettingsStore(path=str(p)).get("scroll_mode") == "speed"


# --- audit -------------------------------------------------------------------------------------

import pytest  # noqa: E402

from teleprompter import settings as settings_module  # noqa: E402


def test_every_default_roundtrips(tmp_path):
    p = str(tmp_path / "s.ini")
    s = SettingsStore(path=p)
    for key, value in settings_module.DEFAULTS.items():
        s.set(key, value)
    s.save()
    s2 = SettingsStore(path=p)
    for key, value in settings_module.DEFAULTS.items():
        got = s2.get(key)
        assert got == value and type(got) is type(value), key


def test_values_are_coerced_to_the_default_type(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    s.set("line_spacing", 2)
    s.set("dropdown_offset", -250.7)
    s.set("show_time", 0)
    s.set("dropdown_monitor", None)
    assert s.get("line_spacing") == 2.0 and isinstance(s.get("line_spacing"), float)
    assert s.get("dropdown_offset") == -250
    assert s.get("show_time") is False
    assert s.get("dropdown_monitor") == "None"


def test_negative_offset_and_strings_roundtrip(tmp_path):
    p = str(tmp_path / "s.ini")
    s = SettingsStore(path=p)
    s.set("dropdown_offset", -320)
    s.set("font_family", "Noto Sans; Bold #1")
    s.set("microphone", "alsa_input.usb-Logi_Dock=1")
    s.save()
    s2 = SettingsStore(path=p)
    assert s2.get("dropdown_offset") == -320
    assert s2.get("font_family") == "Noto Sans; Bold #1"
    assert s2.get("microphone") == "alsa_input.usb-Logi_Dock=1"


def test_corrupt_single_values_fall_back_to_their_defaults(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nfont_size=huge\nshow_time=perhaps\nline_spacing=wide\n"
                 "dropdown_offset=12\n")
    s = SettingsStore(path=str(p))
    assert s.get("font_size") == 48
    assert s.get("show_time") is True
    assert s.get("line_spacing") == pytest.approx(1.4)
    assert s.get("dropdown_offset") == 12        # good values still read


def test_set_unknown_key_raises(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    with pytest.raises(KeyError):
        s.set("nonexistent_key", 1)


def test_save_creates_the_directory(tmp_path):
    p = tmp_path / "deep" / "er" / "s.ini"
    s = SettingsStore(path=str(p))
    s.set("font_size", 50)
    s.save()
    assert SettingsStore(path=str(p)).get("font_size") == 50


def test_default_path_follows_xdg_config_home(tmp_path):
    assert SettingsStore().path == str(tmp_path / "config" / "teleprompter" / "settings.ini")


def test_old_key_is_dropped_even_when_scroll_mode_is_set(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nvoice_follow=true\nscroll_mode=activated\n")
    s = SettingsStore(path=str(p))
    s.save()
    text = p.read_text()
    assert "voice_follow" not in text and "scroll_mode=activated" in text


def test_migration_without_saving_still_reads_the_new_mode(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Settings]\nvoice_follow=true\n")
    SettingsStore(path=str(p))
    assert "voice_follow" in p.read_text()            # the file isn't touched until a save
    assert SettingsStore(path=str(p)).get("scroll_mode") == "voice"


def test_migration_with_no_settings_group(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("[Other]\nvoice_follow=true\n")
    assert SettingsStore(path=str(p)).get("scroll_mode") == "speed"


def test_migration_keeps_comments_and_other_keys(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("# my settings\n[Settings]\nvoice_follow=false\ndefault_wpm=180\n")
    s = SettingsStore(path=str(p))
    s.save()
    text = p.read_text()
    assert "# my settings" in text and "default_wpm=180" in text and "scroll_mode=speed" in text
