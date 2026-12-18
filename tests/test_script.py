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


def test_word_count_skips_markup_and_cues():
    # used by the scroll speed and time-left maths: only words you say
    s = Script("# Intro\n**Hello** there [pause] *friends* [take a breath]\n- one\n")
    assert s.word_count == 5


def test_display_and_sections():
    s = Script("# One\ntext\n## Two\nmore")
    assert s.display.text == "One\ntext\nTwo\nmore"
    assert [x.title for x in s.sections] == ["One", "Two"]


def test_word_count_of_chinese_and_japanese_scripts():
    # per character, like voice follow: a sentence isn't one "word" (scroll speed)
    assert Script("大家好，谢谢大家。").word_count == 7
    assert Script("# 第一章\n国が [停顿] あなた").word_count == 3 + 5


def test_word_count_ignores_a_stray_bracket_across_lines():
    assert Script("one [two\nthree four]").word_count == 4
    assert Script("one [two three four five]").word_count == 1
