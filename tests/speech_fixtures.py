"""Locate the real English model (and its sample clips) for engine tests.

Set TELEPROMPTER_TEST_MODELS to a directory containing the extracted model
archives (CI downloads and caches them; see TEST_MODELS); defaults to
~/.cache/teleprompter/test-models.
"""

import os

import pytest

from teleprompter.speech.model import (
    CHINESE_SMALL, ENGLISH_20M, JAPANESE_VOSK, RUSSIAN_SMALL,
)

# Small models covering every recogniser kind (transducer, CTC, Kaldi) and
# both word- and character-based matching. CI caches exactly these.
TEST_MODELS = (ENGLISH_20M, RUSSIAN_SMALL, CHINESE_SMALL, JAPANESE_VOSK)


def test_models_dir() -> str:
    return os.environ.get("TELEPROMPTER_TEST_MODELS") or os.path.expanduser(
        "~/.cache/teleprompter/test-models")


test_models_dir.__test__ = False  # not a test, despite the name


def require_model(monkeypatch, spec=ENGLISH_20M):
    """Point the app at the test models, or skip if this one (or sherpa-onnx) is absent."""
    from teleprompter.speech.engine import engine_available

    problem = engine_available()
    if problem:
        pytest.skip(problem)
    root = test_models_dir()
    if not all(os.path.isfile(os.path.join(root, spec.id, f)) for f in spec.required):
        pytest.skip(f"test model {spec.id} not found under {root}")
    monkeypatch.setenv("TELEPROMPTER_MODELS_DIR", root)
    return os.path.join(root, spec.id)
