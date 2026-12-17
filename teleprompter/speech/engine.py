"""Streaming speech recognition with sherpa-onnx (imported lazily)."""

import ctypes
import glob
import os
import sys

from teleprompter.speech.model import CTC, KALDI, TRANSDUCER, ModelSpec, model_path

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
                f"sherpa-onnx is not installed ({first}). Install it with: "
                "python3 -m pip install --user sherpa-onnx"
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


class Recognizer:
    """One streaming recognizer over 16 kHz mono float samples.

    feed() returns (transcript_of_current_utterance, utterance_ended).
    Not thread-safe: use it from one thread at a time.
    """

    def __init__(self, spec: ModelSpec, language: str = "", threads: int | None = None) -> None:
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
        if spec.kind == TRANSDUCER:
            self._rec = sherpa.OnlineRecognizer.from_transducer(
                tokens=path["tokens"], encoder=path["encoder"], decoder=path["decoder"],
                joiner=path["joiner"], sample_rate=SAMPLE_RATE, feature_dim=80,
                decoding_method="greedy_search", **common)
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
