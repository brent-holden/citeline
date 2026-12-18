"""Remembering scripts: the editor's draft and recently opened files.

Both live under $XDG_DATA_HOME/teleprompter (~/.local/share/teleprompter):
draft.txt is whatever was last in the editor, recent.json the most recently
opened script files (newest first).
"""

import json
import os

MAX_RECENT = 10


def data_dir() -> str:
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "teleprompter")


def _write_atomic(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


# --- draft ----------------------------------------------------------------------------------

def draft_path() -> str:
    return os.path.join(data_dir(), "draft.txt")


def load_draft() -> str:
    try:
        with open(draft_path(), encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ""


def save_draft(text: str) -> None:
    """Remember the editor text; an empty editor forgets the draft."""
    try:
        if text.strip():
            _write_atomic(draft_path(), text)
        elif os.path.exists(draft_path()):
            os.remove(draft_path())
    except OSError:
        pass  # a read-only home shouldn't break typing


# --- recent files --------------------------------------------------------------------------

def recent_path() -> str:
    return os.path.join(data_dir(), "recent.json")


def _load_recent() -> list[str]:
    try:
        with open(recent_path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [p for p in data if isinstance(p, str)]


def _save_recent(paths: list[str]) -> None:
    try:
        _write_atomic(recent_path(), json.dumps(paths[:MAX_RECENT], indent=1))
    except OSError:
        pass


def recent_files() -> list[str]:
    """Recently opened scripts that still exist, newest first."""
    return [p for p in _load_recent() if os.path.isfile(p)][:MAX_RECENT]


def add_recent(path: str) -> None:
    path = os.path.abspath(path)
    paths = [p for p in _load_recent() if p != path]
    _save_recent([path] + paths)


def remove_recent(path: str) -> None:
    _save_recent([p for p in _load_recent() if p != os.path.abspath(path)])


def clear_recent() -> None:
    _save_recent([])
