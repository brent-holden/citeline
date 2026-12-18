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
