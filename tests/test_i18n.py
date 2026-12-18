"""Interface translation: strings go through gettext, and po/citeline.pot is current."""

import ast
import gettext
import importlib
import os
import pathlib
import pkgutil
import re
import shutil
import subprocess

import pytest

import citeline
from citeline import i18n
from tests.display_check import have_display

REPO = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = REPO / "citeline"
PO = REPO / "po"
KEYWORDS = ("_", "N_", "ngettext")
PLACEHOLDER = re.compile(r"(?<!\{)\{([^{}]*)\}(?!\})")

needs_display = pytest.mark.skipif(not have_display(), reason="no display")


class Marked(gettext.NullTranslations):
    """A fake language: every translated string comes back in ‹guillemets›."""

    def gettext(self, message):
        return f"‹{message}›"

    def ngettext(self, singular, plural, n):
        return f"‹{singular if n == 1 else plural}›"


@pytest.fixture
def marked():
    i18n.install(Marked())
    yield
    i18n.install(gettext.NullTranslations())


def marked_text(text) -> bool:
    return text.startswith("‹") and text.endswith("›")


# --- the package ----------------------------------------------------------------------

def test_every_module_imports():
    names = [m.name for m in pkgutil.walk_packages(citeline.__path__, "citeline.")]
    assert "citeline.i18n" in names and "citeline.speech.listener" in names
    for name in names:
        try:
            importlib.import_module(name)
        except ValueError as exc:
            # GStreamer is optional (the deb only recommends it): the modules
            # that need it may not import without its typelib, nothing else.
            if "Gst" not in str(exc) or _have_gst():
                raise


def _have_gst() -> bool:
    import gi

    try:
        gi.require_version("Gst", "1.0")
    except ValueError:
        return False
    return True


def test_untranslated_is_english():
    assert i18n._("Start") == "Start"
    assert i18n.ngettext("{n} file", "{n} files", 2) == "{n} files"
    assert i18n.N_("Start") == "Start"


def test_a_compiled_catalog_is_used(tmp_path, monkeypatch):
    msgfmt = shutil.which("msgfmt")
    if msgfmt is None:
        pytest.skip("msgfmt isn't installed")
    po = tmp_path / "xx.po"
    po.write_text('msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n'
                  '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
                  'msgid "Start"\nmsgstr "Démarrer"\n', encoding="utf-8")
    messages = tmp_path / "locale" / "xx" / "LC_MESSAGES"
    messages.mkdir(parents=True)
    subprocess.run([msgfmt, "-o", str(messages / "citeline.mo"), str(po)], check=True)
    monkeypatch.setenv("CITELINE_LOCALEDIR", str(tmp_path / "locale"))
    monkeypatch.setenv("LANGUAGE", "xx")
    try:
        assert i18n.find_localedir() == str(tmp_path / "locale")
        i18n.init()
        assert i18n._("Start") == "Démarrer"
        assert i18n._("Stop") == "Stop"  # untranslated: English
    finally:
        i18n.install(gettext.NullTranslations())


def test_no_catalog_falls_back_to_english(monkeypatch, tmp_path):
    monkeypatch.setenv("CITELINE_LOCALEDIR", str(tmp_path))
    monkeypatch.setenv("LANGUAGE", "xx")
    try:
        i18n.init(str(tmp_path))
        assert i18n._("Start") == "Start"
    finally:
        i18n.install(gettext.NullTranslations())


# --- the UI goes through _() ------------------------------------------------------------

@needs_display
def test_main_window_strings_are_translated(marked, tmp_path):
    from citeline.window import MainWindow

    w = MainWindow(settings_path=str(tmp_path / "s.ini"))
    assert w.start_button.get_label() == "‹Start›"
    assert marked_text(w.editor_speed_label.get_text())  # "{wpm} wpm"
    assert w.editor_speed_label.get_text() == f"‹{w.settings.get('default_wpm')} wpm›"
    assert w.menu_button.get_tooltip_text() == "‹Main Menu›"
    labels = [w.main_menu.get_item_link(0, "section").get_item_attribute_value(i, "label", None)
              .get_string() for i in range(3)]
    assert labels == ["‹_Settings›", "‹_Keyboard Shortcuts›", "‹_About Citeline›"]
    for button in w.mode_buttons.values():
        assert marked_text(button.get_child().get_label())
        assert marked_text(button.get_tooltip_text())
    w.destroy()


@needs_display
def test_prompter_strings_are_translated(marked, tmp_path):
    from citeline.script import Script
    from citeline.window import MainWindow

    w = MainWindow(settings_path=str(tmp_path / "s.ini"), script=Script("one two three"))
    assert w.wpm_label.get_text() == f"‹{int(w.controller.wpm)} wpm›"
    assert w.play_button.get_tooltip_text() == "‹Play/Pause (Space)›"
    assert w.sections_button.get_tooltip_text() == "‹Sections (PgUp/PgDn)›"
    assert w.header_title.get_subtitle() == "‹Untitled›"  # a script without a name
    w.destroy()


@needs_display
def test_settings_dialog_strings_are_translated(marked, tmp_path):
    from citeline.settings import SettingsStore
    from citeline.settings_dialog import SettingsDialog

    d = SettingsDialog(SettingsStore(path=str(tmp_path / "s.ini")))
    assert d.get_title() == "‹Settings›"
    assert d.countdown_switch.get_title() == "‹3-second countdown before scrolling›"
    assert d.language_row.get_title() == "‹Language›"
    modes = [d.scroll_mode_drop.get_model().get_string(i) for i in range(3)]
    assert modes == ["‹Fixed speed›", "‹While I talk›", "‹Follow my words›"]
    # Composite strings are built from whole translated sentences, never pieces.
    assert marked_text(d.shortcuts_row.get_subtitle())
    assert marked_text(d.model_row.get_subtitle())


@needs_display
def test_shortcuts_dialog_strings_are_translated(marked):
    from citeline.shortcuts_dialog import build_shortcuts_dialog

    dialog = build_shortcuts_dialog()
    titles = [s.get_title() for s in dialog.sections]
    assert titles == ["‹Editor›", "‹Prompter›", "‹System-wide›"]
    for section in dialog.sections:
        for i in range(section.get_n_items()):
            title = section.get_item(i).get_title()
            assert marked_text(title) and not title.startswith("‹‹"), title  # once, not twice


@needs_display
def test_tray_menu_and_dropdown_strings_are_translated(marked, monkeypatch, tmp_path):
    from citeline import tray
    from citeline.application import MENU_QUIT, MENU_SHOW, Application
    from citeline.dropdown import DropdownWindow
    from citeline.settings import SettingsStore

    class FakeTray:
        def __init__(self, app_id, title, icon_name, menu, **_kwargs):
            self.menu = menu

    monkeypatch.setattr(tray, "Tray", FakeTray)
    app = Application(settings=SettingsStore(path=str(tmp_path / "s.ini")), use_tray=False)
    app._start_tray()
    app.release()
    labels = {item.id: item.label for item in app.tray.menu.items if item.label != tray.SEPARATOR}
    assert labels[MENU_SHOW] == "‹Show Prompter›" and labels[MENU_QUIT] == "‹Quit›"
    assert all(marked_text(label) for label in labels.values())

    d = DropdownWindow(SettingsStore(path=str(tmp_path / "d.ini")))
    assert d.faster_button.get_tooltip_text() == "‹Faster (Up)›"
    assert d.wpm_label.get_text() == f"‹{int(d.controller.wpm)} wpm›"
    d.destroy()


def test_errors_and_statuses_are_translated(marked, tmp_path):
    from citeline import voice_follow
    from citeline.script import Script, ScriptError
    from citeline.session import format_duration

    with pytest.raises(ScriptError) as info:
        Script.from_file(str(tmp_path / "missing.txt"))
    assert marked_text(str(info.value))  # "{file}: {reason}"
    assert Script("text").name == "‹Untitled›"
    assert i18n._(voice_follow.NOT_MATCHING) == f"‹{voice_follow.NOT_MATCHING}›"
    assert format_duration(65) == "1:05"  # numbers aren't words


# --- the template ----------------------------------------------------------------------------

def source_files() -> list[pathlib.Path]:
    return sorted(p for p in PACKAGE.rglob("*.py") if p.name != "i18n.py")


def keyword_calls(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in KEYWORDS:
            yield node


def potfiles() -> list[str]:
    lines = (PO / "POTFILES.in").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def test_potfiles_lists_every_file_with_strings():
    marked_files = {str(p.relative_to(REPO)) for p in source_files()
                    if any(keyword_calls(ast.parse(p.read_text(encoding="utf-8"))))}
    assert marked_files == set(potfiles())


def parse_po(text: str) -> list[dict]:
    """Entries of a .po/.pot: {"msgid", "msgid_plural", "msgstr"/"msgstr[n]", "flags"}."""
    entries, entry, key = [], {}, None
    for line in text.splitlines() + [""]:
        line = line.strip()
        if not line:
            if "msgid" in entry:
                entries.append(entry)
            entry, key = {}, None
        elif line.startswith("#,"):
            entry["flags"] = {f.strip() for f in line[2:].split(",")}
        elif line.startswith("#"):
            continue
        elif line.startswith('"'):
            entry[key] += ast.literal_eval(line)
        else:
            key, _space, value = line.partition(" ")
            entry[key] = ast.literal_eval(value)
    return [e for e in entries if e["msgid"]]  # minus the header


def msgids(text: str) -> set:
    return {(e["msgid"], e.get("msgid_plural")) for e in parse_po(text)}


def test_pot_is_up_to_date(tmp_path):
    xgettext = shutil.which("xgettext")
    if xgettext is None:
        pytest.skip("xgettext isn't installed")
    out = tmp_path / "fresh.pot"
    subprocess.run([xgettext, "--language=Python", "--from-code=UTF-8", "--keyword=_",
                    "--keyword=N_", "--keyword=ngettext:1,2", "--add-comments=Translators",
                    "-o", str(out), *potfiles()], cwd=REPO, check=True,
                   stderr=subprocess.DEVNULL)  # gettext 1.0's git date warnings
    committed = msgids((PO / "citeline.pot").read_text(encoding="utf-8"))
    fresh = msgids(out.read_text(encoding="utf-8"))
    assert committed == fresh, (
        f"po/citeline.pot is stale: run scripts/update-pot.sh "
        f"(new: {sorted(fresh - committed)[:5]}, gone: {sorted(committed - fresh)[:5]})")
    assert len(fresh) > 150


def test_linguas_lists_the_translations():
    langs = [line.strip() for line in (PO / "LINGUAS").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    assert sorted(langs) == sorted(p.stem for p in PO.glob("*.po"))


# --- format placeholders ------------------------------------------------------------------------

def placeholders(text: str) -> set:
    return set(PLACEHOLDER.findall(text))


def test_marked_strings_are_literals():
    """xgettext only sees literal strings: no f-strings or concatenation inside _()."""
    for path in source_files():
        for call in keyword_calls(ast.parse(path.read_text(encoding="utf-8"))):
            literal = call.func.id != "_" or isinstance(call.args[0], ast.Constant)
            if call.func.id == "_" and not literal:
                # _(CONSTANT) translates an N_()-marked constant: never an f-string
                assert not isinstance(call.args[0], (ast.JoinedStr, ast.BinOp)), (
                    f"{path.name}:{call.lineno}")
                continue
            for arg in call.args[:2 if call.func.id == "ngettext" else 1]:
                assert isinstance(arg, ast.Constant) and isinstance(arg.value, str), (
                    f"{path.name}:{call.lineno}: {call.func.id}() needs a literal string")


def test_placeholders_are_named_and_match_format_arguments():
    """{name} placeholders (translators may reorder them), filled by .format(name=...)."""
    checked = 0
    for path in source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in keyword_calls(tree):
            for arg in call.args[:2]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    for name in placeholders(arg.value):
                        assert name.isidentifier(), (
                            f"{path.name}:{call.lineno}: use a named placeholder, not {{{name}}}")
                    assert "%(" not in arg.value and "%s" not in arg.value, (
                        f"{path.name}:{call.lineno}: use {{name}} placeholders, not %")
        for node in ast.walk(tree):
            # _("…{a}…").format(a=…) / ngettext(…).format(…)
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "format" and isinstance(node.func.value, ast.Call)):
                continue
            inner = node.func.value
            if not (isinstance(inner.func, ast.Name) and inner.func.id in ("_", "ngettext")):
                continue
            strings = [a.value for a in inner.args[:2]
                       if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if not strings:
                continue  # _(CONSTANT).format(...): checked against the constant below
            assert not node.args, f"{path.name}:{node.lineno}: format() with positional arguments"
            given = {k.arg for k in node.keywords}
            for text in strings:
                assert placeholders(text) == given, (
                    f"{path.name}:{node.lineno}: {text!r} formatted with {sorted(given)}")
            checked += 1
    assert checked > 30


def test_marked_constants_format_with_their_placeholders():
    from citeline import voice_follow

    assert placeholders(voice_follow.HEARD_NOTHING) == {"mic"}
    assert voice_follow.HEARD_NOTHING.format(mic="USB mic")
    assert placeholders(voice_follow.NOT_MATCHING) == set()


def test_translations_keep_the_placeholders():
    """Each po/<lang>.po (none yet) has the same placeholders as the English."""
    for po in sorted(PO.glob("*.po")):
        for entry in parse_po(po.read_text(encoding="utf-8")):
            english = placeholders(entry["msgid"]) | placeholders(entry.get("msgid_plural", ""))
            for key, value in entry.items():
                if key.startswith("msgstr") and value and "fuzzy" not in entry.get("flags", ()):
                    assert placeholders(value) <= english and (
                        "msgid_plural" in entry or placeholders(value) == english), (
                        f"{po.name}: {entry['msgid']!r} -> {value!r}")


def test_pot_marks_brace_formats():
    """xgettext flags {name} strings as python-brace-format, so msgfmt --check catches typos."""
    entries = parse_po((PO / "citeline.pot").read_text(encoding="utf-8"))
    with_braces = [e for e in entries if placeholders(e["msgid"])]
    assert with_braces
    assert all("python-brace-format" in e.get("flags", ()) for e in with_braces), [
        e["msgid"] for e in with_braces if "python-brace-format" not in e.get("flags", ())]


def test_update_script_exists():
    script = REPO / "scripts" / "update-pot.sh"
    assert os.access(script, os.X_OK)
    text = script.read_text(encoding="utf-8")
    assert "--keyword=ngettext:1,2" in text and "msgmerge" in text
