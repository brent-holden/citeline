"""Markdown-ish script markup -> display text + formatting spans.

Pure Python (no GTK). The prompter shows `display` text with the markup
characters removed, styled by `spans`; the speech matcher works on the same
display text so its word byte offsets line up with what's drawn.

Supported (conservatively — plain text comes through unchanged):
  # Heading … ###### Heading   at the start of a line; each starts a section
  **bold**, *italic*, _italic_ (not inside words: 2*3*4, snake_case_words)
  - item / * item              bullets, shown as "• item"
  [pause], [slide], [take a breath]   cues: up to three words in brackets,
                                      drawn as chips and never spoken

All offsets in Span/Section are UTF-8 *byte* offsets into `display`
(Pango indexes bytes).
"""

import bisect
import re
from dataclasses import dataclass, field
from functools import lru_cache

from teleprompter.speech.matcher import tokens

BOLD, ITALIC, CUE, BULLET = "bold", "italic", "cue", "bullet"
HEADING = "heading"  # Span.level = 1..6

NBSP = "\u00a0"
BULLET_CHAR = "•"
CUE_MAX_WORDS = 3
CUE_MAX_CHARS = 32

_HEADING = re.compile(r"(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_BULLET = re.compile(r"([ \t]*)[-*][ \t]+")
_ANNOTATION = re.compile(r"\[[^\]\n]*\]")  # one line: a stray "[" mustn't hide paragraphs

# Inline patterns, tried in this order when two start at the same place.
_CUE = re.compile(r"\[([^\[\]\n]+)\](?!\()")  # not a [link](url)
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*(?!\*)")
_ITALIC_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])")
_ITALIC_UNDERSCORE = re.compile(r"(?<!\w)_(?=[^\s_])(.+?)(?<=[^\s_])_(?!\w)")
_INLINE = ((CUE, _CUE), (BOLD, _BOLD), (ITALIC, _ITALIC_STAR), (ITALIC, _ITALIC_UNDERSCORE))


@dataclass(frozen=True)
class Span:
    kind: str     # BOLD, ITALIC, HEADING, CUE, BULLET
    start: int    # display byte offsets
    end: int
    level: int = 0  # heading level


@dataclass(frozen=True)
class Section:
    title: str
    level: int
    byte: int     # display byte offset where the heading starts


@dataclass
class Rendered:
    text: str                               # what the prompter shows
    spans: list = field(default_factory=list)
    sections: list = field(default_factory=list)
    source_index: list = field(default_factory=list)  # display char i -> source char

    @property
    def cues(self) -> list:
        return [(s.start, s.end) for s in self.spans if s.kind == CUE]

    @property
    def hidden(self) -> list:
        """Display byte ranges that aren't spoken: cue chips and other [notes]."""
        ranges = self.cues
        for m in _ANNOTATION.finditer(self.text):
            start = len(self.text[:m.start()].encode())
            ranges.append((start, start + len(m.group().encode())))
        return sorted(ranges)

    def to_source_byte(self, display_byte: int, source: str) -> int:
        """Map a display byte offset back to a byte offset in the source text."""
        chars = _byte_to_char(self.text, display_byte)
        src_char = self.source_index[chars] if chars < len(self.source_index) else len(source)
        return len(source[:src_char].encode())

    def to_display_byte(self, source_byte: int, source: str) -> int:
        """Map a source byte offset to the display byte of the first char at/after it."""
        src_char = _byte_to_char(source, source_byte)
        i = bisect.bisect_left(self.source_index, src_char)
        return len(self.text[:i].encode())


def _byte_to_char(text: str, byte: int) -> int:
    return len(text.encode()[:max(0, byte)].decode("utf-8", "ignore"))


class _Builder:
    """Accumulates display characters, their source positions and char spans."""

    def __init__(self) -> None:
        self.chars: list[str] = []
        self.src: list[int] = []
        self.spans: list[tuple] = []     # (kind, char_start, char_end, level)
        self.sections: list[tuple] = []  # (title, level, char_start)

    def emit(self, text: str, src_start: int, synthetic: bool = False) -> None:
        for i, ch in enumerate(text):
            self.chars.append(ch)
            self.src.append(src_start if synthetic else src_start + i)

    @property
    def pos(self) -> int:
        return len(self.chars)


def _cue_label(inner: str) -> str | None:
    words = inner.split()
    if not words or len(words) > CUE_MAX_WORDS or len(inner) > CUE_MAX_CHARS:
        return None
    return NBSP.join(words)


def _inline(line: str, start: int, end: int, base: int, out: _Builder) -> None:
    """Emit line[start:end] with inline markup converted. base = line's source offset."""
    pos = start
    while pos < end:
        best = None
        for kind, rx in _INLINE:
            m = rx.search(line, pos, end)
            while m and kind == CUE and _cue_label(m.group(1)) is None:
                m = rx.search(line, m.start() + 1, end)  # too long: plain text
            if m and (best is None or m.start() < best[1].start()):
                best = (kind, m)
        if best is None:
            break
        kind, m = best
        out.emit(line[pos:m.start()], base + pos)
        begin = out.pos
        if kind == CUE:
            label = _cue_label(m.group(1))
            out.emit(NBSP, base + m.start(), synthetic=True)
            # map the label's chars onto the source's (stripped) words
            out.emit(label, base + m.start(1) + (len(m.group(1)) - len(m.group(1).lstrip())))
            out.emit(NBSP, base + m.end() - 1, synthetic=True)
        else:  # recurse on the inner text alone, so its edges count as boundaries
            _inline(m.group(1), 0, len(m.group(1)), base + m.start(1), out)
        out.spans.append((kind, begin, out.pos, 0))
        pos = m.end()
    out.emit(line[pos:end], base + pos)


def _convert_line(line: str, base: int, out: _Builder) -> None:
    heading = _HEADING.match(line)
    if heading:
        level = len(heading.group(1))
        begin = out.pos
        _inline(line, heading.start(2), heading.end(2), base, out)
        out.spans.append((HEADING, begin, out.pos, level))
        title = "".join(out.chars[begin:]).replace(NBSP, " ").strip()
        if title:
            out.sections.append((title, level, begin))
        return
    bullet = _BULLET.match(line)
    if bullet:
        indent = bullet.group(1)
        out.emit(indent, base)
        begin = out.pos
        out.emit(BULLET_CHAR + " ", base + len(indent), synthetic=True)
        out.spans.append((BULLET, begin, begin + 1, 0))
        _inline(line, bullet.end(), len(line), base, out)
        return
    _inline(line, 0, len(line), base, out)


@lru_cache(maxsize=16)
def render(source: str) -> Rendered:
    """Convert a script to display text, formatting spans, sections and a mapping."""
    out = _Builder()
    offset = 0
    for line in source.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        _convert_line(body, offset, out)
        out.emit(line[len(body):], offset + len(body))
        offset += len(line)
    text = "".join(out.chars)

    # char offsets -> UTF-8 byte offsets
    byte_at = [0]
    for ch in out.chars:
        byte_at.append(byte_at[-1] + len(ch.encode()))
    spans = sorted((Span(kind, byte_at[a], byte_at[b], level)
                    for kind, a, b, level in out.spans if b > a),
                   key=lambda s: (s.start, -s.end))
    sections = [Section(title, level, byte_at[a]) for title, level, a in out.sections]
    return Rendered(text, spans, sections, out.src)


def word_count(source: str) -> int:
    """Words a reader says: display text minus cues/[notes], ignoring bare symbols."""
    rendered = render(source)
    data = rendered.text.encode()
    pieces, last = [], 0
    for start, end in rendered.hidden:
        if start >= last:
            pieces.append(data[last:start])
            last = end
    pieces.append(data[last:])
    text = b" ".join(pieces).decode()
    # As voice follow counts them: words, or characters in unspaced scripts (CJK, Thai).
    return len(tokens(text))
