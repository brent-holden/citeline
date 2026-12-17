import pytest
from teleprompter.script import Script, ScriptError


def test_word_count():
    assert Script("hello world  again").word_count == 3


def test_empty_script_has_zero_words():
    assert Script("").word_count == 0
    assert Script("   \n\t ").word_count == 0


def test_from_file_reads_utf8(tmp_path):
    f = tmp_path / "script.md"
    f.write_text("# Title\nSome words here", encoding="utf-8")
    s = Script.from_file(str(f))
    assert s.name == "script.md"
    assert s.text == "# Title\nSome words here"


def test_from_file_missing_raises(tmp_path):
    with pytest.raises(ScriptError) as e:
        Script.from_file(str(tmp_path / "nope.txt"))
    assert "nope.txt" in str(e.value)


def test_from_file_invalid_utf8(tmp_path):
    f = tmp_path / "bad.txt"
    f.write_bytes(b"\xff\xfe\x00d")
    with pytest.raises(ScriptError):
        Script.from_file(str(f))
