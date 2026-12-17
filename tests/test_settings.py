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
