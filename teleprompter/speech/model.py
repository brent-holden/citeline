"""Speech recognition models: where they live and how to fetch them.

Only English is available today. Each ModelSpec names its language so the
registry can grow to other languages later (see MODELS / model_for()).
"""

import os
import shutil
import tarfile
import tempfile
import threading
import urllib.request
from dataclasses import dataclass

from gi.repository import GLib

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"


@dataclass(frozen=True)
class ModelSpec:
    id: str
    language: str          # BCP-47 code, e.g. "en"
    label: str
    archive: str           # file under RELEASES
    download_mb: int
    encoder: str
    decoder: str
    joiner: str
    tokens: str = "tokens.txt"

    @property
    def files(self) -> tuple[str, ...]:
        return (self.encoder, self.decoder, self.joiner, self.tokens)

    @property
    def url(self) -> str:
        return RELEASES + self.archive


ENGLISH_20M = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-en-20M-2023-02-17",
    language="en",
    label="English (streaming Zipformer, 20M)",
    archive="sherpa-onnx-streaming-zipformer-en-20M-2023-02-17.tar.bz2",
    download_mb=122,
    encoder="encoder-epoch-99-avg-1.int8.onnx",
    decoder="decoder-epoch-99-avg-1.int8.onnx",
    joiner="joiner-epoch-99-avg-1.int8.onnx",
)

MODELS = {ENGLISH_20M.id: ENGLISH_20M}
DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES = sorted({m.language for m in MODELS.values()})  # ["en"]


def model_for(language: str = DEFAULT_LANGUAGE) -> ModelSpec:
    for spec in MODELS.values():
        if spec.language == language:
            return spec
    raise KeyError(f"no speech model for language {language!r} (supported: {SUPPORTED_LANGUAGES})")


def models_dir() -> str:
    """$TELEPROMPTER_MODELS_DIR, else $XDG_DATA_HOME/teleprompter/models."""
    override = os.environ.get("TELEPROMPTER_MODELS_DIR")
    if override:
        return override
    return os.path.join(GLib.get_user_data_dir(), "teleprompter", "models")


def model_path(spec: ModelSpec) -> str:
    return os.path.join(models_dir(), spec.id)


def is_installed(spec: ModelSpec) -> bool:
    root = model_path(spec)
    return all(os.path.isfile(os.path.join(root, f)) for f in spec.files)


def install_from_archive(spec: ModelSpec, archive_file) -> None:
    """Extract just the model files from a .tar.bz2 stream into model_path()."""
    wanted = set(spec.files)
    dest = model_path(spec)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".partial-", dir=os.path.dirname(dest))
    try:
        with tarfile.open(fileobj=archive_file, mode="r|bz2") as tar:
            for member in tar:
                name = os.path.basename(member.name)
                if member.isfile() and name in wanted:
                    src = tar.extractfile(member)
                    with open(os.path.join(staging, name), "wb") as out:
                        shutil.copyfileobj(src, out)
        missing = [f for f in spec.files if not os.path.isfile(os.path.join(staging, f))]
        if missing:
            raise OSError(f"model archive is missing {', '.join(missing)}")
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        os.replace(staging, dest)
    finally:
        if os.path.isdir(staging):
            shutil.rmtree(staging)


class _Progress:
    """File-like wrapper that reports bytes read."""

    def __init__(self, raw, total, report):
        self.raw, self.total, self.report, self.done = raw, total, report, 0

    def read(self, n=-1):
        chunk = self.raw.read(n)
        self.done += len(chunk)
        self.report(self.done, self.total)
        return chunk


class Download:
    """Fetch and install a model on a worker thread.

    on_progress(fraction) and on_done(error_message_or_None) are called on
    the GLib main loop. Only one download runs per model at a time.
    """

    _active: dict[str, "Download"] = {}

    def __init__(self, spec: ModelSpec, on_progress, on_done) -> None:
        self.spec = spec
        self._listeners = [(on_progress, on_done)]
        self._last_pct = -1

    @classmethod
    def start(cls, spec: ModelSpec, on_progress, on_done) -> "Download":
        existing = cls._active.get(spec.id)
        if existing is not None:
            existing._listeners.append((on_progress, on_done))
            return existing
        job = cls(spec, on_progress, on_done)
        cls._active[spec.id] = job
        threading.Thread(target=job._run, daemon=True, name="model-download").start()
        return job

    @classmethod
    def running(cls, spec: ModelSpec) -> bool:
        return spec.id in cls._active

    def _report(self, done, total):
        if not total:
            return
        pct = int(100 * done / total)
        if pct != self._last_pct:
            self._last_pct = pct
            GLib.idle_add(self._emit_progress, done / total)

    def _emit_progress(self, fraction):
        for on_progress, _ in list(self._listeners):
            if on_progress:
                on_progress(fraction)
        return GLib.SOURCE_REMOVE

    def _run(self):
        error = None
        try:
            request = urllib.request.Request(self.spec.url, headers={"User-Agent": "Teleprompter"})
            with urllib.request.urlopen(request, timeout=30) as response:
                total = int(response.headers.get("Content-Length") or 0)
                install_from_archive(self.spec, _Progress(response, total, self._report))
        except Exception as exc:  # network, disk, bad archive: report, don't crash
            error = str(exc) or exc.__class__.__name__
        GLib.idle_add(self._finish, error)

    def _finish(self, error):
        Download._active.pop(self.spec.id, None)
        for _, on_done in list(self._listeners):
            if on_done:
                on_done(error)
        return GLib.SOURCE_REMOVE
