"""Align a live speech transcript with the script, word by word.

A port of Textream's word-level matcher (MIT), plus re-acquisition after
the speaker skips ahead. Pure Python; no audio or GTK.

The transcript for the current utterance arrives repeatedly as it grows
("good", "good morning", "good morning every"...). Each version is aligned
against the script starting from where the utterance began (the anchor);
the confirmed position only ever moves forward.
"""

import re
import unicodedata
from dataclasses import dataclass

SKIP = 5                 # words of speech or script that may be skipped to re-sync
REACQUIRE_RUN = 3        # consecutive unmatched spoken words that trigger a wider search...
REACQUIRE_AHEAD = 60     # ...up to this many script words ahead

_ANNOTATION = re.compile(r"\[[^\]\n]*\]")  # [pause], [laugh]: cues, not spoken (one line)

# Scripts written without spaces between words: each character is matched as
# its own token (Han, kana, Thai). Everything else splits on whitespace.
_UNSPACED = "\u0e00-\u0e7f\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_TOKEN = re.compile(f"[{_UNSPACED}]|[^\\s{_UNSPACED}]+")


def normalize(token: str) -> str:
    """Fold case and width, keep letters/digits/marks ("Don't," -> "dont")."""
    token = unicodedata.normalize("NFKC", token).casefold()
    return "".join(ch for ch in token if ch.isalnum() or unicodedata.category(ch).startswith("M"))


_UNSPACED_CHAR = re.compile(f"[{_UNSPACED}]")


def _weight(token: str) -> int:
    """Rough information content: a Han/kana/Thai character ~ a short word."""
    return 3 if _UNSPACED_CHAR.fullmatch(token) else len(token)


def tokens(text: str) -> list[str]:
    """Normalized tokens: words, or single characters in unspaced scripts."""
    return [t for t in (normalize(m.group()) for m in _TOKEN.finditer(text)) if t]


@dataclass(frozen=True)
class Word:
    text: str        # normalized
    start: int       # UTF-8 byte offsets into the script (Pango indexes bytes)
    end: int


def script_words(text: str, hidden=()) -> list[Word]:
    """Speakable words of the script with their byte ranges.

    [annotations] are skipped, as are the byte ranges in hidden (e.g. cue
    chips whose brackets markup.render has already removed).
    """
    skip = [(len(text[:m.start()].encode()), len(text[:m.end()].encode()))
            for m in _ANNOTATION.finditer(text)]
    skip.extend(hidden)
    words = []
    char, start = 0, 0
    for m in _TOKEN.finditer(text):
        start += len(text[char:m.start()].encode())  # running byte offset
        char = m.start()
        if any(a <= start < b for a, b in skip):
            continue
        norm = normalize(m.group())
        if not norm:
            continue
        words.append(Word(norm, start, start + len(m.group().encode())))
    return words


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def fuzzy_match(spoken: str, script: str) -> bool:
    """Close enough to count as the same word, allowing recogniser slips."""
    if spoken == script:
        return True
    if len(spoken) <= 2 or len(script) <= 2:
        return False  # "a"/"an"/"to": exact only, or they match everything
    if spoken.startswith(script) or script.startswith(spoken):
        return True  # partial word still being recognised; merge/merged
    common = 0
    for a, b in zip(spoken, script):
        if a != b:
            break
        common += 1
    longest = max(len(spoken), len(script))
    if common >= 0.6 * longest:
        return True
    limit = 1 if longest <= 4 else 2 if longest <= 8 else longest // 3
    return levenshtein(spoken, script) <= limit


class Matcher:
    """Tracks how many script words have been spoken."""

    def __init__(self, text: str = "", hidden=()) -> None:
        self.words = script_words(text, hidden)
        self.reset()

    def reset(self, word_index: int = 0) -> None:
        """Start over from word_index (0 = top of the script)."""
        self.position = max(0, min(word_index, len(self.words)))  # words confirmed spoken
        self._anchor = self.position     # script index where this utterance began
        self._consumed = 0               # transcript words already used up by a jump
        self._last_len = 0               # words in the latest transcript

    def jump_to(self, word_index: int) -> None:
        """The user moved the prompter: follow from there, ignoring speech so far."""
        consumed = self._last_len
        self.reset(word_index)
        self._consumed = consumed

    def new_utterance(self) -> None:
        """The recogniser finished an utterance; the next transcript starts empty."""
        self._anchor = self.position
        self._consumed = 0
        self._last_len = 0

    @property
    def finished(self) -> bool:
        return self.position >= len(self.words)

    def word_at_byte(self, byte_index: int) -> int:
        """Index of the first word ending after byte_index."""
        for i, w in enumerate(self.words):
            if w.end > byte_index:
                return i
        return len(self.words)

    def feed(self, transcript: str) -> int:
        """Align the current utterance's transcript; returns the new position."""
        all_spoken = tokens(transcript)
        self._last_len = len(all_spoken)
        spoken = all_spoken[self._consumed:]
        script = [w.text for w in self.words]

        def confirms(sp: int, si: int) -> bool:
            # A skip needs the following pair to agree too (or nothing to compare).
            return sp >= len(spoken) or si >= len(script) or fuzzy_match(spoken[sp], script[si])

        si, sp = self._anchor, 0
        last, last_sp = self._anchor, 0
        while sp < len(spoken) and si < len(script):
            if fuzzy_match(spoken[sp], script[si]):
                sp += 1
                si += 1
                last, last_sp = si, sp
                continue
            for k in range(1, SKIP + 1):
                if sp + k < len(spoken) and fuzzy_match(spoken[sp + k], script[si]) \
                        and confirms(sp + k + 1, si + 1):
                    sp += k  # the speaker said something extra
                    break
                if si + k < len(script) and fuzzy_match(spoken[sp], script[si + k]) \
                        and confirms(sp + 1, si + k + 1):
                    si += k  # the speaker skipped a few script words
                    break
            else:
                sp += 1  # unmatched (ad-lib or misrecognition)

        if last > self.position:
            self.position = last
        self._reacquire(spoken, last_sp, script)
        return self.position

    def _reacquire(self, spoken: list[str], matched_upto: int, script: list[str]) -> None:
        """Speaker jumped further than SKIP: find their last words as a run ahead."""
        # Character tokens (Chinese/Japanese/Thai) need a longer run to be unambiguous.
        run = REACQUIRE_RUN + 1 if spoken and _UNSPACED_CHAR.fullmatch(spoken[-1]) else REACQUIRE_RUN
        tail = spoken[-run:]
        if len(spoken) - matched_upto < run or sum(map(_weight, tail)) < 8:
            return
        ahead = REACQUIRE_AHEAD * (3 if run > REACQUIRE_RUN else 1)
        stop = min(len(script) - run, self.position + ahead)
        for start in range(self.position, stop + 1):
            if all(fuzzy_match(tail[k], script[start + k]) for k in range(run)):
                self.position = self._anchor = start + run
                self._consumed += len(spoken)
                return
