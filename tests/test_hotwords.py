"""Choosing and tokenising hotwords (pure Python; no sherpa-onnx needed)."""

from teleprompter.speech import engine
from teleprompter.speech.model import CATALOGUE, MULTILINGUAL

UPPER = {"▁THE", "▁A", "▁HE", "ST", "ER", "▁P", "RY", "N", "NE", "▁B", "RO", "TH", "EL", "S",
         "▁K", "U", "BE", "R", "NE", "T", "E", "▁CAT", "▁DOG", "'", "▁DON", "▁PRO", "JE", "C"}
LOWER = {p.lower() for p in UPPER}


def test_encode_greedy_longest_match():
    assert engine.encode_hotword("Prynne", UPPER) == ["▁P", "RY", "N", "NE"]
    assert engine.encode_hotword("hester", UPPER) == ["▁HE", "ST", "ER"]


def test_encode_lowercase_vocab():
    assert engine.encode_hotword("Hester", LOWER) == ["▁he", "st", "er"]


def test_encode_unknown_characters():
    assert engine.encode_hotword("Zoë", UPPER) is None
    assert engine.encode_hotword("", UPPER) is None


def test_cjk_words_are_left_out():
    assert engine.encode_hotword("北京", {"▁北", "京", "▁北京"}) is None
    assert engine.encode_hotword("東京", {"▁東京"}) is None


def test_pick_keeps_rare_words_most_frequent_first():
    words = "The cat. The dog, Hester! Prynne Prynne the cat Kubernetes".split()
    picked = engine.pick_hotwords(words, UPPER)
    assert picked[0] == "▁P RY N NE"          # twice
    assert "▁HE ST ER" in picked
    assert all(len(p.split()) >= engine.HOTWORD_MIN_PIECES for p in picked)
    assert not any(p in ("▁CAT", "▁DOG", "▁THE") for p in picked)  # common: one token


def test_pick_dedupes_case_and_punctuation():
    picked = engine.pick_hotwords(["Hester,", "HESTER", "hester."], UPPER)
    assert picked == ["▁HE ST ER"]


def test_pick_skips_short_words_and_numbers():
    assert engine.pick_hotwords(["he", "1234", "--"], UPPER | {"▁1", "2", "3", "4"}) == []


def test_pick_limit():
    vocab = {"▁X"} | {chr(c) for c in range(ord("A"), ord("Z") + 1)}
    words = ["x" + "".join(chr(ord("A") + (i // 26 ** k) % 26) for k in range(3)) for i in range(300)]
    assert len(engine.pick_hotwords(words, vocab, limit=50)) == 50


def test_read_vocab(tmp_path):
    p = tmp_path / "tokens.txt"
    p.write_text("<blk> 0\n▁THE 1\nS 2\n\n", encoding="utf-8")
    assert engine.read_vocab(str(p)) == {"<blk>", "▁THE", "S"}


def test_catalogue_hotword_flags():
    assert MULTILINGUAL.hotwords is False
    assert all(spec.hotwords for spec in CATALOGUE if spec is not MULTILINGUAL)


# --- audit: tokenizer case handling and selection ------------------------------------------

def test_encode_mixed_case_vocab_uses_the_words_own_case():
    vocab = {"▁Pr", "yn", "ne", "▁PRY", "NNE"}
    # upper case is tried first and wins only if it's at least as short
    assert engine.encode_hotword("Prynne", vocab) == ["▁PRY", "NNE"]
    assert engine.encode_hotword("Prynne", {"▁Pr", "yn", "ne"}) == ["▁Pr", "yn", "ne"]


def test_encode_prefers_the_fewest_pieces_across_cases():
    vocab = {"▁H", "E", "S", "T", "R", "▁he", "ster"}
    assert engine.encode_hotword("Hester", vocab) == ["▁he", "ster"]


def test_pick_ties_break_by_pieces_then_alphabet():
    vocab = UPPER | {"▁Z", "A", "B"}
    picked = engine.pick_hotwords(["zab", "Prynne", "Hester", "Kubernetes"], vocab)
    # all said once: more pieces first, then alphabetical (hester < zab)
    assert picked == ["▁K U BE R NE T E S", "▁P RY N NE", "▁HE ST ER", "▁Z A B"]
    # frequency still beats length
    assert engine.pick_hotwords(["zab", "zab", "Kubernetes"], vocab)[0] == "▁Z A B"


def test_pick_keeps_apostrophes_and_hyphens_inside_words():
    vocab = UPPER | {"-"}
    words = ["'Prynne's'", "--Hester--"]
    picked = engine.pick_hotwords(words, vocab)
    assert "▁P RY N NE ' S" in picked     # possessive kept, outer quotes stripped
    assert "▁HE ST ER" in picked


def test_pick_default_limit_is_max_hotwords():
    vocab = {"▁X"} | {chr(c) for c in range(ord("A"), ord("Z") + 1)}
    words = ["x" + "".join(chr(ord("A") + (i // 26 ** k) % 26) for k in range(3)) for i in range(300)]
    assert len(engine.pick_hotwords(words, vocab)) == engine.MAX_HOTWORDS


def test_pick_ignores_words_it_cannot_encode():
    assert engine.pick_hotwords(["Zoë", "北京大学", "Prynne"], UPPER) == ["▁P RY N NE"]


# --- Recognizer configuration, with a fake sherpa-onnx ---------------------------------------

class FakeStream:
    def __init__(self, hotwords=None):
        self.hotwords, self.options = hotwords, {}

    def set_option(self, key, value):
        self.options[key] = value


class FakeOnlineRecognizer:
    made = []

    def __init__(self, kind, kwargs, reject_hotwords=False):
        self.kind, self.kwargs, self.reject_hotwords = kind, kwargs, reject_hotwords
        self.resets = 0
        FakeOnlineRecognizer.made.append(self)

    @classmethod
    def from_transducer(cls, **kw):
        return cls("transducer", kw, reject_hotwords=FakeSherpa.reject_hotwords)

    @classmethod
    def from_zipformer2_ctc(cls, **kw):
        return cls("ctc", kw)

    @classmethod
    def from_kaldi(cls, **kw):
        return cls("kaldi", kw)

    def create_stream(self, hotwords=None):
        if hotwords is not None and self.reject_hotwords:
            raise RuntimeError("hotwords not supported")
        return FakeStream(hotwords)

    def reset(self, stream):
        self.resets += 1


class FakeSherpa:
    OnlineRecognizer = FakeOnlineRecognizer
    reject_hotwords = False


import pytest  # noqa: E402


@pytest.fixture
def fake_sherpa(monkeypatch, tmp_path):
    from teleprompter.speech.model import ENGLISH_20M
    monkeypatch.setattr(engine, "_sherpa", FakeSherpa)
    monkeypatch.setattr(FakeSherpa, "reject_hotwords", False)
    FakeOnlineRecognizer.made.clear()
    monkeypatch.setenv("TELEPROMPTER_MODELS_DIR", str(tmp_path))
    root = tmp_path / ENGLISH_20M.id
    root.mkdir()
    (root / "tokens.txt").write_text("\n".join(f"{t} {i}" for i, t in enumerate(sorted(UPPER))),
                                     encoding="utf-8")
    return tmp_path


def test_recognizer_boosts_rare_words_with_beam_search(fake_sherpa):
    from teleprompter.speech.model import ENGLISH_20M
    rec = engine.Recognizer(ENGLISH_20M, hotwords=["Prynne", "the", "Hester"])
    assert rec.hotwords == "▁P RY N NE/▁HE ST ER"
    kw = FakeOnlineRecognizer.made[-1].kwargs
    assert kw["decoding_method"] == "modified_beam_search"
    assert kw["max_active_paths"] == engine.BEAM_PATHS
    assert rec._stream.hotwords == rec.hotwords


def test_recognizer_without_rare_words_uses_greedy_search(fake_sherpa):
    from teleprompter.speech.model import ENGLISH_20M
    rec = engine.Recognizer(ENGLISH_20M, hotwords=["the", "cat"])
    assert rec.hotwords == ""
    assert FakeOnlineRecognizer.made[-1].kwargs["decoding_method"] == "greedy_search"
    assert rec._stream.hotwords is None


def test_recognizer_falls_back_when_the_stream_rejects_hotwords(fake_sherpa, monkeypatch):
    from teleprompter.speech.model import ENGLISH_20M
    monkeypatch.setattr(FakeSherpa, "reject_hotwords", True)
    rec = engine.Recognizer(ENGLISH_20M, hotwords=["Prynne"])
    assert rec.hotwords == "" and rec._stream.hotwords is None


def test_multilingual_model_tells_the_stream_its_language(fake_sherpa):
    from teleprompter.speech.model import MULTILINGUAL
    rec = engine.Recognizer(MULTILINGUAL, "de", hotwords=["Kubernetes"])
    assert rec._stream.options == {"language": "de"}
    assert rec.hotwords == ""                       # never boosted
    assert FakeOnlineRecognizer.made[-1].kwargs["num_threads"] == MULTILINGUAL.threads


def test_dedicated_models_ignore_the_language_option(fake_sherpa):
    from teleprompter.speech.model import ENGLISH_20M
    rec = engine.Recognizer(ENGLISH_20M, "en", threads=3)
    assert rec._stream.options == {}
    assert FakeOnlineRecognizer.made[-1].kwargs["num_threads"] == 3


def test_unknown_model_kind_is_rejected(fake_sherpa):
    import dataclasses
    from teleprompter.speech.model import ENGLISH_20M
    with pytest.raises(ValueError, match="unknown model kind"):
        engine.Recognizer(dataclasses.replace(ENGLISH_20M, kind="whisper"))


def test_engine_unavailable_reason(monkeypatch):
    import builtins
    monkeypatch.setattr(engine, "_sherpa", None)
    monkeypatch.setattr(engine, "_preload_native_libs", lambda: None)
    real_import = builtins.__import__

    def no_sherpa(name, *args, **kw):
        if name == "sherpa_onnx":
            raise ImportError("No module named 'sherpa_onnx'")
        return real_import(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", no_sherpa)
    monkeypatch.delitem(__import__("sys").modules, "sherpa_onnx", raising=False)
    reason = engine.engine_available()
    assert reason and "pip install --user sherpa-onnx" in reason
