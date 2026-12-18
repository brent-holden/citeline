"""Markdown-ish script markup -> display text, spans, sections (pure Python)."""

import pytest

from teleprompter import markup as m
from teleprompter.speech.matcher import Matcher


def shown(source):
    return m.render(source).text


def spans(source, kind=None):
    """[(kind, display substring)] for each span."""
    r = m.render(source)
    data = r.text.encode()
    return [(s.kind, data[s.start:s.end].decode()) for s in r.spans if kind in (None, s.kind)]


# --- plain text is untouched ---------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "", "one two three", "Line one\nLine two\n\n  indented\r\nwindows\n",
    "2*3*4 = 24", "a * b * c", "snake_case_words and __init__", "**unmatched bold",
    "half *open", "#hashtag not a heading", "C# and F#", "3 - 2 = 1", "-not a bullet",
    "café 中文 naïve", "[link](https://example.com)", "a_b_c _ d",
])
def test_plain_text_passes_through(text):
    r = m.render(text)
    assert r.text == text
    assert r.spans == [] and r.sections == []


# --- inline formatting -----------------------------------------------------------------------

def test_bold_and_italic():
    assert shown("say **this** and *that* or _those_") == "say this and that or those"
    assert spans("say **this** and *that* or _those_") == [
        (m.BOLD, "this"), (m.ITALIC, "that"), (m.ITALIC, "those")]


def test_nested_bold_italic():
    assert shown("***both*** and **bold *inner* bold**") == "both and bold inner bold"
    assert sorted(spans("***both***")) == [(m.BOLD, "both"), (m.ITALIC, "both")]
    assert (m.ITALIC, "inner") in spans("**bold *inner* bold**")


def test_markup_inside_words_is_left_alone():
    assert shown("2*3*4 and snake_case_words") == "2*3*4 and snake_case_words"
    assert shown("un*believ*able") == "un*believ*able"


def test_unmatched_markers_stay_literal():
    assert shown("**open and *closed*") == "**open and closed"
    assert shown("a ** b ** c") == "a ** b ** c"   # spaced: not emphasis


def test_markup_does_not_cross_lines():
    assert shown("*start\nend*") == "*start\nend*"


# --- headings, bullets, cues -----------------------------------------------------------------

def test_headings_and_sections():
    r = m.render("# Intro\nHello there\n## The *plan*  ##\nmore\n####### seven")
    assert r.text == "Intro\nHello there\nThe plan\nmore\n####### seven"
    assert [(s.title, s.level) for s in r.sections] == [("Intro", 1), ("The plan", 2)]
    assert spans(r.text) == []  # display text itself has no markup left
    data = r.text.encode()
    assert data[r.sections[1].byte:].startswith(b"The plan")
    heading = [s for s in r.spans if s.kind == m.HEADING]
    assert [(data[s.start:s.end].decode(), s.level) for s in heading] == [("Intro", 1), ("The plan", 2)]


def test_heading_needs_a_space_and_line_start():
    assert m.render("#nope\n  # indented\n").sections == []


def test_bullets():
    assert shown("- first\n* second\n  - nested *it*\n") == "• first\n• second\n  • nested it\n"
    assert [t for k, t in spans("- first", m.BULLET)] == ["•"]


def test_cues_become_chips_without_brackets():
    r = m.render("Hello [pause] world [take a breath] end")
    assert r.text == f"Hello {m.NBSP}pause{m.NBSP} world {m.NBSP}take{m.NBSP}a{m.NBSP}breath{m.NBSP} end"
    cues = [t.strip(m.NBSP) for _k, t in spans("Hello [pause] world [take a breath] end", m.CUE)]
    assert cues == ["pause", f"take{m.NBSP}a{m.NBSP}breath"]


def test_long_brackets_are_not_chips():
    text = "See [this note is much too long to be a cue] now"
    assert shown(text) == text


def test_cue_inside_bold():
    assert spans("**go [slide] now**", m.CUE) == [(m.CUE, f"{m.NBSP}slide{m.NBSP}")]
    assert shown("**go [slide] now**") == f"go {m.NBSP}slide{m.NBSP} now"


# --- byte offsets and mapping ----------------------------------------------------------------

def test_byte_offsets_with_accents_and_cjk():
    r = m.render("café **中文** é *naïve*")
    assert r.text == "café 中文 é naïve"
    data = r.text.encode()
    bold, italic = r.spans
    assert (bold.start, bold.end) == (len("café ".encode()), len("café 中文".encode()))
    assert data[bold.start:bold.end].decode() == "中文"
    assert data[italic.start:italic.end].decode() == "naïve"


def test_heading_section_byte_after_unicode():
    r = m.render("Ünïcödé 中文\n# Kapitel Zwei\n")
    assert r.sections[0].byte == len("Ünïcödé 中文\n".encode())


def test_mapping_between_source_and_display():
    source = "é **中文** [pause] end"
    r = m.render(source)
    word = r.text.index("end")
    display_byte = len(r.text[:word].encode())
    source_byte = len(source[:source.index("end")].encode())
    assert r.to_source_byte(display_byte, source) == source_byte
    assert r.to_display_byte(source_byte, source) == display_byte
    # the bold word: display "中文" <- source after "**"
    d = len("é ".encode())
    assert r.to_source_byte(d, source) == len("é **".encode())


# --- matcher on display text -----------------------------------------------------------------

def matcher_on(source):
    r = m.render(source)
    return Matcher(r.text, r.hidden), r.text.encode()


def test_matcher_words_index_display_text():
    matcher, data = matcher_on("# Welcome\n**Good** _morning_ [smile] every*one*, 中文 café [pause] ok")
    words = [(w.text, data[w.start:w.end].decode()) for w in matcher.words]
    assert words == [
        ("welcome", "Welcome"), ("good", "Good"), ("morning", "morning"),
        ("everyone", "every*one*,"), ("中", "中"), ("文", "文"), ("café", "café"), ("ok", "ok")]


def test_matcher_skips_cues_and_long_notes():
    matcher, _ = matcher_on("one [pause] two [take a breath] three [a note that is far too long] four")
    assert [w.text for w in matcher.words] == ["one", "two", "three", "four"]


def test_spoken_highlight_lands_on_display_words():
    source = "**Hello** there [pause] *wonderful* 世界 friends"
    matcher, data = matcher_on(source)
    matcher.feed("hello there wonderful")
    last = matcher.words[matcher.position - 1]
    assert data[last.start:last.end].decode() == "wonderful"
    assert data[:last.end].decode().replace(m.NBSP, " ") == "Hello there  pause  wonderful"


# --- word count --------------------------------------------------------------------------------

def test_word_count_ignores_markup_and_cues():
    assert m.word_count("# Title\n- **one** [pause] *two*\n* three [take a breath] — four") == 5
    assert m.word_count("one two three") == 3
    assert m.word_count("[pause]") == 0


# --- audit: edge cases ---------------------------------------------------------------------

def test_cue_word_and_length_limits():
    assert spans("a [one two three] b", m.CUE)            # three words: a chip
    assert shown("a [one two three four] b") == "a [one two three four] b"
    long_word = "x" * (m.CUE_MAX_CHARS + 1)
    assert shown(f"a [{long_word}] b") == f"a [{long_word}] b"
    assert shown("[] and [ ]") == "[] and [ ]"            # empty: not a chip


def test_long_note_before_a_cue_on_the_same_line_still_chips_the_cue():
    source = "[this note is far too long for a chip] then [pause] go"
    assert [t.strip(m.NBSP) for _k, t in spans(source, m.CUE)] == ["pause"]
    assert m.word_count(source) == 2
    r = m.render(source)
    assert [w.text for w in Matcher(r.text, r.hidden).words] == ["then", "go"]


def test_cue_inside_cjk_heading_and_sentence():
    source = "# 第一章 [停顿] 开始\n大家好[微笑]谢谢"
    r = m.render(source)
    assert r.text == f"第一章 {m.NBSP}停顿{m.NBSP} 开始\n大家好{m.NBSP}微笑{m.NBSP}谢谢"
    data = r.text.encode()
    cues = [data[a:b].decode().strip(m.NBSP) for a, b in r.cues]
    assert cues == ["停顿", "微笑"]
    heading = next(s for s in r.spans if s.kind == m.HEADING)
    assert data[heading.start:heading.end].decode().endswith("开始")
    # voice follow never expects the cue text to be spoken
    words = [w.text for w in Matcher(r.text, r.hidden).words]
    assert words == list("第一章开始大家好谢谢")


def test_heading_edge_cases():
    r = m.render("# Title ###\r\nbody\n# \n#\n")
    assert r.text == "Title\r\nbody\n\n#\n"
    assert [(s.title, s.byte) for s in r.sections] == [("Title", 0)]   # empty heading: no section
    r = m.render("###### Six\n")
    assert [(s.title, s.level) for s in r.sections] == [("Six", 6)]


def test_bullet_span_covers_the_multibyte_bullet():
    r = m.render("  - **x**")
    assert r.text == "  • x"
    bullet = next(s for s in r.spans if s.kind == m.BULLET)
    assert r.text.encode()[bullet.start:bullet.end].decode() == m.BULLET_CHAR


def test_nested_brackets_hide_once():
    source = "x [a [pause] b] y"
    r = m.render(source)
    assert [w.text for w in Matcher(r.text, r.hidden).words] == ["x", "y"]
    assert m.word_count(source) == 2


def test_hidden_byte_ranges_after_unicode():
    r = m.render("中文 [this note is far too long to chip] ok")
    data = r.text.encode()
    (start, end), = r.hidden
    assert data[start:end].decode() == "[this note is far too long to chip]"


def test_to_display_byte_inside_removed_markup_lands_on_next_char():
    source = "é **中文** end"
    r = m.render(source)
    # source byte of the second "*" of the opening "**" -> the display byte of "中"
    star2 = len("é *".encode())
    assert r.to_display_byte(star2, source) == len("é ".encode())
    assert r.to_source_byte(len(r.text.encode()), source) == len(source.encode())


def test_unclosed_bracket_does_not_hide_following_lines():
    # A forgotten "]" used to hide everything up to the next "]" in the script
    # (here, a later long note): voice follow skipped whole paragraphs.
    source = ("Intro [pause\n\nThe whole second paragraph goes here.\n\n"
              "Third [look at the camera now please]")
    r = m.render(source)
    words = [w.text for w in Matcher(r.text, r.hidden).words]
    assert words == ["intro", "pause", "the", "whole", "second", "paragraph", "goes", "here", "third"]
    assert m.word_count(source) == 9


def test_word_count_counts_unspaced_scripts_per_character():
    # Scroll speed is height * wpm / words: counting a Chinese sentence as one
    # "word" scrolled the whole script past in under a second.
    assert m.word_count("对我做了介绍，谢谢大家。") == 10
    assert m.word_count("国があなた") == 5
    assert m.word_count("这是 ALWAYS 什么 [停顿]") == 5
    assert m.word_count("Good morning, everyone — 2*3*4!") == 4
