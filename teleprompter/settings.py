"""Persistent settings backed by a GLib keyfile (~/.config/teleprompter)."""

import os
from typing import Any

from gi.repository import GLib

DEFAULTS: dict = {
    "font_family": "Sans",
    "font_size": 48,
    "line_spacing": 1.4,
    "text_color": "#ffffff",
    "flip_horizontal": False,
    "flip_vertical": False,
    "countdown_enabled": True,
    "default_wpm": 140,
    # "dropdown": slide down from the top of the screen; "window": in the editor window
    "display_mode": "dropdown",
    "dropdown_width": 720,
    "dropdown_height": 220,
    "dropdown_font_size": 30,
    # Voice follow (drop-down only)
    "voice_follow": False,
    "voice_language": "en",     # BCP-47 code; see speech/model.py LANGUAGES
    "voice_model": "",          # model id; "" = the recommended one for the language
    # PulseAudio/PipeWire source name of the microphone; "" = system default
    "microphone": "",
    "highlight_color": "#ffc94d",
}

_GROUP = "Settings"


def _default_path() -> str:
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(config_home, "teleprompter", "settings.ini")


class SettingsStore:
    """A small typed keyfile store: falls back to defaults on any problem."""

    def __init__(self, path: str | None = None) -> None:
        self.path = path or _default_path()
        self._keyfile = GLib.KeyFile()
        try:
            self._keyfile.load_from_file(self.path, GLib.KeyFileFlags.KEEP_COMMENTS)
        except (GLib.Error, OSError):
            # Missing or corrupt file: start from defaults.
            self._keyfile = GLib.KeyFile()

    def get(self, key: str) -> Any:
        """Return the stored value for key, or its default if absent/corrupt."""
        if key not in DEFAULTS:
            raise KeyError(key)
        default = DEFAULTS[key]
        try:
            if isinstance(default, bool):
                return self._keyfile.get_boolean(_GROUP, key)
            if isinstance(default, float):
                return self._keyfile.get_double(_GROUP, key)
            if isinstance(default, int):
                return self._keyfile.get_integer(_GROUP, key)
            return self._keyfile.get_string(_GROUP, key)
        except GLib.Error:
            return default

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        default = DEFAULTS[key]
        if isinstance(default, bool):
            self._keyfile.set_boolean(_GROUP, key, bool(value))
        elif isinstance(default, float):
            self._keyfile.set_double(_GROUP, key, float(value))
        elif isinstance(default, int):
            self._keyfile.set_integer(_GROUP, key, int(value))
        else:
            self._keyfile.set_string(_GROUP, key, str(value))

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._keyfile.save_to_file(self.path)
