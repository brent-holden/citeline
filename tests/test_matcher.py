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


# --- other languages ---------------------------------------------------------------------

ZH_SCRIPT = "对我做了介绍，那么我想说的是呢，大家如果对我的研究感兴趣呢，可以来找我。谢谢大家。"


def test_tokens_split_unspaced_scripts_into_characters():
    from teleprompter.speech.matcher import tokens
    assert tokens("Hello, 世界!") == ["hello", "世", "界"]
    assert tokens("这是 ALWAYS 什么") == ["这", "是", "always", "什", "么"]
    assert tokens("Ｆｕｌｌ　ｗｉｄｔｈ") == ["full", "width"]   # full-width folded
    assert tokens("नमस्ते दुनिया") == ["नमस्ते", "दुनिया"]      # combining marks kept


def test_chinese_follows_character_by_character():
    m = Matcher(ZH_SCRIPT)
    # real output of the Chinese CTC model on its sample clip (no punctuation)
    assert grow_chars(m, "对我做了介绍那么我想说的是呢大家如果对我的研究感兴趣呢") > 0
    assert ZH_SCRIPT.encode()[:m.words[m.position - 1].end].decode().endswith("感兴趣呢")


def test_chinese_skip_ahead_is_reacquired():
    m = Matcher(ZH_SCRIPT)
    grow_chars(m, "对我做了介绍")
    m.new_utterance()
    grow_chars(m, "可以来找我谢谢")
    assert ZH_SCRIPT.encode()[:m.words[m.position - 1].end].decode().endswith("谢谢")


def test_japanese_tolerates_misrecognised_characters():
    script = "国があなたのために何ができるかを問うのではなく、あなたが国のために何ができるかを問いてください。"
    m = Matcher(script)
    # real Vosk output: two misrecognitions ("とのでは", "到着なさい")
    grow_chars(m, "国があなたのために何ができるかをとのではなくあなたが国のために何ができるかを到着なさい")
    assert m.position >= len(m.words) - 6


def test_mixed_chinese_and_english():
    m = Matcher("这是第一种，第二种叫 always，什么意思啊？")
    grow_chars(m, "这是第一种第二种叫呃与 ALWAYS ALWAYS 什么意思啊")
    assert m.finished


def test_german_with_punctuation_and_case():
    m = Matcher("Alles hat ein Ende, nur die Wurst hat zwei.")
    assert grow(m, "Alles hat ein Ende, nur die Wurst hat zwei.") == 9


def grow_chars(matcher, transcript):
    """Feed a transcript growing a character at a time (as CJK recognisers do)."""
    for i in range(1, len(transcript) + 1):
        matcher.feed(transcript[:i])
    return matcher.position


# --- audit: skip / re-acquire edge cases ----------------------------------------------------

def test_extra_spoken_word_inside_a_sentence_is_skipped():
    m = Matcher(SCRIPT)
    assert grow(m, "good morning uh everyone and thanks") == 5


def test_reacquire_needs_enough_information():
    # three short words (< 8 letters together) are too ambiguous to jump on
    filler = " ".join(f"word{i}" for i in range(20))
    m = Matcher(f"start here {filler} it is so")
    grow(m, "start here")
    m.new_utterance()
    grow(m, "it is so")
    assert m.position == 2


def test_reacquire_only_looks_a_limited_distance_ahead():
    from teleprompter.speech.matcher import REACQUIRE_AHEAD
    filler = " ".join(f"filler{i}" for i in range(REACQUIRE_AHEAD + 10))
    m = Matcher(f"opening words {filler} remarkable distant paragraph")
    grow(m, "opening words")
    m.new_utterance()
    grow(m, "remarkable distant paragraph")
    assert m.position == 2   # too far: stays put rather than guessing


def test_reacquire_picks_the_nearest_repeat_and_keeps_following():
    chorus = "remember the deployment pipeline"
    filler = " ".join(f"filler{i}" for i in range(15))
    m = Matcher(f"intro text {filler} {chorus} first {filler} {chorus} second")
    grow(m, "intro text")
    m.new_utterance()
    grow(m, "remember the deployment pipeline first")
    assert m.words[m.position - 1].text == "first"
    assert m.position == 2 + 15 + 5   # the first chorus, not the second


def test_reacquire_then_same_utterance_keeps_growing():
    m = Matcher(SCRIPT)
    grow(m, "good morning everyone")
    m.new_utterance()
    grow(m, "last spring a single release took almost four hours")
    assert m.words[m.position - 1].text == "hours"


def test_chinese_reacquire_needs_four_characters():
    m = Matcher(ZH_SCRIPT)
    grow_chars(m, "对我做了介绍")
    pos = m.position
    m.new_utterance()
    grow_chars(m, "谢谢大")          # three characters: not yet
    assert m.position == pos
    m.new_utterance()
    grow_chars(m, "可以来找我")
    assert ZH_SCRIPT.encode()[:m.words[m.position - 1].end].decode().endswith("找我")


def test_script_words_skip_hidden_ranges():
    text = "one CUE two"
    start = text.index("CUE")
    words = script_words(text, hidden=[(start, start + 3)])
    assert [w.text for w in words] == ["one", "two"]


def test_reset_and_jump_clamp_to_the_script():
    m = Matcher("one two three")
    m.reset(-5)
    assert m.position == 0
    m.jump_to(99)
    assert m.position == 3 and m.finished


def test_word_at_byte_between_and_inside_words():
    m = Matcher("alpha  beta")
    assert m.word_at_byte(5) == 1   # in the gap: the next word
    assert m.word_at_byte(3) == 0   # inside a word: that word
