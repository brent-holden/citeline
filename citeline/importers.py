"""Import presentations and documents as prompter scripts.

One entry point, load_document(path) -> Script, chosen by file extension:

- .pptx: each slide's speaker notes, in presentation order, as a section
  starting with a "[Slide N]" line (the speech matcher ignores [...] cues).
  A deck without any notes falls back to the text on the slides.
- .odp: the same, from the presenter notes (presentation:notes).
- .docx / .odt: the document's paragraphs.
- .pdf: the text of each page, via the Poppler GObject bindings if
  installed, else the pdftotext command.

Office formats are read with zipfile and xml.etree only. Everything that can
go wrong (bad zip, bad XML, too much text, no PDF backend) raises ScriptError
with a message fit to show the user.
"""

import lzma
import os
import posixpath
import re
import shutil
import subprocess
import zipfile
import zlib
import xml.etree.ElementTree as ET

from citeline.i18n import N_, _
from citeline.script import Script, ScriptError, file_error

MAX_TEXT_CHARS = 5 * 1024 * 1024        # extracted script text
MAX_FILE_BYTES = 200 * 1024 * 1024      # the document file itself
MAX_MEMBER_BYTES = 64 * 1024 * 1024     # one decompressed XML part
MAX_TOTAL_BYTES = 256 * 1024 * 1024     # all decompressed parts together
PDFTOTEXT_TIMEOUT_S = 60
MAX_SPACES = 64                         # one ODF <text:s text:c="N"/> run of spaces
TOO_MUCH_TEXT = N_("too much text for a script (over 5 MB)")

# Extension -> human-readable kind (in error messages, translated there)
DOCUMENT_TYPES = {
    ".pptx": N_("PowerPoint presentation"),
    ".odp": N_("OpenDocument presentation"),
    ".docx": N_("Word document"),
    ".odt": N_("OpenDocument text"),
    ".pdf": N_("PDF"),
}

MIME_TYPES = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.oasis.opendocument.presentation",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.oasis.opendocument.text",
    "application/pdf",
)

# XML namespaces
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_DRAW = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
_PRES = "{urn:oasis:names:tc:opendocument:xmlns:presentation:1.0}"

_NOTES_REL = "/notesSlide"
_SLIDE_REL = "/slide"


def is_document(path: str) -> bool:
    """True if load_document handles this file's extension."""
    return os.path.splitext(path)[1].lower() in DOCUMENT_TYPES


def load_document(path: str) -> Script:
    """Read a presentation or document file as a Script.

    Raises ScriptError (mentioning the file name) if the type isn't
    supported or the file is missing, damaged, too large or has no text.
    """
    name = os.path.basename(path)
    ext = os.path.splitext(path)[1].lower()
    readers = {
        ".pptx": _read_pptx,
        ".odp": _read_odp,
        ".docx": _read_docx,
        ".odt": _read_odt,
        ".pdf": _read_pdf,
    }
    reader = readers.get(ext)
    if reader is None:
        if ext:
            # Translators: {extension} is e.g. ".xyz"
            reason = _("can't open {extension} files").format(extension=ext)
        else:
            reason = _("can't open files without an extension")
        raise ScriptError(file_error(name, reason))
    try:
        size = os.path.getsize(path)
    except OSError as exc:
        raise ScriptError(file_error(path, exc.strerror or exc)) from exc
    kind = _(DOCUMENT_TYPES[ext])
    if size > MAX_FILE_BYTES:
        raise ScriptError(file_error(name, _("file is too large ({size} MB)").format(
            size=size // (1024 * 1024))))
    try:
        text = reader(path)
    except ScriptError as exc:
        raise ScriptError(file_error(name, exc)) from exc
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error, lzma.LZMAError,
            NotImplementedError, RuntimeError) as exc:
        # zlib/lzma: corrupt compressed data; NotImplementedError: unknown
        # compression method; RuntimeError: an encrypted member, or
        # (RecursionError) elements nested thousands deep
        # Translators: {kind} is e.g. "Word document"
        raise ScriptError(file_error(name, _("not a valid {kind} (damaged file?)").format(kind=kind))) from exc
    except ET.ParseError as exc:
        raise ScriptError(file_error(name, _("the {kind} is damaged ({error})").format(
            kind=kind, error=exc))) from exc
    except OSError as exc:
        raise ScriptError(file_error(path, exc.strerror or exc)) from exc
    text = _tidy(text)
    if len(text) > MAX_TEXT_CHARS:
        raise ScriptError(file_error(name, _(TOO_MUCH_TEXT)))
    if not text.strip():
        raise ScriptError(file_error(name, _("no text found in this {kind}").format(kind=kind)))
    return Script(text=text, name=name)


def _tidy(text: str) -> str:
    """Strip trailing spaces and collapse runs of blank lines."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n") + "\n"


class _TextBudget:
    """Fails once more than MAX_TEXT_CHARS of text has been extracted."""

    def __init__(self) -> None:
        self.used = 0

    def add(self, text: str) -> str:
        self.used += len(text)
        if self.used > MAX_TEXT_CHARS:
            raise ScriptError(_(TOO_MUCH_TEXT))
        return text


# --- zip / XML helpers -----------------------------------------------------------------------


class _NoDoctypeTreeBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ScriptError(_("the file contains unsupported XML (DOCTYPE)"))


class _Package:
    """A zip-based document with bounded, zip-bomb-safe XML reads."""

    def __init__(self, path: str) -> None:
        self.zip = zipfile.ZipFile(path)
        self.names = set(self.zip.namelist())
        self.total = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.zip.close()

    def xml(self, member: str) -> ET.Element | None:
        """Parse a part, or None if the package doesn't have it."""
        if member not in self.names:
            return None
        info = self.zip.getinfo(member)
        if info.file_size > MAX_MEMBER_BYTES:
            raise ScriptError(_("too much text for a script (file contents too large)"))
        # The declared size can lie: read at most the limit + 1 bytes.
        with self.zip.open(info) as f:
            data = f.read(MAX_MEMBER_BYTES + 1)
        if len(data) > MAX_MEMBER_BYTES:
            raise ScriptError(_("too much text for a script (file contents too large)"))
        self.total += len(data)
        if self.total > MAX_TOTAL_BYTES:
            raise ScriptError(_("too much text for a script (file contents too large)"))
        # Office XML never has a DTD; refusing one rules out entity expansion.
        if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data:
            raise ScriptError(_("the file contains unsupported XML (DOCTYPE)"))
        # The byte check misses a DTD in UTF-16 or after a long prologue: the
        # parser itself refuses one as soon as it starts.
        parser = ET.XMLParser(target=_NoDoctypeTreeBuilder())
        parser.feed(data)
        return parser.close()

    def rels(self, part: str) -> dict[str, tuple[str, str]]:
        """Relationships of a part: id -> (type, absolute target member)."""
        folder, base = posixpath.split(part)
        root = self.xml(posixpath.join(folder, "_rels", base + ".rels"))
        out = {}
        if root is None:
            return out
        for rel in root.iter(f"{_PKG_REL}Relationship"):
            if rel.get("TargetMode") == "External":
                continue
            target = rel.get("Target", "")
            if target.startswith("/"):
                member = target.lstrip("/")
            else:
                member = posixpath.normpath(posixpath.join(folder, target))
            out[rel.get("Id", "")] = (rel.get("Type", ""), member)
        return out


def _natural_key(name: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", name)]


def _sections(slides: list[tuple[str, str]], budget: _TextBudget) -> str:
    """Join (notes, slide text) per slide: notes if the deck has any, else slide text."""
    use_notes = any(notes.strip() for notes, _text in slides)
    if not use_notes and not any(text.strip() for _notes, text in slides):
        # e.g. a deck of pictures: markers alone would make an empty script
        raise ScriptError(_("no speaker notes or slide text found in this presentation"))
    parts = []
    for number, (notes, slide_text) in enumerate(slides, start=1):
        body = (notes if use_notes else slide_text).strip()
        # Translators: a cue line (in brackets, so voice follow skips it) before each slide's notes
        marker = _("[Slide {number}]").format(number=number)
        parts.append(budget.add(f"{marker}\n{body}".rstrip()))
    return "\n\n".join(parts)


# --- PowerPoint ------------------------------------------------------------------------------


def _drawingml_paragraphs(element: ET.Element) -> list[str]:
    """Text of each a:p (DrawingML paragraph) under element."""
    paragraphs = []
    for p in element.iter(f"{_A}p"):
        chunks = []
        for node in p.iter():
            if node.tag == f"{_A}t" and node.text:
                chunks.append(node.text)
            elif node.tag == f"{_A}br":
                chunks.append("\n")
        paragraphs.append("".join(chunks))
    return paragraphs


def _placeholder_type(shape: ET.Element) -> str | None:
    ph = shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
    if ph is None:
        return None
    return ph.get("type", "body")  # a placeholder without a type is a body


# Placeholders on a notes page that aren't the notes themselves
_NOTES_CHROME = {"sldImg", "sldNum", "hdr", "ftr", "dt"}


def _pptx_notes_text(root: ET.Element) -> str:
    """The speaker notes: the notes page's text, minus slide image, number etc.

    PowerPoint puts notes in the body placeholder; other tools (LibreOffice
    for one) may write a plain text box instead, so any text shape counts.
    """
    texts = []
    for shape in root.iter(f"{_P}sp"):
        if _placeholder_type(shape) not in _NOTES_CHROME:
            body = shape.find(f"{_P}txBody")
            if body is not None:
                texts.append("\n".join(_drawingml_paragraphs(body)))
    return "\n".join(texts)


def _pptx_slide_text(root: ET.Element) -> str:
    texts = []
    for body in root.iter(f"{_P}txBody"):
        texts.append("\n".join(_drawingml_paragraphs(body)))
    # tables keep their text in a:txBody
    for body in root.iter(f"{_A}txBody"):
        texts.append("\n".join(_drawingml_paragraphs(body)))
    return "\n".join(t for t in texts if t.strip())


def _pptx_slide_order(pkg: _Package) -> list[str]:
    """Slide parts in presentation order (falls back to slideN.xml numbering)."""
    pres = "ppt/presentation.xml"
    root = pkg.xml(pres)
    order = []
    if root is not None:
        rels = pkg.rels(pres)
        for sld in root.iter(f"{_P}sldId"):
            rel = rels.get(sld.get(f"{_R}id", ""))
            if rel and rel[0].endswith(_SLIDE_REL) and rel[1] in pkg.names:
                order.append(rel[1])
    if not order:
        order = sorted(
            (n for n in pkg.names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=_natural_key,
        )
    return order


def _read_pptx(path: str) -> str:
    budget = _TextBudget()
    with _Package(path) as pkg:
        if "ppt/presentation.xml" not in pkg.names and not any(
            n.startswith("ppt/slides/") for n in pkg.names
        ):
            raise ScriptError(_("not a valid PowerPoint presentation"))
        slides = []
        for slide in _pptx_slide_order(pkg):
            root = pkg.xml(slide)
            slide_text = budget.add(_pptx_slide_text(root)) if root is not None else ""
            notes = ""
            for kind, member in pkg.rels(slide).values():
                if kind.endswith(_NOTES_REL):
                    notes_root = pkg.xml(member)
                    if notes_root is not None:
                        notes = budget.add(_pptx_notes_text(notes_root))
                    break
            slides.append((notes, slide_text))
        if not slides:
            raise ScriptError(_("the presentation has no slides"))
        return _sections(slides, _TextBudget())


# --- Word ------------------------------------------------------------------------------------


def _docx_paragraph(p: ET.Element, out: list[str]) -> None:
    """Text of a w:p, excluding paragraphs nested in text boxes (added separately)."""
    chunks = []
    nested = []

    def walk(node):
        for child in node:
            tag = child.tag
            if tag == f"{_W}p":
                nested.append(child)
                continue
            if tag == f"{_W}t" and child.text:
                chunks.append(child.text)
            elif tag == f"{_W}tab":
                chunks.append("\t")
            elif tag in (f"{_W}br", f"{_W}cr"):
                chunks.append("\n")
            elif tag in (f"{_W}delText", f"{_W}instrText"):
                continue
            walk(child)

    walk(p)
    out.append("".join(chunks))
    for child in nested:
        _docx_paragraph(child, out)


def _read_docx(path: str) -> str:
    budget = _TextBudget()
    with _Package(path) as pkg:
        root = pkg.xml("word/document.xml")
        if root is None:
            raise ScriptError(_("not a valid Word document"))
        body = root.find(f"{_W}body")
        paragraphs: list[str] = []

        def collect(node):
            for child in node:
                if child.tag == f"{_W}p":
                    _docx_paragraph(child, paragraphs)
                    budget.add(paragraphs[-1])
                else:
                    collect(child)

        collect(body if body is not None else root)
        return "\n".join(paragraphs)


# --- OpenDocument ----------------------------------------------------------------------------


def _odf_paragraphs(element: ET.Element, skip=()) -> list[str]:
    """Text of each text:p / text:h under element (skipping notes and comments)."""
    out: list[str] = []
    skipped = {f"{_TEXT}note", f"{_OFFICE}annotation", *skip}

    def para_text(p):
        chunks = []

        def walk(node):
            if node.text:
                chunks.append(node.text)
            for child in node:
                tag = child.tag
                if tag in skipped:
                    pass
                elif tag in (f"{_TEXT}p", f"{_TEXT}h"):
                    pending.append(child)
                elif tag == f"{_TEXT}s":
                    try:
                        count = int(child.get(f"{_TEXT}c", "1") or 1)
                    except ValueError:
                        count = 1
                    # bounded: text:c="2000000000" mustn't allocate gigabytes
                    chunks.append(" " * min(count, MAX_SPACES))
                elif tag == f"{_TEXT}tab":
                    chunks.append("\t")
                elif tag == f"{_TEXT}line-break":
                    chunks.append("\n")
                else:
                    walk(child)
                if child.tail:
                    chunks.append(child.tail)

        pending: list[ET.Element] = []
        walk(p)
        out.append("".join(chunks))
        for child in pending:
            para_text(child)

    def find(node):
        for child in node:
            if child.tag in skipped:
                continue
            if child.tag in (f"{_TEXT}p", f"{_TEXT}h"):
                para_text(child)
            else:
                find(child)

    find(element)
    return out


def _read_odt(path: str) -> str:
    with _Package(path) as pkg:
        root = pkg.xml("content.xml")
        text = root.find(f"{_OFFICE}body/{_OFFICE}text") if root is not None else None
        if text is None:
            raise ScriptError(_("not a valid OpenDocument text"))
        return _TextBudget().add("\n".join(_odf_paragraphs(text)))


def _read_odp(path: str) -> str:
    budget = _TextBudget()
    with _Package(path) as pkg:
        root = pkg.xml("content.xml")
        pres = root.find(f"{_OFFICE}body/{_OFFICE}presentation") if root is not None else None
        if pres is None:
            raise ScriptError(_("not a valid OpenDocument presentation"))
        slides = []
        for page in pres.iter(f"{_DRAW}page"):
            notes_el = page.find(f"{_PRES}notes")
            notes = "\n".join(_odf_paragraphs(notes_el)) if notes_el is not None else ""
            slide_text = "\n".join(
                t for t in _odf_paragraphs(page, skip=(f"{_PRES}notes",)) if t.strip()
            )
            budget.add(notes)
            budget.add(slide_text)
            slides.append((notes, slide_text))
        if not slides:
            raise ScriptError(_("the presentation has no slides"))
        return _sections(slides, _TextBudget())


# --- PDF -------------------------------------------------------------------------------------


def _poppler():
    try:
        import gi

        gi.require_version("Poppler", "0.18")
        from gi.repository import Poppler
    except (ImportError, ValueError):
        return None
    return Poppler


def pdf_backend() -> str | None:
    """'poppler', 'pdftotext', or None if PDFs can't be read."""
    if _poppler() is not None:
        return "poppler"
    if shutil.which("pdftotext"):
        return "pdftotext"
    return None


def _read_pdf(path: str, backend: str | None = None) -> str:
    backend = backend or pdf_backend()
    if backend == "poppler":
        return _read_pdf_poppler(path)
    if backend == "pdftotext":
        return _read_pdf_pdftotext(path)
    raise ScriptError(_(
        "opening PDFs needs Poppler: install poppler-glib (or poppler-utils "
        "for the pdftotext command)"
    ))


def _read_pdf_poppler(path: str) -> str:
    from gi.repository import GLib

    Poppler = _poppler()
    try:
        doc = Poppler.Document.new_from_file(GLib.filename_to_uri(os.path.abspath(path)), None)
    except GLib.Error as exc:
        raise ScriptError(_("can't read this PDF ({error})").format(error=exc.message)) from exc
    budget = _TextBudget()
    pages = []
    for i in range(doc.get_n_pages()):
        pages.append(budget.add(doc.get_page(i).get_text() or ""))
    return "\n\n".join(pages)


def _read_pdf_pdftotext(path: str) -> str:
    try:
        proc = subprocess.Popen(
            ["pdftotext", "-enc", "UTF-8", "-q", "--", path, "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise ScriptError(_("can't run pdftotext ({error})").format(error=exc.strerror or exc)) from exc
    try:
        data, _stderr = proc.communicate(timeout=PDFTOTEXT_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.communicate()
        raise ScriptError(_("reading the PDF took too long")) from exc
    if proc.returncode != 0:
        raise ScriptError(_("can't read this PDF (damaged or password-protected?)"))
    if len(data) > MAX_TEXT_CHARS * 4:  # UTF-8: at most 4 bytes per character
        raise ScriptError(_(TOO_MUCH_TEXT))
    text = data.decode("utf-8", errors="replace")
    return "\n\n".join(page for page in text.split("\f"))
