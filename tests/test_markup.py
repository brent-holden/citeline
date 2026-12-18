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
