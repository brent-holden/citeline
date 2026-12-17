"""Script model: plain text of a prompter script plus its word count."""

import os


class ScriptError(Exception):
    """Raised when a script file cannot be read or decoded."""


class Script:
    """A prompter script: text plus a display name."""

    def __init__(self, text: str, name: str = "Untitled") -> None:
        self.text = text
        self.name = name

    @property
    def word_count(self) -> int:
        """Number of whitespace-separated tokens in the text."""
        return len(self.text.split())

    @classmethod
    def from_file(cls, path: str) -> "Script":
        """Load a UTF-8 script file.

        Raises ScriptError (mentioning the path) if the file is missing,
        unreadable, or not valid UTF-8.
        """
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError as exc:
            raise ScriptError(f"{path}: not valid UTF-8 ({exc.reason})") from exc
        except OSError as exc:
            raise ScriptError(f"{path}: {exc.strerror or exc}") from exc
        return cls(text=text, name=os.path.basename(path))
