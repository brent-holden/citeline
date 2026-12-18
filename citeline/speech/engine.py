"""Streaming speech recognition with sherpa-onnx (imported lazily)."""

import ctypes
import glob
import os
import sys

from citeline.i18n import _
from citeline.speech.model import CTC, KALDI, TRANSDUCER, ModelSpec, model_path

SAMPLE_RATE = 16000


class EngineUnavailable(RuntimeError):
    """sherpa-onnx can't be imported (not installed, or broken install)."""


_sherpa = None


def _preload_native_libs() -> None:
    # pip on Fedora can put sherpa-onnx-core (the .so files) under lib/ and
    # the extension module under lib64/, where its RPATH can't find them.
    # Loading them globally first lets the extension resolve its symbols.
    for entry in sys.path:
        libdir = os.path.join(entry, "sherpa_onnx", "lib")
        for name in ("libonnxruntime.so*", "libsherpa-onnx-c-api.so", "libsherpa-onnx-cxx-api.so"):
            for path in sorted(glob.glob(os.path.join(libdir, name))):
                try:
                    ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


def load_sherpa():
    """Import sherpa_onnx, raising EngineUnavailable with a readable reason."""
    global _sherpa
    if _sherpa is not None:
        return _sherpa
    try:
        import sherpa_onnx
    except ImportError as first:
        _preload_native_libs()
        try:
            import sherpa_onnx
        except ImportError:
            raise EngineUnavailable(
                _("sherpa-onnx is not installed ({error}). Install it with: {command}").format(
                    error=first, command="python3 -m pip install --user sherpa-onnx")
            ) from first
    _sherpa = sherpa_onnx
    return sherpa_onnx


def engine_available() -> str | None:
    """None if speech recognition can run, else the reason it can't."""
    try:
        load_sherpa()
    except EngineUnavailable as exc:
        return str(exc)
    return None


# Hotwords: the script's rare words (names, jargon) get a boost in beam search,
# so "Prynne" comes out as PRYNNE rather than a near miss that won't match.
MAX_HOTWORDS = 100
HOTWORD_MIN_PIECES = 3   # common words are one or two tokens; rare ones split up
HOTWORDS_SCORE = 1.5
BEAM_PATHS = 4


def read_vocab(tokens_path: str) -> set[str]:
    with open(tokens_path, encoding="utf-8") as f:
        return {line.split()[0] for line in f if line.split()}


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (0x3040 <= o <= 0x30FF or 0x3400 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF
            or 0xF900 <= o <= 0xFAFF or 0x0E00 <= o <= 0x0E7F)


def encode_hotword(word: str, vocab: set[str]) -> list[str] | None:
    """Split a word into the model's tokens (greedy longest match), or None.

    Models here use SentencePiece-style tokens with a "▁" word-start marker,
    in either upper or lower case. Scripts written without spaces are left
    out: they're matched per character anyway.
    """
    if not word or any(_is_cjk(c) for c in word):
        return None
    best = None
    for variant in (word.upper(), word.lower(), word):
        s, pieces, i = "▁" + variant, [], 0
        while i < len(s):
            for j in range(len(s), i, -1):
                if s[i:j] in vocab:
                    pieces.append(s[i:j])
                    i = j
                    break
            else:
                pieces = None
                break
        if pieces and (best is None or len(pieces) < len(best)):
            best = pieces
    return best


def pick_hotwords(words, vocab: set[str], limit: int = MAX_HOTWORDS) -> list[str]:
    """Encoded hotwords (token strings) for the script's rare words, most frequent first."""
    from collections import Counter
    counts = Counter()
    encoded = {}
    for raw in words:
        word = "".join(c for c in raw if c.isalnum() or c in "'-").strip("'-")
        if len(word) < 3 or word.isdigit():
            continue
        key = word.casefold()
        if key not in encoded:
            pieces = encode_hotword(word, vocab)
            if not pieces or len(pieces) < HOTWORD_MIN_PIECES:
                encoded[key] = None
                continue
            encoded[key] = " ".join(pieces)
        if encoded[key]:
            counts[key] += 1
    ranked = sorted(counts, key=lambda k: (-counts[k], -len(encoded[k].split()), k))
    return [encoded[k] for k in ranked[:limit]]


class Recognizer:
    """One streaming recognizer over 16 kHz mono float samples.

    feed() returns (transcript_of_current_utterance, utterance_ended).
    Not thread-safe: use it from one thread at a time.
    """

    def __init__(self, spec: ModelSpec, language: str = "", threads: int | None = None,
                 hotwords=()) -> None:
        sherpa = load_sherpa()
        root = model_path(spec)
        path = {role: os.path.join(root, rel) for role, rel in spec.files.items()}
        common = dict(
            num_threads=threads or spec.threads,
            enable_endpoint_detection=True,
            # An utterance ends after this much silence; matching then
            # re-anchors, which keeps transcripts (and alignment work) short.
            rule2_min_trailing_silence=0.8,
        )
        self.hotwords = ""
        if spec.kind == TRANSDUCER:
            boost = pick_hotwords(hotwords, read_vocab(path["tokens"])) \
                if (hotwords and spec.hotwords) else []
            if boost:
                self.hotwords = "/".join(boost)
                common.update(decoding_method="modified_beam_search",
                              max_active_paths=BEAM_PATHS, hotwords_score=HOTWORDS_SCORE)
            else:
                common.update(decoding_method="greedy_search")
            self._rec = sherpa.OnlineRecognizer.from_transducer(
                tokens=path["tokens"], encoder=path["encoder"], decoder=path["decoder"],
                joiner=path["joiner"], sample_rate=SAMPLE_RATE, feature_dim=80, **common)
        elif spec.kind == CTC:
            self._rec = sherpa.OnlineRecognizer.from_zipformer2_ctc(
                tokens=path["tokens"], model=path["model"], sample_rate=SAMPLE_RATE,
                feature_dim=80, **common)
        elif spec.kind == KALDI:
            self._rec = sherpa.OnlineRecognizer.from_kaldi(model_dir=root, **common)
        else:
            raise ValueError(f"unknown model kind {spec.kind!r}")
        self._language = language if spec.language_option else ""
        self._stream = self._new_stream()

    def _new_stream(self):
        stream = None
        if self.hotwords:
            try:
                stream = self._rec.create_stream(hotwords=self.hotwords)
            except (RuntimeError, TypeError, ValueError):
                self.hotwords = ""  # plain beam search still works
        if stream is None:
            stream = self._rec.create_stream()
        if self._language:
            # Multilingual models guess the language otherwise, and guess
            # wrong at the start of an utterance.
            stream.set_option("language", self._language)
        return stream

    def feed(self, samples, sample_rate: int = SAMPLE_RATE) -> tuple[str, bool]:
        self._stream.accept_waveform(sample_rate, samples)
        while self._rec.is_ready(self._stream):
            self._rec.decode_stream(self._stream)
        text = self._rec.get_result(self._stream)
        ended = self._rec.is_endpoint(self._stream)
        if ended:
            self._rec.reset(self._stream)
        return text, ended

    def reset(self) -> None:
        self._rec.reset(self._stream)
