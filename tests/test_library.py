"""Drafts and recent scripts (library.py); XDG_DATA_HOME is a temp dir (conftest)."""

import json
import os

from teleprompter import library


def test_data_dir_follows_xdg(tmp_path):
    assert library.data_dir() == str(tmp_path / "data" / "teleprompter")


def test_draft_roundtrip():
    assert library.load_draft() == ""
    library.save_draft("Hello\nworld ✓")
    assert library.load_draft() == "Hello\nworld ✓"


def test_empty_draft_forgets():
    library.save_draft("something")
    library.save_draft("   \n")
    assert library.load_draft() == ""
    assert not os.path.exists(library.draft_path())
    library.save_draft("")  # nothing to remove: fine


def test_corrupt_draft_reads_empty():
    os.makedirs(library.data_dir())
    with open(library.draft_path(), "wb") as f:
        f.write(b"\xff\xfe\xfa")
    assert library.load_draft() == ""


def test_unwritable_data_dir_is_ignored(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("XDG_DATA_HOME", str(blocker))  # a file, not a directory
    library.save_draft("text")
    library.add_recent(str(blocker))
    assert library.load_draft() == ""


def make(tmp_path, name):
    p = tmp_path / name
    p.write_text("script")
    return str(p)


def test_recent_newest_first_and_deduped(tmp_path):
    a, b = make(tmp_path, "a.txt"), make(tmp_path, "b.md")
    library.add_recent(a)
    library.add_recent(b)
    library.add_recent(a)
    assert library.recent_files() == [a, b]


def test_recent_is_capped(tmp_path):
    paths = [make(tmp_path, f"{i}.txt") for i in range(library.MAX_RECENT + 3)]
    for p in paths:
        library.add_recent(p)
    assert library.recent_files() == list(reversed(paths))[:library.MAX_RECENT]


def test_missing_files_are_hidden_and_removable(tmp_path):
    a, b = make(tmp_path, "a.txt"), make(tmp_path, "b.txt")
    library.add_recent(a)
    library.add_recent(b)
    os.remove(b)
    assert library.recent_files() == [a]
    library.remove_recent(a)
    assert library.recent_files() == []


def test_relative_paths_are_stored_absolute(tmp_path, monkeypatch):
    make(tmp_path, "rel.txt")
    monkeypatch.chdir(tmp_path)
    library.add_recent("rel.txt")
    assert library.recent_files() == [str(tmp_path / "rel.txt")]


def test_clear_recent(tmp_path):
    library.add_recent(make(tmp_path, "a.txt"))
    library.clear_recent()
    assert library.recent_files() == []


def test_corrupt_recent_file(tmp_path):
    os.makedirs(library.data_dir())
    with open(library.recent_path(), "w") as f:
        f.write("{not json")
    assert library.recent_files() == []
    with open(library.recent_path(), "w") as f:
        json.dump({"a": 1}, f)
    assert library.recent_files() == []
    with open(library.recent_path(), "w") as f:
        json.dump([1, None, make(tmp_path, "ok.txt")], f)
    assert library.recent_files() == [str(tmp_path / "ok.txt")]


def test_draft_keeps_whitespace_exactly():
    library.save_draft("  indented\n\n\ttabbed\n")
    assert library.load_draft() == "  indented\n\n\ttabbed\n"


def test_draft_write_is_atomic(tmp_path):
    library.save_draft("first")
    library.save_draft("second")
    assert library.load_draft() == "second"
    assert sorted(os.listdir(library.data_dir())) == ["draft.txt"]   # no .tmp left behind


def test_recent_deduplicates_relative_and_absolute(tmp_path, monkeypatch):
    a = make(tmp_path, "a.txt")
    b = make(tmp_path, "b.txt")
    monkeypatch.chdir(tmp_path)
    library.add_recent(a)
    library.add_recent(b)
    library.add_recent("a.txt")
    assert library.recent_files() == [a, b]


def test_remove_recent_keeps_the_order_of_the_rest(tmp_path):
    a, b, c = (make(tmp_path, n) for n in ("a.txt", "b.txt", "c.txt"))
    for p in (a, b, c):
        library.add_recent(p)
    library.remove_recent(b)
    assert library.recent_files() == [c, a]


def test_remove_recent_of_an_unknown_path_is_harmless(tmp_path):
    a = make(tmp_path, "a.txt")
    library.add_recent(a)
    library.remove_recent(str(tmp_path / "never.txt"))
    assert library.recent_files() == [a]


def test_directories_are_not_listed_as_recent(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    library.add_recent(str(folder))
    assert library.recent_files() == []
