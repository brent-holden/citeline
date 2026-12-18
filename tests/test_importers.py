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


# --- hostile documents ---------------------------------------------------------------------------

import os  # noqa: E402
import stat  # noqa: E402
import struct  # noqa: E402


def _docx_xml(inner, prolog='<?xml version="1.0"?>'):
    return f'{prolog}<w:document xmlns:w="{W}"><w:body>{inner}</w:body></w:document>'


_ENTITY_PARA = "<w:p><w:r><w:t>&a;</w:t></w:r></w:p>"


def test_utf16_doctype_is_refused(tmp_path):
    """The byte search for <!DOCTYPE missed UTF-16 parts, so entities got expanded."""
    xml = _docx_xml(_ENTITY_PARA, '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "INJECTED">]>')
    path = _write_zip(tmp_path / "u16.docx", {"word/document.xml": xml.encode("utf-16")})
    with pytest.raises(ScriptError, match="DOCTYPE"):
        load_document(path)


def test_doctype_after_a_long_prologue_is_refused(tmp_path):
    # past the 4 KB byte check; a DTD without <!ENTITY (e.g. an external one)
    prolog = '<?xml version="1.0"?><!--' + "x" * 8000 + '--><!DOCTYPE d SYSTEM "file:///etc/passwd">'
    path = _write_zip(tmp_path / "late.docx", {"word/document.xml": _docx_xml("<w:p/>", prolog)})
    with pytest.raises(ScriptError, match="DOCTYPE"):
        load_document(path)


def test_external_entity_in_utf16_never_reads_files(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    prolog = (f'<?xml version="1.0" encoding="UTF-16"?>'
              f'<!DOCTYPE d [<!ENTITY a SYSTEM "file://{secret}">]>')
    path = _write_zip(tmp_path / "xxe.docx", {"word/document.xml": _docx_xml(_ENTITY_PARA, prolog).encode("utf-16")})
    with pytest.raises(ScriptError) as exc:
        load_document(path)
    assert "TOP-SECRET" not in str(exc.value)


def test_billion_laughs_is_refused_in_any_encoding(tmp_path):
    ents = '<!ENTITY a0 "lol">' + "".join(
        f'<!ENTITY a{i} "{("&a%d;" % (i - 1)) * 10}">' for i in range(1, 10))
    for encoding in ("utf-8", "utf-16"):
        xml = _docx_xml("<w:p><w:r><w:t>&a9;</w:t></w:r></w:p>",
                        f'<?xml version="1.0" encoding="{encoding.upper()}"?><!DOCTYPE d [{ents}]>')
        path = _write_zip(tmp_path / f"lol-{encoding}.docx", {"word/document.xml": xml.encode(encoding)})
        with pytest.raises(ScriptError, match="DOCTYPE"):
            load_document(path)


def test_utf16_document_without_dtd_still_opens(tmp_path):
    xml = _docx_xml("<w:p><w:r><w:t>Grüße</w:t></w:r></w:p>", '<?xml version="1.0" encoding="UTF-16"?>')
    path = _write_zip(tmp_path / "ok16.docx", {"word/document.xml": xml.encode("utf-16")})
    assert load_document(path).text == "Grüße\n"


@pytest.mark.parametrize("make", ["docx", "odt", "odt-span"])
def test_deeply_nested_elements_are_an_error_not_a_crash(tmp_path, make):
    """Thousands of nested elements overflowed the recursive walkers (RecursionError)."""
    n = 5000
    if make == "docx":
        inner = "<w:sdt>" * n + "<w:p><w:r><w:t>x</w:t></w:r></w:p>" + "</w:sdt>" * n
        path = _write_zip(tmp_path / "deep.docx", {"word/document.xml": _docx_xml(inner)})
    elif make == "odt":
        path = make_odt(tmp_path / "deep.odt", "<text:section>" * n + "<text:p>x</text:p>" + "</text:section>" * n)
    else:
        path = make_odt(tmp_path / "deep.odt", "<text:p>" + "<text:span>" * n + "x" + "</text:span>" * n + "</text:p>")
    with pytest.raises(ScriptError, match="damaged"):
        load_document(path)


@pytest.mark.parametrize("count, expected", [("x", 1), ("", 1), ("-4", 0), ("3", 3), ("2000000000", importers.MAX_SPACES)])
def test_odt_space_runs_are_parsed_safely(tmp_path, count, expected):
    """text:c="x" raised ValueError; text:c="2000000000" allocated a 2 GB string."""
    path = make_odt(tmp_path / "s.odt", f'<text:p>a<text:s text:c="{count}"/>b</text:p>')
    assert load_document(path).text == "a" + " " * expected + "b\n"


def _corrupt(path, out, edit):
    data = bytearray(open(path, "rb").read())
    edit(data)
    out.write_bytes(bytes(data))
    return str(out)


def _big_docx(tmp_path, compression=zipfile.ZIP_DEFLATED):
    inner = "<w:p><w:r><w:t>hello world</w:t></w:r></w:p>" * 200
    path = tmp_path / "src.docx"
    with zipfile.ZipFile(path, "w", compression) as z:
        z.writestr("word/document.xml", _docx_xml(inner))
    return str(path)


def test_corrupt_compressed_data_is_damaged(tmp_path):
    """zlib.error escaped load_document."""
    def edit(data):
        start = data.index(b"word/document.xml") + len("word/document.xml")
        for i in range(start + 20, start + 60):
            data[i] ^= 0x55

    path = _corrupt(_big_docx(tmp_path), tmp_path / "zc.docx", edit)
    with pytest.raises(ScriptError, match="zc.docx: not a valid Word document"):
        load_document(path)


def test_encrypted_member_is_damaged(tmp_path):
    """RuntimeError ('password required') escaped load_document."""
    def edit(data):
        data[6] |= 1  # local header: encrypted
        data[data.index(b"PK\x01\x02") + 8] |= 1  # central directory too

    path = _corrupt(_big_docx(tmp_path, zipfile.ZIP_STORED), tmp_path / "enc.docx", edit)
    with pytest.raises(ScriptError, match="enc.docx: not a valid Word document"):
        load_document(path)


def test_unknown_compression_method_is_damaged(tmp_path):
    """NotImplementedError escaped load_document."""
    def edit(data):
        data[8] = 99
        data[data.index(b"PK\x01\x02") + 10] = 99

    path = _corrupt(_big_docx(tmp_path, zipfile.ZIP_STORED), tmp_path / "m99.docx", edit)
    with pytest.raises(ScriptError, match="m99.docx: not a valid Word document"):
        load_document(path)


def test_lying_uncompressed_size_is_damaged(tmp_path):
    """A member that inflates past its declared size is cut off, not read whole."""
    def edit(data):
        cd = data.index(b"PK\x01\x02")
        data[cd + 24:cd + 28] = struct.pack("<I", 10)  # central directory file_size
        data[22:26] = struct.pack("<I", 10)             # local header file_size

    path = _corrupt(_big_docx(tmp_path), tmp_path / "lie.docx", edit)
    with pytest.raises(ScriptError, match="lie.docx"):
        load_document(path)


def test_total_decompressed_size_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "MAX_TOTAL_BYTES", 3000)
    slides = [(i, "", "notes " * 50) for i in range(1, 8)]
    path = make_pptx(tmp_path / "many.pptx", slides)
    with pytest.raises(ScriptError, match="too large"):
        load_document(path)


def test_file_size_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "MAX_FILE_BYTES", 100)
    path = make_docx(tmp_path / "big.docx", ["x" * 500])
    with pytest.raises(ScriptError, match="big.docx: file is too large"):
        load_document(path)


def test_relationship_targets_cannot_escape_the_package(tmp_path):
    """Targets are only looked up inside the zip: ../ and absolute paths never touch disk."""
    outside = tmp_path / "outside.xml"
    outside.write_text(_slide_xml("sld", _shape("FROM DISK")))
    path = make_pptx(tmp_path / "deck.pptx", [(1, "", "real notes")])
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["ppt/slides/_rels/slide1.xml.rels"] = _rels([
        ("rId1", REL_NOTES, "../../../../../../../.." + str(outside)),
        ("rId2", REL_NOTES, str(outside)),
        ("rId3", REL_NOTES, "file://" + str(outside)),
    ])
    parts["ppt/_rels/presentation.xml.rels"] = _rels([("rId10", REL_SLIDE, "/" + str(outside))])
    path = _write_zip(tmp_path / "escape.pptx", parts)
    text = load_document(path).text
    assert "FROM DISK" not in text
    assert text == "[Slide 1]\nTitle 1\n"  # numbered fallback, no notes found


def test_external_relationships_are_ignored(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(1, "Slide", "placeholder")])
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    rels = _rels([("rId1", REL_NOTES, "../notesSlides/notesSlide1.xml")])
    parts["ppt/slides/_rels/slide1.xml.rels"] = rels.replace("/>", ' TargetMode="External"/>')
    path = _write_zip(tmp_path / "ext.pptx", parts)
    assert "placeholder" not in load_document(path).text


def test_traversal_member_names_are_never_extracted(tmp_path):
    work = tmp_path / "a" / "b"
    work.mkdir(parents=True)
    path = make_docx(work / "doc.docx", ["hello"])
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("../../evil.txt", "pwned")
        z.writestr("/abs-evil.txt", "pwned")
    assert load_document(path).text == "hello\n"
    assert not (tmp_path / "evil.txt").exists()
    assert sorted(os.listdir(work)) == ["doc.docx"]


def test_symlinked_document_opens_under_the_link_name(tmp_path):
    real = make_docx(tmp_path / "real.docx", ["via link"])
    link = tmp_path / "link.docx"
    link.symlink_to(real)
    s = load_document(str(link))
    assert s.text == "via link\n" and s.name == "link.docx"


def test_directory_with_a_document_extension(tmp_path):
    folder = tmp_path / "folder.docx"
    folder.mkdir()
    with pytest.raises(ScriptError, match="folder.docx"):
        load_document(str(folder))


def test_unreadable_file(tmp_path):
    path = make_docx(tmp_path / "locked.docx", ["x"])
    os.chmod(path, 0)
    try:
        if os.access(path, os.R_OK):  # root (CI containers) reads it anyway
            assert load_document(path).text == "x\n"
        else:
            with pytest.raises(ScriptError, match="locked.docx"):
                load_document(path)
    finally:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def test_text_budget_counts_across_slides(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "MAX_TEXT_CHARS", 300)
    path = make_pptx(tmp_path / "deck.pptx", [(i, "", "word " * 20) for i in range(1, 6)])
    with pytest.raises(ScriptError, match="too much text"):
        load_document(path)


def test_odp_text_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(importers, "MAX_TEXT_CHARS", 100)
    path = make_odp(tmp_path / "deck.odp", [("slide", "say " * 40)])
    with pytest.raises(ScriptError, match="too much text"):
        load_document(path)


def test_odp_and_odt_without_their_body_are_invalid(tmp_path):
    odp = _odf(tmp_path / "x.odp", "application/vnd.oasis.opendocument.presentation", "<office:text/>")
    with pytest.raises(ScriptError, match="not a valid OpenDocument presentation"):
        load_document(odp)
    odt = _write_zip(tmp_path / "x.odt", {"mimetype": "x"})
    with pytest.raises(ScriptError, match="not a valid OpenDocument text"):
        load_document(odt)


def test_pptx_without_slides_is_invalid(tmp_path):
    path = _write_zip(tmp_path / "x.pptx", {"docProps/app.xml": "<x/>"})
    with pytest.raises(ScriptError, match="not a valid PowerPoint"):
        load_document(path)


def test_pptx_notes_link_to_a_missing_part(tmp_path):
    path = make_pptx(tmp_path / "deck.pptx", [(1, "Visible", "gone")])
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist() if "notesSlides" not in n}
    path = _write_zip(tmp_path / "nonotes.pptx", parts)
    assert load_document(path).text == "[Slide 1]\nTitle 1\nVisible\n"


# --- pdftotext, faked -----------------------------------------------------------------------------

@pytest.fixture
def fake_pdftotext(tmp_path, monkeypatch):
    """A pdftotext on PATH whose behaviour the test writes (records its argv)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "pdftotext"
    argv_file = tmp_path / "argv"

    def install(body):
        script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{argv_file}"\n{body}\n')
        script.chmod(0o755)
        return argv_file

    monkeypatch.setenv("PATH", f"{bindir}:{os.environ.get('PATH', '')}")
    monkeypatch.setattr(importers, "_poppler", lambda: None)
    return install


def test_pdftotext_pages_and_argv(tmp_path, fake_pdftotext):
    argv_file = fake_pdftotext(r"printf 'page one\fpage two\f'")
    pdf = tmp_path / "-rf.pdf"  # a leading dash is a file name, not an option
    pdf.write_bytes(b"%PDF-1.4\n")
    assert importers.pdf_backend() == "pdftotext"
    s = load_document(str(pdf))
    assert s.text == "page one\n\npage two\n"
    assert argv_file.read_text().split("\n")[:6] == ["-enc", "UTF-8", "-q", "--", str(pdf), "-"]


def test_pdftotext_failure(tmp_path, fake_pdftotext):
    fake_pdftotext("exit 1")
    pdf = tmp_path / "locked.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ScriptError, match="locked.pdf: can't read this PDF"):
        load_document(str(pdf))


def test_pdftotext_timeout_kills_it(tmp_path, fake_pdftotext, monkeypatch):
    monkeypatch.setattr(importers, "PDFTOTEXT_TIMEOUT_S", 0.3)
    fake_pdftotext("exec sleep 30")
    pdf = tmp_path / "slow.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    import time
    started = time.monotonic()
    with pytest.raises(ScriptError, match="took too long"):
        load_document(str(pdf))
    assert time.monotonic() - started < 10


def test_pdftotext_output_cap(tmp_path, fake_pdftotext, monkeypatch):
    monkeypatch.setattr(importers, "MAX_TEXT_CHARS", 10)
    fake_pdftotext("head -c 1000 /dev/zero | tr '\\0' 'a'")
    pdf = tmp_path / "big.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ScriptError, match="too much text"):
        load_document(str(pdf))


def test_pdftotext_invalid_utf8_is_replaced(tmp_path, fake_pdftotext):
    fake_pdftotext(r"printf 'caf\351 ok'")
    pdf = tmp_path / "latin.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    assert load_document(str(pdf)).text == "caf� ok\n"


def test_pdftotext_that_cannot_run(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    pdf = tmp_path / "x.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(ScriptError, match="can't run pdftotext"):
        importers._read_pdf(str(pdf), "pdftotext")


def test_pdf_backend_preference(monkeypatch):
    monkeypatch.setattr(importers, "_poppler", lambda: object())
    assert importers.pdf_backend() == "poppler"
    monkeypatch.setattr(importers, "_poppler", lambda: None)
    monkeypatch.setattr(importers.shutil, "which", lambda name: None)
    assert importers.pdf_backend() is None
