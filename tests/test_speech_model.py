"""Speech model registry and installer (no network)."""

import io
import os
import tarfile

import pytest

from teleprompter.speech import model
from teleprompter.speech.model import (
    ENGLISH_20M, SUPPORTED_LANGUAGES, Download, install_from_archive, is_installed,
    model_for, model_path, models_dir,
)
from tests.loop import pump_until


@pytest.fixture(autouse=True)
def models_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEPROMPTER_MODELS_DIR", str(tmp_path / "models"))
    return tmp_path


def fake_archive(spec, skip=()):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        for name in (*spec.files, "README.md", "test_wavs/0.wav"):
            if name in skip:
                continue
            data = f"contents of {name}".encode()
            info = tarfile.TarInfo(f"{spec.id}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


def test_english_only_today():
    assert SUPPORTED_LANGUAGES == ["en"]
    assert model_for("en") is ENGLISH_20M
    assert model_for() is ENGLISH_20M
    with pytest.raises(KeyError, match="supported"):
        model_for("fr")


def test_models_dir_override(models_tmp):
    assert models_dir() == str(models_tmp / "models")
    assert model_path(ENGLISH_20M).endswith(ENGLISH_20M.id)


def test_install_extracts_only_model_files():
    assert not is_installed(ENGLISH_20M)
    install_from_archive(ENGLISH_20M, fake_archive(ENGLISH_20M))
    assert is_installed(ENGLISH_20M)
    assert sorted(os.listdir(model_path(ENGLISH_20M))) == sorted(ENGLISH_20M.files)


def test_incomplete_archive_installs_nothing():
    with pytest.raises(OSError, match="missing"):
        install_from_archive(ENGLISH_20M, fake_archive(ENGLISH_20M, skip=(ENGLISH_20M.joiner,)))
    assert not is_installed(ENGLISH_20M)
    leftovers = os.listdir(models_dir())
    assert leftovers == []


def test_download_reports_progress_and_installs(models_tmp, monkeypatch):
    served = models_tmp / "served"
    served.mkdir()
    (served / ENGLISH_20M.archive).write_bytes(fake_archive(ENGLISH_20M).getvalue())
    monkeypatch.setattr(model, "RELEASES", served.as_uri() + "/")
    progress, done = [], []
    Download.start(ENGLISH_20M, progress.append, done.append)
    assert Download.running(ENGLISH_20M)
    assert pump_until(lambda: done, timeout_ms=10000)
    assert done == [None]
    assert is_installed(ENGLISH_20M)
    assert not Download.running(ENGLISH_20M)


def test_download_failure_is_reported(models_tmp, monkeypatch):
    monkeypatch.setattr(model, "RELEASES", (models_tmp / "nowhere").as_uri() + "/")
    done = []
    Download.start(ENGLISH_20M, None, done.append)
    assert pump_until(lambda: done, timeout_ms=10000)
    assert done[0]  # an error message
    assert not is_installed(ENGLISH_20M)
