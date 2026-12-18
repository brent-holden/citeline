"""Moving the folders of Teleprompter (Citeline's old name) on first start."""

from citeline import legacy


def test_moves_old_folders_when_new_ones_are_missing(tmp_path):
    config, data = tmp_path / "config", tmp_path / "data"
    (config / "teleprompter").mkdir(parents=True)
    (config / "teleprompter" / "settings.ini").write_text("[Settings]\nfont_size=60\n")
    (data / "teleprompter" / "models").mkdir(parents=True)
    moved = legacy.migrate([str(config), str(data)])
    assert moved == [str(config / "citeline"), str(data / "citeline")]
    assert (config / "citeline" / "settings.ini").read_text().endswith("font_size=60\n")
    assert (data / "citeline" / "models").is_dir()
    assert not (config / "teleprompter").exists()


def test_never_overwrites_existing_citeline_folders(tmp_path):
    (tmp_path / "teleprompter").mkdir()
    (tmp_path / "citeline").mkdir()
    (tmp_path / "citeline" / "settings.ini").write_text("new")
    assert legacy.migrate([str(tmp_path)]) == []
    assert (tmp_path / "citeline" / "settings.ini").read_text() == "new"
    assert (tmp_path / "teleprompter").is_dir()  # left alone


def test_nothing_to_move_and_failures_are_quiet(tmp_path, monkeypatch):
    assert legacy.migrate([str(tmp_path)]) == []
    (tmp_path / "teleprompter").mkdir()

    def refuse(*_):
        raise OSError("read-only")
    monkeypatch.setattr(legacy.os, "rename", refuse)
    assert legacy.migrate([str(tmp_path)]) == []


def test_uses_the_xdg_folders(tmp_path, monkeypatch):
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(var, str(tmp_path / var))
    assert legacy._bases() == [str(tmp_path / v) for v in
                               ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")]
