"""Adwaita preferences dialog for typography and behavior settings."""

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Adw, Gdk, Gtk, Pango, PangoCairo  # noqa: E402

from teleprompter.settings import SettingsStore  # noqa: E402


class SettingsDialog(Adw.PreferencesDialog):
    """Write-through settings dialog: every change is saved immediately."""

    def __init__(
        self,
        store: SettingsStore,
        on_change: Callable[[str, object], None] | None = None,
    ) -> None:
        super().__init__(title="Settings")
        self.store = store
        self._on_change = on_change

        page = Adw.PreferencesPage()
        self.add(page)

        # --- Typography -----------------------------------------------------
        typography = Adw.PreferencesGroup(title="Typography")
        page.add(typography)

        families = sorted(
            {family.get_name()
             for family in PangoCairo.FontMap.get_default().list_families()}
        )
        self.font_family_drop = Gtk.DropDown.new_from_strings(families)
        current = store.get("font_family")
        if current in families:
            self.font_family_drop.set_selected(families.index(current))
        self.font_family_drop.connect(
            "notify::selected", lambda *_: self._changed("font_family")
        )
        typography.add(self._row("Font family", self.font_family_drop))

        self.font_size_spin = Gtk.SpinButton.new_with_range(16, 200, 1)
        self.font_size_spin.set_value(store.get("font_size"))
        self.font_size_spin.connect("value-changed", lambda *_: self._changed("font_size"))
        typography.add(self._row("Font size", self.font_size_spin))

        self.line_spacing_spin = Gtk.SpinButton.new_with_range(0.8, 3.0, 0.1)
        self.line_spacing_spin.set_digits(1)
        self.line_spacing_spin.set_value(store.get("line_spacing"))
        self.line_spacing_spin.connect(
            "value-changed", lambda *_: self._changed("line_spacing")
        )
        typography.add(self._row("Line spacing", self.line_spacing_spin))

        color = Gdk.RGBA()
        if not color.parse(store.get("text_color")):
            color.parse("#ffffff")
        self.color_button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self.color_button.set_rgba(color)
        self.color_button.connect("notify::rgba", lambda *_: self._changed("text_color"))
        typography.add(self._row("Text color", self.color_button))

        # --- Behavior ---------------------------------------------------------
        behavior = Adw.PreferencesGroup(title="Behavior")
        page.add(behavior)

        self.countdown_switch = Gtk.Switch()
        self.countdown_switch.set_active(store.get("countdown_enabled"))
        self.countdown_switch.connect(
            "notify::active", lambda *_: self._changed("countdown_enabled")
        )
        behavior.add(self._row("3-second countdown before scrolling", self.countdown_switch))

        self.default_wpm_spin = Gtk.SpinButton.new_with_range(20, 400, 1)
        self.default_wpm_spin.set_value(store.get("default_wpm"))
        self.default_wpm_spin.connect(
            "value-changed", lambda *_: self._changed("default_wpm")
        )
        behavior.add(self._row("Default speed (words per minute)", self.default_wpm_spin))

    # --- helpers -------------------------------------------------------------

    @staticmethod
    def _row(title: str, suffix_widget) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title)
        row.add_suffix(suffix_widget)
        row.set_activatable_widget(suffix_widget)
        return row

    def _changed(self, key: str) -> None:
        value = {
            "font_family": self.font_family_drop.get_selected_item().get_string(),
            "font_size": int(self.font_size_spin.get_value()),
            "line_spacing": float(self.line_spacing_spin.get_value()),
            "text_color": self.color_button.get_rgba().to_string(),
            "countdown_enabled": self.countdown_switch.get_active(),
            "default_wpm": int(self.default_wpm_spin.get_value()),
        }[key]
        self.store.set(key, value)
        self.store.save()
        if self._on_change is not None:
            self._on_change(key, value)
