"""Speech model registry and installer (no network)."""

import io
import os
import tarfile
import zipfile

import pytest

from teleprompter.speech import model
from teleprompter.speech.model import (
    CATALOGUE, CHINESE_ENGLISH, CHINESE_SMALL, ENGLISH_20M, GERMAN_KROKO, JAPANESE_VOSK,
    LANGUAGES, MULTILINGUAL, SUPPORTED_LANGUAGES, Download, install_from_archive, is_installed,
    language_name, model_for, model_path, models_dir, models_for, remove,
)
from tests.loop import pump_until


@pytest.fixture(autouse=True)
def models_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEPROMPTER_MODELS_DIR", str(tmp_path / "models"))
    return tmp_path


def fake_archive(spec, skip=()):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
        for name in (*spec.required, "README.md", "test_wavs/0.wav"):
            if name in skip:
                continue
            data = f"contents of {name}".encode()
            info = tarfile.TarInfo(f"{spec.id}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    return buf


def fake_zip(spec, extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in (*spec.required, "conf/model.conf", "ivector/final.ie", "README.md", *extra):
            zf.writestr(f"{spec.id}/{name}", f"contents of {name}")
    buf.seek(0)
    return buf


def test_catalogue_is_consistent():
    ids = [spec.id for spec in CATALOGUE]
    assert len(ids) == len(set(ids))
    for spec in CATALOGUE:
        assert spec.archive.startswith(spec.id) and spec.archive.endswith((".tar.bz2", ".zip"))
        assert set(spec.languages) <= set(LANGUAGES), spec.id
        assert spec.required and spec.download_mb > 0 and spec.license
        roles = set(spec.files)
        assert roles == {"transducer": {"encoder", "decoder", "joiner", "tokens"},
                         "ctc": {"model", "tokens"}}.get(spec.kind, roles)
    assert set(SUPPORTED_LANGUAGES) == set(LANGUAGES)  # every listed language has a model


def test_recommended_model_per_language():
    assert model_for() is ENGLISH_20M
    assert model_for("en") is ENGLISH_20M
    assert model_for("de") is GERMAN_KROKO
    assert model_for("zh") is CHINESE_SMALL
    assert model_for("ja") is JAPANESE_VOSK
    assert model_for("it") is MULTILINGUAL  # only the multilingual model speaks Italian
    assert models_for("zh") == [CHINESE_SMALL, CHINESE_ENGLISH, MULTILINGUAL]
    assert models_for("en")[0] is ENGLISH_20M and MULTILINGUAL in models_for("en")


def test_choosing_a_model():
    assert model_for("zh", CHINESE_ENGLISH.id) is CHINESE_ENGLISH
    assert model_for("de", ENGLISH_20M.id) is GERMAN_KROKO  # doesn't speak German: recommended
    assert model_for("de", "no-such-model") is GERMAN_KROKO
    with pytest.raises(KeyError, match="supported"):
        model_for("xx")


def test_language_names():
    assert language_name("en") == "English"
    assert language_name("de") == "Deutsch (German)"
    assert language_name("ja") == "日本語 (Japanese)"


def test_models_dir_override(models_tmp):
    assert models_dir() == str(models_tmp / "models")
    assert model_path(ENGLISH_20M).endswith(ENGLISH_20M.id)


def test_install_extracts_only_model_files():
    assert not is_installed(ENGLISH_20M)
    install_from_archive(ENGLISH_20M, fake_archive(ENGLISH_20M))
    assert is_installed(ENGLISH_20M)
    assert sorted(os.listdir(model_path(ENGLISH_20M))) == sorted(ENGLISH_20M.required)


def test_incomplete_archive_installs_nothing():
    with pytest.raises(OSError, match="missing"):
        install_from_archive(ENGLISH_20M, fake_archive(ENGLISH_20M, skip=(ENGLISH_20M.files["joiner"],)))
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


def test_zip_kaldi_model_keeps_its_directory_tree():
    install_from_archive(JAPANESE_VOSK, fake_zip(JAPANESE_VOSK))
    root = model_path(JAPANESE_VOSK)
    assert is_installed(JAPANESE_VOSK)
    assert os.path.isfile(os.path.join(root, "am", "final.int8.onnx"))
    assert os.path.isfile(os.path.join(root, "conf", "model.conf"))
    assert not os.path.exists(os.path.join(root, "README.md"))  # not needed


def test_archive_paths_cannot_escape_the_model_dir():
    with pytest.raises(OSError, match="unsafe"):
        install_from_archive(JAPANESE_VOSK, fake_zip(JAPANESE_VOSK, extra=("conf/../../../evil",)))
    assert not is_installed(JAPANESE_VOSK)


def test_remove():
    install_from_archive(ENGLISH_20M, fake_archive(ENGLISH_20M))
    remove(ENGLISH_20M)
    assert not is_installed(ENGLISH_20M)
    remove(ENGLISH_20M)  # removing twice is fine


def test_zip_download(models_tmp, monkeypatch):
    served = models_tmp / "served"
    served.mkdir()
    (served / JAPANESE_VOSK.archive).write_bytes(fake_zip(JAPANESE_VOSK).getvalue())
    monkeypatch.setattr(model, "RELEASES", served.as_uri() + "/")
    done = []
    Download.start(JAPANESE_VOSK, None, done.append)
    assert pump_until(lambda: done, timeout_ms=10000)
    assert done == [None] and is_installed(JAPANESE_VOSK)
