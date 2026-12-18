"""Script model: text of a prompter script, its display form and word count."""

import os

from citeline import markup
from citeline.i18n import _


class ScriptError(Exception):
    """Raised when a script file cannot be read or decoded."""


def file_error(path, reason) -> str:
    """A ScriptError message about a file, e.g. "notes.txt: not valid UTF-8"."""
    # Translators: {file} is a file name or path, {reason} what went wrong
    return _("{file}: {reason}").format(file=path, reason=reason)


class Script:
    """A prompter script: text plus a display name."""

    def __init__(self, text: str, name: str | None = None) -> None:
        self.text = text
        self.name = _("Untitled") if name is None else name

    @property
    def display(self) -> markup.Rendered:
        """The text as shown: markup removed, with formatting spans and sections."""
        return markup.render(self.text)

    @property
    def sections(self) -> list:
        return self.display.sections

    @property
    def word_count(self) -> int:
        """Words to be read aloud: no markup characters, [cues] or bare symbols."""
        return markup.word_count(self.text)

    @classmethod
    def from_file(cls, path: str) -> "Script":
        """Load a UTF-8 script file, or a presentation/document.

        .pptx, .odp, .docx, .odt and .pdf go through
        citeline.importers.load_document; anything else is read as UTF-8
        text. Raises ScriptError (mentioning the path) if the file is
        missing, unreadable, not valid UTF-8, or a document that can't be read.
        """
        from citeline import importers  # imports this module

        if importers.is_document(path):
            return importers.load_document(path)
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError as exc:
            reason = _("not valid UTF-8 ({error})").format(error=exc.reason)
            raise ScriptError(file_error(path, reason)) from exc
        except OSError as exc:
            raise ScriptError(file_error(path, exc.strerror or exc)) from exc
        return cls(text=text, name=os.path.basename(path))
