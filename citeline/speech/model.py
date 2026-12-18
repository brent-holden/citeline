"""Speech recognition models: the catalogue, where they live, how to fetch them.

All models are streaming sherpa-onnx models from the k2-fsa "asr-models"
release, downloaded on demand (never bundled) into
$XDG_DATA_HOME/citeline/models/<id>/.

Each language has a recommended model (fast, dedicated) and possibly
alternatives; "Multilingual (Nemotron 3.5)" covers 35 languages and is the
only option for those without a dedicated model. Sizes were measured from
the release assets; every model here was test-decoded with sherpa-onnx 2.0.4.
"""

import fnmatch
import os
import shutil
import tarfile
import tempfile
import threading
import urllib.request
import zipfile
from dataclasses import dataclass, field

from gi.repository import GLib

from citeline.i18n import _

RELEASES = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"

TRANSDUCER, CTC, KALDI = "transducer", "ctc", "kaldi"

# BCP-47 code -> (native name, English name). Every code here has >= 1 model.
LANGUAGES = {
    "ar": ("العربية", "Arabic"), "bg": ("Български", "Bulgarian"), "cs": ("Čeština", "Czech"),
    "da": ("Dansk", "Danish"), "de": ("Deutsch", "German"), "el": ("Ελληνικά", "Greek"),
    "en": ("English", "English"), "es": ("Español", "Spanish"), "et": ("Eesti", "Estonian"),
    "fi": ("Suomi", "Finnish"), "fr": ("Français", "French"), "he": ("עברית", "Hebrew"),
    "hi": ("हिन्दी", "Hindi"), "hr": ("Hrvatski", "Croatian"), "hu": ("Magyar", "Hungarian"),
    "it": ("Italiano", "Italian"), "ja": ("日本語", "Japanese"), "ko": ("한국어", "Korean"),
    "lt": ("Lietuvių", "Lithuanian"), "lv": ("Latviešu", "Latvian"), "mt": ("Malti", "Maltese"),
    "nl": ("Nederlands", "Dutch"), "no": ("Norsk", "Norwegian"), "pl": ("Polski", "Polish"),
    "pt": ("Português", "Portuguese"), "ro": ("Română", "Romanian"), "ru": ("Русский", "Russian"),
    "sk": ("Slovenčina", "Slovak"), "sl": ("Slovenščina", "Slovenian"), "sv": ("Svenska", "Swedish"),
    "th": ("ไทย", "Thai"), "tr": ("Türkçe", "Turkish"), "uk": ("Українська", "Ukrainian"),
    "vi": ("Tiếng Việt", "Vietnamese"), "zh": ("中文", "Chinese"),
}
DEFAULT_LANGUAGE = "en"


@dataclass(frozen=True)
class ModelSpec:
    id: str
    label: str
    languages: tuple[str, ...]
    archive: str                    # file under RELEASES (.tar.bz2 or .zip)
    download_mb: int
    disk_mb: int
    kind: str                       # TRANSDUCER, CTC or KALDI
    files: dict = field(default_factory=dict)   # role -> path inside the model dir
    keep: tuple[str, ...] = ()      # extra glob patterns to extract (Kaldi dirs)
    license: str = ""
    threads: int = 1
    language_option: bool = False   # multilingual: tell the stream which language
    hotwords: bool = True           # boost the script's rare words (transducers only)

    @property
    def url(self) -> str:
        return RELEASES + self.archive

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(self.files.values())

    def describe(self) -> str:
        return f"{self.label} — {self.download_mb} MB download"


def _transducer(encoder, decoder, joiner, tokens="tokens.txt"):
    return {"encoder": encoder, "decoder": decoder, "joiner": joiner, "tokens": tokens}


ENGLISH_20M = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-en-20M-2023-02-17",
    label="English (Zipformer 20M, fast)", languages=("en",),
    archive="sherpa-onnx-streaming-zipformer-en-20M-2023-02-17.tar.bz2",
    download_mb=122, disk_mb=42, kind=TRANSDUCER,
    files=_transducer("encoder-epoch-99-avg-1.int8.onnx", "decoder-epoch-99-avg-1.int8.onnx",
                      "joiner-epoch-99-avg-1.int8.onnx"),
    license="Apache-2.0",
)

_KROKO = _transducer("encoder.onnx", "decoder.onnx", "joiner.onnx")
_KROKO_LICENSE = "CC-BY-SA 4.0 — Kroko ASR by Banafo"

GERMAN_KROKO = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-de-kroko-2025-08-06",
    label="Deutsch (Kroko)", languages=("de",),
    archive="sherpa-onnx-streaming-zipformer-de-kroko-2025-08-06.tar.bz2",
    download_mb=58, disk_mb=71, kind=TRANSDUCER, files=_KROKO, license=_KROKO_LICENSE,
)
FRENCH_KROKO = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-fr-kroko-2025-08-06",
    label="Français (Kroko)", languages=("fr",),
    archive="sherpa-onnx-streaming-zipformer-fr-kroko-2025-08-06.tar.bz2",
    download_mb=57, disk_mb=71, kind=TRANSDUCER, files=_KROKO, license=_KROKO_LICENSE,
)
SPANISH_KROKO = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-es-kroko-2025-08-06",
    label="Español (Kroko)", languages=("es",),
    archive="sherpa-onnx-streaming-zipformer-es-kroko-2025-08-06.tar.bz2",
    download_mb=124, disk_mb=156, kind=TRANSDUCER, files=_KROKO, license=_KROKO_LICENSE,
)
RUSSIAN_SMALL = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-small-ru-vosk-int8-2025-08-16",
    label="Русский (Zipformer small)", languages=("ru",),
    archive="sherpa-onnx-streaming-zipformer-small-ru-vosk-int8-2025-08-16.tar.bz2",
    download_mb=24, disk_mb=29, kind=TRANSDUCER,
    files=_transducer("encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx"),
    license="Apache-2.0",
)
CHINESE_SMALL = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01",
    label="中文 (Zipformer CTC small)", languages=("zh",),
    archive="sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01.tar.bz2",
    download_mb=21, disk_mb=27, kind=CTC,
    files={"model": "model.int8.onnx", "tokens": "tokens.txt"},
    license="Apache-2.0",
)
CHINESE_ENGLISH = ModelSpec(
    id="sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05",
    label="中文 + English, mixed (X-ASR)", languages=("zh", "en"),
    archive="sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05.tar.bz2",
    download_mb=134, disk_mb=170, kind=TRANSDUCER,
    files=_transducer("encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx"),
    license="Apache-2.0",
)
KOREAN = ModelSpec(
    id="sherpa-onnx-streaming-zipformer-korean-2024-06-16",
    label="한국어 (Zipformer)", languages=("ko",),
    archive="sherpa-onnx-streaming-zipformer-korean-2024-06-16.tar.bz2",
    download_mb=418, disk_mb=132, kind=TRANSDUCER,
    files=_transducer("encoder-epoch-99-avg-1.int8.onnx", "decoder-epoch-99-avg-1.int8.onnx",
                      "joiner-epoch-99-avg-1.int8.onnx"),
    license="no license stated upstream",
)
JAPANESE_VOSK = ModelSpec(
    id="vosk-model-small-ja-0.22-onnx-int8",
    label="日本語 (Vosk small)", languages=("ja",),
    archive="vosk-model-small-ja-0.22-onnx-int8.zip",
    download_mb=39, disk_mb=83, kind=KALDI,
    files={"am": "am/final.int8.onnx", "graph": "graph/HCLr.fst", "words": "graph/words.txt"},
    keep=("am/*", "conf/*", "graph/*", "ivector/*"),
    license="Apache-2.0", threads=2,
)
MULTILINGUAL = ModelSpec(
    id="sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-160ms-int8-2026-06-11",
    label="Multilingual, 35 languages (Nemotron 3.5, large)",
    languages=("ar", "bg", "cs", "da", "de", "el", "en", "es", "et", "fi", "fr", "he", "hi",
               "hr", "hu", "it", "ja", "ko", "lt", "lv", "mt", "nl", "no", "pl", "pt", "ro",
               "ru", "sk", "sl", "sv", "th", "tr", "uk", "vi", "zh"),
    archive="sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-160ms-int8-2026-06-11.tar.bz2",
    download_mb=475, disk_mb=682, kind=TRANSDUCER,
    files=_transducer("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx"),
    license="OpenMDW-1.1 — NVIDIA Nemotron", threads=4, language_option=True,
    hotwords=False,  # already heavy; beam search would cost it more CPU
)

# Order matters: for each language, the first listed model is recommended.
CATALOGUE = (ENGLISH_20M, GERMAN_KROKO, FRENCH_KROKO, SPANISH_KROKO, RUSSIAN_SMALL,
             CHINESE_SMALL, KOREAN, JAPANESE_VOSK, CHINESE_ENGLISH, MULTILINGUAL)
MODELS = {spec.id: spec for spec in CATALOGUE}
SUPPORTED_LANGUAGES = sorted({code for spec in CATALOGUE for code in spec.languages})


def language_name(code: str) -> str:
    native, english = LANGUAGES.get(code, (code, code))
    return native if native == english else f"{native} ({english})"


def models_for(language: str) -> list[ModelSpec]:
    """Models that recognise `language`, recommended first."""
    return [spec for spec in CATALOGUE if language in spec.languages]


def model_for(language: str = DEFAULT_LANGUAGE, model_id: str = "") -> ModelSpec:
    """The chosen model for a language ("" = recommended)."""
    candidates = models_for(language)
    if not candidates:
        raise KeyError(f"no speech model for language {language!r} (supported: {SUPPORTED_LANGUAGES})")
    for spec in candidates:
        if spec.id == model_id:
            return spec
    return candidates[0]


def models_dir() -> str:
    """$CITELINE_MODELS_DIR, else $XDG_DATA_HOME/citeline/models."""
    override = os.environ.get("CITELINE_MODELS_DIR")
    if override:
        return override
    return os.path.join(GLib.get_user_data_dir(), "citeline", "models")


def model_path(spec: ModelSpec) -> str:
    return os.path.join(models_dir(), spec.id)


def is_installed(spec: ModelSpec) -> bool:
    root = model_path(spec)
    return all(os.path.isfile(os.path.join(root, f)) for f in spec.required)


def remove(spec: ModelSpec) -> None:
    shutil.rmtree(model_path(spec), ignore_errors=True)


def _wanted(spec: ModelSpec, relpath: str) -> bool:
    return relpath in spec.required or any(fnmatch.fnmatch(relpath, p) for p in spec.keep)


def _relative(member_name: str) -> str:
    """Path inside the model dir: archives wrap everything in one top folder."""
    parts = member_name.replace("\\", "/").strip("/").split("/")
    return "/".join(parts[1:]) if len(parts) > 1 else parts[0]


def _safe_target(staging: str, relpath: str) -> str:
    target = os.path.realpath(os.path.join(staging, relpath))
    if not target.startswith(os.path.realpath(staging) + os.sep):
        raise OSError(_("unsafe path in model archive: {path}").format(path=relpath))
    return target


def _finish_install(spec: ModelSpec, staging: str) -> None:
    missing = [f for f in spec.required if not os.path.isfile(os.path.join(staging, f))]
    if missing:
        raise OSError(_("model archive is missing {files}").format(files=", ".join(missing)))
    dest = model_path(spec)
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.replace(staging, dest)


def _staging_dir(spec: ModelSpec) -> str:
    parent = os.path.dirname(model_path(spec))
    os.makedirs(parent, exist_ok=True)
    return tempfile.mkdtemp(prefix=".partial-", dir=parent)


def install_from_archive(spec: ModelSpec, archive_file) -> None:
    """Extract the model's files from a .tar.bz2 stream (or seekable .zip)."""
    staging = _staging_dir(spec)
    try:
        if spec.archive.endswith(".zip"):
            with zipfile.ZipFile(archive_file) as zf:
                for info in zf.infolist():
                    rel = _relative(info.filename)
                    if info.is_dir() or not _wanted(spec, rel):
                        continue
                    target = _safe_target(staging, rel)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
        else:
            with tarfile.open(fileobj=archive_file, mode="r|bz2") as tar:
                for member in tar:
                    rel = _relative(member.name)
                    if not member.isfile() or not _wanted(spec, rel):
                        continue
                    target = _safe_target(staging, rel)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, "wb") as out:
                        shutil.copyfileobj(tar.extractfile(member), out)
        _finish_install(spec, staging)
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
    the GLib main loop. Only one download runs per model at a time; later
    callers are attached to the running one.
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
            request = urllib.request.Request(self.spec.url, headers={"User-Agent": "Citeline"})
            with urllib.request.urlopen(request, timeout=30) as response:
                total = int(response.headers.get("Content-Length") or 0)
                stream = _Progress(response, total, self._report)
                if self.spec.archive.endswith(".zip"):
                    # zip needs random access: spool to a temp file first
                    with tempfile.TemporaryFile() as spool:
                        shutil.copyfileobj(stream, spool, 1 << 20)
                        spool.seek(0)
                        install_from_archive(self.spec, spool)
                else:
                    install_from_archive(self.spec, stream)
        except Exception as exc:  # network, disk, bad archive: report, don't crash
            error = str(exc) or exc.__class__.__name__
        GLib.idle_add(self._finish, error)

    def _finish(self, error):
        Download._active.pop(self.spec.id, None)
        for _, on_done in list(self._listeners):
            if on_done:
                on_done(error)
        return GLib.SOURCE_REMOVE
