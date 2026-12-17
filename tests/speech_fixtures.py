"""Locate the real English model (and its sample clips) for engine tests.

Set TELEPROMPTER_TEST_MODELS to a directory containing the extracted model
archive (CI downloads and caches it); defaults to
~/.cache/teleprompter/test-models.
"""

import os

import pytest

from teleprompter.speech.model import ENGLISH_20M


def test_models_dir() -> str:
    return os.environ.get("TELEPROMPTER_TEST_MODELS") or os.path.expanduser(
        "~/.cache/teleprompter/test-models")


test_models_dir.__test__ = False  # not a test, despite the name


def require_model(monkeypatch):
    """Point the app at the test model, or skip if it (or sherpa-onnx) is absent."""
    from teleprompter.speech.engine import engine_available

    problem = engine_available()
    if problem:
        pytest.skip(problem)
    root = test_models_dir()
    if not os.path.isfile(os.path.join(root, ENGLISH_20M.id, ENGLISH_20M.encoder)):
        pytest.skip(f"English test model not found under {root}")
    monkeypatch.setenv("TELEPROMPTER_MODELS_DIR", root)
    return os.path.join(root, ENGLISH_20M.id)
