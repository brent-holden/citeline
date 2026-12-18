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
