"""Speech-to-script alignment (pure logic, no audio)."""

from teleprompter.speech.matcher import Matcher, fuzzy_match, normalize, script_words

SCRIPT = ("Good morning everyone, and thanks for joining. Today I want to walk you "
          "through how our team rebuilt the deployment pipeline, why we did it, and "
          "what we learned along the way. Last spring, a single release took almost "
          "four hours from merge to production.")


def grow(matcher, sentence):
    """Feed a transcript the way the recogniser does: one more word each time."""
    words = sentence.split()
    for i in range(1, len(words) + 1):
        matcher.feed(" ".join(words[:i]))
    return matcher.position


def test_normalize():
    assert normalize("Don't,") == "dont"
    assert normalize("—") == ""
    assert normalize("Café") == "café"


def test_script_words_bytes_and_annotations():
    text = "Café [pause] naïve — end."
    words = script_words(text)
    assert [w.text for w in words] == ["café", "naïve", "end"]
    raw = text.encode()
    assert raw[words[0].start:words[0].end].decode() == "Café"
    assert raw[words[1].start:words[1].end].decode() == "naïve"
    assert raw[words[2].start:words[2].end].decode() == "end."


def test_fuzzy_match():
    assert fuzzy_match("merged", "merge")          # suffix slip
    assert fuzzy_match("deploy", "deployment")     # word still being recognised
    assert fuzzy_match("pipelime", "pipeline")     # one-letter slip
    assert not fuzzy_match("to", "took")           # short words are exact only
    assert not fuzzy_match("a", "an")
    assert not fuzzy_match("marshes", "batches")


def test_follows_a_verbatim_read():
    m = Matcher(SCRIPT)
    assert grow(m, "good morning everyone and thanks for joining") == 7
    assert m.words[m.position - 1].text == "joining"


def test_absorbs_misrecognitions():
    m = Matcher("a single release took almost four hours from merge to production")
    # what the recogniser actually heard in the prototype
    assert grow(m, "a single release to almost four hours from merged to production") == 11


def test_ad_lib_holds_position_then_resumes():
    m = Matcher(SCRIPT)
    grow(m, "good morning everyone and thanks for joining")
    m.new_utterance()
    grow(m, "um so quick note about the slides")
    assert m.position == 7
    m.new_utterance()
    grow(m, "today I want to walk you through")
    assert m.words[m.position - 1].text == "through"


def test_small_skip_within_window():
    m = Matcher(SCRIPT)
    grow(m, "good morning everyone")
    m.new_utterance()
    grow(m, "today I want to walk")  # skipped "and thanks for joining."
    assert m.words[m.position - 1].text == "walk"


def test_long_skip_is_reacquired():
    m = Matcher(SCRIPT)
    grow(m, "good morning everyone and thanks for joining")
    m.new_utterance()
    # jumps over ~20 words, well past the 5-word skip window
    grow(m, "last spring a single release took almost")
    assert m.words[m.position - 1].text == "almost"


def test_never_moves_backwards():
    m = Matcher(SCRIPT)
    grow(m, "good morning everyone and thanks for joining today I want")
    before = m.position
    m.new_utterance()
    grow(m, "good morning everyone")  # repeating the opening
    assert m.position == before


def test_jump_ignores_speech_before_it():
    m = Matcher(SCRIPT)
    m.feed("good morning everyone")
    target = next(i for i, w in enumerate(m.words) if w.text == "last")
    m.jump_to(target)
    assert m.position == target
    m.feed("good morning everyone last spring a")  # same utterance keeps growing
    assert m.words[m.position - 1].text == "a"


def test_reset_and_finished():
    m = Matcher("one two three")
    grow(m, "one two three")
    assert m.finished
    m.reset()
    assert m.position == 0 and not m.finished


def test_word_at_byte():
    m = Matcher("alpha beta gamma")
    assert m.word_at_byte(0) == 0
    assert m.word_at_byte(6) == 1
    assert m.word_at_byte(100) == 3


def test_empty_script():
    m = Matcher("")
    assert m.feed("hello there") == 0
    assert m.finished
