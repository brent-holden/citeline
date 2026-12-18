"""Tests for teleprompter.importers: documents built in-test with zipfile."""

import shutil
import zipfile

import pytest

from teleprompter import importers
from teleprompter.importers import load_document
from teleprompter.script import Script, ScriptError
from teleprompter.speech.matcher import script_words

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
REL_SLIDE = R + "/slide"
REL_NOTES = R + "/notesSlide"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ODF_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"'
)


def _write_zip(path, parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return str(path)


def _rels(rels):
    items = "".join(
        f'<Relationship Id="{rid}" Type="{kind}" Target="{target}"/>' for rid, kind, target in rels
    )
    return f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{PKG}">{items}</Relationships>'


def _paras(text):
    return "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in text.split("\n"))


def _shape(text, ph=None):
    nvpr = f'<p:nvPr><p:ph type="{ph}"/></p:nvPr>' if ph else "<p:nvPr/>"
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="s"/><p:cNvSpPr/>{nvpr}</p:nvSpPr>'
        f"<p:txBody><a:bodyPr/>{_paras(text)}</p:txBody></p:sp>"
    )


def _slide_xml(tag, shapes):
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><p:{tag} xmlns:a="{A}" xmlns:p="{P}" xmlns:r="{R}">'
        f"<p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:{tag}>"
    )


def make_pptx(path, slides):
    """slides: list of (file number, slide text, notes or None) in presentation order."""
    parts = {"[Content_Types].xml": '<?xml version="1.0"?><Types/>'}
    ids, pres_rels = [], []
    for i, (num, text, notes) in enumerate(slides):
        rid = f"rId{i + 10}"
        ids.append(f'<p:sldId id="{256 + i}" r:id="{rid}"/>')
        pres_rels.append((rid, REL_SLIDE, f"slides/slide{num}.xml"))
        parts[f"ppt/slides/slide{num}.xml"] = _slide_xml(
            "sld", _shape(f"Title {num}", "title") + _shape(text)
        )
        if notes is not None:
            parts[f"ppt/slides/_rels/slide{num}.xml.rels"] = _rels(
                [("rId1", REL_NOTES, f"../notesSlides/notesSlide{num}.xml")]
            )
            parts[f"ppt/notesSlides/notesSlide{num}.xml"] = _slide_xml(
                "notes", _shape("", "sldImg") + _shape(notes, "body") + _shape(str(num), "sldNum")
            )
    parts["ppt/presentation.xml"] = (
        f'<?xml version="1.0"?><p:presentation xmlns:p="{P}" xmlns:r="{R}">'
        f'<p:sldIdLst>{"".join(ids)}</p:sldIdLst></p:presentation>'
    )
    parts["ppt/_rels/presentation.xml.rels"] = _rels(pres_rels)
    return _write_zip(path, parts)


def make_docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    return _write_zip(
        path,
        {
            "[Content_Types].xml": '<?xml version="1.0"?><Types/>',
            "word/document.xml": f'<?xml version="1.0"?><w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>',
        },
    )


def _odf(path, mimetype, body):
    content = (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ODF_NS}>'
        f"<office:body>{body}</office:body></office:document-content>"
    )
    return _write_zip(path, {"mimetype": mimetype, "content.xml": content})


def make_odt(path, body):
    return _odf(path, "application/vnd.oasis.opendocument.text", f"<office:text>{body}</office:text>")


def make_odp(path, pages):
    """pages: list of (slide text, notes or None)."""
    xml = ""
    for i, (text, notes) in enumerate(pages, start=1):
        notes_xml = (
            "<presentation:notes><draw:frame><draw:text-box>"
            + "".join(f"<text:p>{line}</text:p>" for line in notes.split("\n"))
            + "</draw:text-box></draw:frame></presentation:notes>"
            if notes is not None
            else ""
        )
        xml += (
            f'<draw:page draw:name="p{i}"><draw:frame><draw:text-box><text:p>{text}</text:p>'
            f"</draw:text-box></draw:frame>{notes_xml}</draw:page>"
        )
    return _odf(
        path,
        "application/vnd.oasis.opendocument.presentation",
        f"<office:presentation>{xml}</office:presentation>",
    )


# --- PowerPoint --------------------------------------------------------------------------------


def test_pptx_uses_notes_one_section_per_slide(tmp_path):
    path = make_pptx(
        tmp_path / "deck.pptx",
        [(1, "Bullet one", "Hello everyone."), (2, "Bullet two", "Second slide notes.\nMore.")],
    )
    s = load_document(path)
    assert s.name == "deck.pptx"
    assert s.text == "[Slide 1]\nHello everyone.\n\n[Slide 2]\nSecond slide notes.\nMore.\n"


def test_pptx_orders_by_presentation_not_filename(tmp_path):
    # presentation order: slide2, slide10, slide1 — not slide1, slide10, slide2
    path = make_pptx(
        tmp_path / "deck.pptx",
        [(2, "", "first"), (10, "", "second"), (1, "", "third")],
    )
    text = load_document(path).text
    assert text.index("first") < text.index("second") < text.index("third")
    assert "[Slide 1]\nfirst" in text and "[Slide 3]\nthird" in text


def test_pptx_without_presentation_xml_orders_numerically(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(10, "", "ten"), (2, "", "two")])
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist() if not n.startswith("ppt/presentation")}
    path = _write_zip(tmp_path / "bare.pptx", parts)
    text = load_document(path).text
    assert text.index("two") < text.index("ten")


def test_pptx_falls_back_to_slide_text_without_notes(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(1, "Alpha point", None), (2, "Beta point", None)])
    text = load_document(path).text
    assert text == "[Slide 1]\nTitle 1\nAlpha point\n\n[Slide 2]\nTitle 2\nBeta point\n"


def test_pptx_without_any_text_is_an_error(tmp_path):
    path = make_pptx(tmp_path / "pictures.pptx", [(1, "", None), (2, "", None)])
    with zipfile.ZipFile(path) as z:  # drop the title placeholders too
        parts = {n: z.read(n) for n in z.namelist()}
    for n in ("ppt/slides/slide1.xml", "ppt/slides/slide2.xml"):
        parts[n] = _slide_xml("sld", "")
    path = _write_zip(tmp_path / "pictures2.pptx", parts)
    with pytest.raises(ScriptError, match="no speaker notes or slide text"):
        load_document(path)


def test_odp_without_any_text_is_an_error(tmp_path):
    path = make_odp(tmp_path / "pics.odp", [("", None)])
    with pytest.raises(ScriptError, match="pics.odp: no speaker notes"):
        load_document(path)


def test_pptx_with_some_notes_keeps_notes_only(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(1, "Slide words", "Spoken words"), (2, "Other", None)])
    text = load_document(path).text
    assert text == "[Slide 1]\nSpoken words\n\n[Slide 2]\n"
    assert "Slide words" not in text


def test_pptx_notes_skip_slide_number_placeholder(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(7, "", "Only notes")])
    assert load_document(path).text == "[Slide 1]\nOnly notes\n"


def test_pptx_notes_in_plain_text_box(tmp_path):
    # LibreOffice can export notes as a text box rather than a body placeholder
    path = make_pptx(tmp_path / "deck.pptx", [(1, "Slide", "placeholder")])
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["ppt/notesSlides/notesSlide1.xml"] = _slide_xml(
        "notes", _shape("", "sldImg") + _shape("From a text box") + _shape("1", "sldNum")
    )
    path = _write_zip(tmp_path / "lo.pptx", parts)
    assert load_document(path).text == "[Slide 1]\nFrom a text box\n"


def test_slide_markers_are_not_spoken_words(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(1, "", "hello there"), (2, "", "general")])
    words = [w.text for w in script_words(load_document(path).text)]
    assert words == ["hello", "there", "general"]


def test_pptx_unicode(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(1, "", "Grüße — 你好 &amp; ¡olé! 🎤")])
    assert "Grüße — 你好 & ¡olé! 🎤" in load_document(path).text


# --- Word / OpenDocument -----------------------------------------------------------------------


def test_docx_paragraphs(tmp_path):
    path = make_docx(tmp_path / "talk.docx", ["First paragraph.", "Second — ünïcode."])
    s = load_document(path)
    assert s.text == "First paragraph.\nSecond — ünïcode.\n"
    assert s.word_count == 4  # the dash is not a word


def test_docx_runs_tabs_and_breaks(tmp_path):
    body = (
        '<w:p><w:r><w:t>Hel</w:t></w:r><w:r><w:t xml:space="preserve">lo </w:t></w:r>'
        "<w:r><w:delText>gone</w:delText><w:t>world</w:t><w:br/><w:t>next</w:t></w:r></w:p>"
    )
    path = _write_zip(
        tmp_path / "x.docx",
        {"word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'},
    )
    assert load_document(path).text == "Hello world\nnext\n"


def test_odt_paragraphs_headings_spaces(tmp_path):
    body = (
        "<text:h>Intro</text:h>"
        '<text:p>One<text:s text:c="2"/>two <text:span>three</text:span>'
        "<text:note><text:note-body><text:p>footnote</text:p></text:note-body></text:note> four</text:p>"
        "<text:list><text:list-item><text:p>Listed 日本</text:p></text:list-item></text:list>"
    )
    text = load_document(make_odt(tmp_path / "doc.odt", body)).text
    assert text == "Intro\nOne  two three four\nListed 日本\n"


def test_odp_prefers_presenter_notes(tmp_path):
    path = make_odp(tmp_path / "deck.odp", [("Slide one", "Say this"), ("Slide two", "Then this")])
    assert load_document(path).text == "[Slide 1]\nSay this\n\n[Slide 2]\nThen this\n"


def test_odp_falls_back_to_slide_text(tmp_path):
    path = make_odp(tmp_path / "deck.odp", [("Slide one", None), ("Slide two", "")])
    assert load_document(path).text == "[Slide 1]\nSlide one\n\n[Slide 2]\nSlide two\n"


# --- errors and limits -------------------------------------------------------------------------


def test_malformed_zip(tmp_path):
    f = tmp_path / "broken.pptx"
    f.write_bytes(b"PK\x03\x04 definitely not a zip")
    with pytest.raises(ScriptError) as e:
        load_document(str(f))
    assert "broken.pptx" in str(e.value)
    assert "PowerPoint" in str(e.value)


def test_malformed_xml(tmp_path):
    path = _write_zip(tmp_path / "bad.docx", {"word/document.xml": "<w:document><unclosed>"})
    with pytest.raises(ScriptError) as e:
        load_document(path)
    assert "bad.docx" in str(e.value)


def test_zip_missing_main_part(tmp_path):
    path = _write_zip(tmp_path / "empty.docx", {"other.xml": "<x/>"})
    with pytest.raises(ScriptError, match="not a valid Word document"):
        load_document(path)


def test_doctype_refused(tmp_path):
    xml = (
        '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]>'
        f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>'
    )
    path = _write_zip(tmp_path / "dtd.docx", {"word/document.xml": xml})
    with pytest.raises(ScriptError, match="DOCTYPE"):
        load_document(path)


def test_oversized_text_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "MAX_TEXT_CHARS", 1000)
    path = make_docx(tmp_path / "big.docx", ["word " * 100] * 5)
    with pytest.raises(ScriptError, match="too much text"):
        load_document(path)


def test_zip_bomb_member_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "MAX_MEMBER_BYTES", 10_000)
    # compresses to almost nothing, expands past the limit
    path = make_docx(tmp_path / "bomb.docx", ["a" * 50_000])
    with pytest.raises(ScriptError, match="too much text"):
        load_document(path)


def test_no_text(tmp_path):
    path = make_docx(tmp_path / "blank.docx", [""])
    with pytest.raises(ScriptError, match="no text"):
        load_document(path)


def test_unsupported_extension(tmp_path):
    f = tmp_path / "deck.key"
    f.write_bytes(b"whatever")
    with pytest.raises(ScriptError, match=r"can't open \.key"):
        load_document(str(f))


def test_missing_file(tmp_path):
    with pytest.raises(ScriptError, match="nope.pptx"):
        load_document(str(tmp_path / "nope.pptx"))


# --- Script.from_file dispatch -----------------------------------------------------------------


def test_from_file_dispatches_documents(tmp_path):
    path = make_pptx(tmp_path / "Deck.PPTX", [(1, "", "notes here")])
    s = Script.from_file(path)
    assert s.name == "Deck.PPTX"
    assert s.text == "[Slide 1]\nnotes here\n"


def test_from_file_text_unchanged(tmp_path):
    f = tmp_path / "plain.txt"
    f.write_text("  keep\n\n\n\nexact  \n", encoding="utf-8")
    assert Script.from_file(str(f)).text == "  keep\n\n\n\nexact  \n"


# --- PDF ---------------------------------------------------------------------------------------


def make_pdf(path, pages):
    import gi

    gi.require_version("Pango", "1.0")
    gi.require_version("PangoCairo", "1.0")
    import cairo
    from gi.repository import Pango, PangoCairo

    surface = cairo.PDFSurface(str(path), 595, 842)
    cr = cairo.Context(surface)
    for text in pages:
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(Pango.FontDescription.from_string("Sans 14"))
        layout.set_text(text, -1)
        cr.move_to(50, 50)
        PangoCairo.show_layout(cr, layout)
        cr.show_page()
    surface.finish()
    return str(path)


def _have_pdf_tools():
    try:
        import cairo  # noqa: F401
    except ImportError:
        return False
    return True


BACKENDS = []
if importers._poppler() is not None:
    BACKENDS.append("poppler")
if shutil.which("pdftotext"):
    BACKENDS.append("pdftotext")


@pytest.mark.skipif(not _have_pdf_tools(), reason="pycairo not installed")
@pytest.mark.skipif(not BACKENDS, reason="neither Poppler typelib nor pdftotext installed")
@pytest.mark.parametrize("backend", BACKENDS or ["none"])
def test_pdf_text(tmp_path, backend):
    path = make_pdf(tmp_path / "talk.pdf", ["Good morning everyone", "Second page Grüße"])
    text = importers._read_pdf(path, backend)
    assert "Good morning everyone" in text
    assert "Second page Grüße" in text
    assert text.index("Good morning") < text.index("Second page")


@pytest.mark.skipif(not _have_pdf_tools() or not BACKENDS, reason="no PDF backend")
def test_pdf_via_load_document(tmp_path):
    path = make_pdf(tmp_path / "talk.pdf", ["Hello from a PDF"])
    s = load_document(path)
    assert s.name == "talk.pdf"
    assert "Hello from a PDF" in s.text


def test_pdf_without_backend(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "pdf_backend", lambda: None)
    f = tmp_path / "x.pdf"
    f.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ScriptError, match="poppler"):
        load_document(str(f))


@pytest.mark.skipif(not BACKENDS, reason="no PDF backend")
@pytest.mark.parametrize("backend", BACKENDS or ["none"])
def test_damaged_pdf(tmp_path, backend):
    f = tmp_path / "junk.pdf"
    f.write_bytes(b"%PDF-1.4\nnot really a pdf")
    with pytest.raises(ScriptError):
        importers._read_pdf(str(f), backend)
