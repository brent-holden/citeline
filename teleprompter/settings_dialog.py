"""Adwaita preferences dialog for typography and behavior settings."""

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Adw, Gdk, Gtk, Pango, PangoCairo  # noqa: E402

from teleprompter.settings import SettingsStore  # noqa: E402


GSTREAMER_MISSING = "Needs GStreamer (gir1.2-gstreamer-1.0 / gstreamer1) to list microphones"


def _default_mic_monitor(on_changed):
    from teleprompter.speech.microphones import MicrophoneMonitor
    return MicrophoneMonitor(on_changed=on_changed)


class SettingsDialog(Adw.PreferencesDialog):
    """Write-through settings dialog: every change is saved immediately."""

    # Swappable for tests; raises ImportError/ValueError without GStreamer.
    mic_monitor_factory = staticmethod(_default_mic_monitor)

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

        # --- Prompter (display) ----------------------------------------------
        display = Adw.PreferencesGroup(title="Prompter")
        page.add(display)

        self._modes = [("dropdown", "Drop down from the top of the screen"),
                       ("window", "In the editor window")]
        self.display_mode_drop = Gtk.DropDown.new_from_strings([label for _, label in self._modes])
        keys = [key for key, _ in self._modes]
        if store.get("display_mode") in keys:
            self.display_mode_drop.set_selected(keys.index(store.get("display_mode")))
        self.display_mode_drop.connect("notify::selected", lambda *_: self._changed("display_mode"))
        display.add(self._row("Show the prompter", self.display_mode_drop))

        self.dropdown_width_spin = Gtk.SpinButton.new_with_range(360, 2000, 10)
        self.dropdown_width_spin.set_value(store.get("dropdown_width"))
        self.dropdown_width_spin.connect("value-changed", lambda *_: self._changed("dropdown_width"))
        display.add(self._row("Drop-down width", self.dropdown_width_spin))

        self.dropdown_height_spin = Gtk.SpinButton.new_with_range(120, 1000, 10)
        self.dropdown_height_spin.set_value(store.get("dropdown_height"))
        self.dropdown_height_spin.connect("value-changed", lambda *_: self._changed("dropdown_height"))
        display.add(self._row("Drop-down height", self.dropdown_height_spin))

        self.dropdown_font_spin = Gtk.SpinButton.new_with_range(12, 120, 1)
        self.dropdown_font_spin.set_value(store.get("dropdown_font_size"))
        self.dropdown_font_spin.connect("value-changed", lambda *_: self._changed("dropdown_font_size"))
        display.add(self._row("Drop-down font size", self.dropdown_font_spin))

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

        # --- Voice follow -------------------------------------------------------
        voice = Adw.PreferencesGroup(
            title="Voice follow",
            description="Scrolls the drop-down to keep up with your voice and highlights "
                        "the words you've said. English only for now. Speech is recognised "
                        "on this computer; audio never leaves it.",
        )
        page.add(voice)

        self.voice_switch = Gtk.Switch()
        self.voice_switch.set_active(store.get("voice_follow"))
        self.voice_switch.connect("notify::active", lambda *_: self._changed("voice_follow"))
        voice.add(self._row("Follow my voice (English)", self.voice_switch))

        # Microphone: "System default" first, then every real input.
        self.mic_row = Adw.ComboRow(title="Microphone")
        self._mic_ids: list[str] = []
        self._mic_monitor = None
        self._mic_updating = False
        self.mic_row.connect("notify::selected", lambda *_: self._on_mic_selected())
        voice.add(self.mic_row)

        self.level_bar = Gtk.LevelBar(min_value=0, max_value=1, valign=Gtk.Align.CENTER, hexpand=True)
        self.level_bar.set_size_request(160, -1)
        self.test_button = Gtk.ToggleButton(label="Test", valign=Gtk.Align.CENTER)
        self.test_button.connect("toggled", lambda b: self._toggle_mic_test(b.get_active()))
        self._meter = None
        test_row = Adw.ActionRow(title="Input level",
                                 subtitle="Speak to check this microphone hears you")
        test_row.add_suffix(self.level_bar)
        test_row.add_suffix(self.test_button)
        voice.add(test_row)
        self._populate_microphones()
        self.connect("closed", lambda *_: self._shutdown_audio())

        highlight = Gdk.RGBA()
        if not highlight.parse(store.get("highlight_color")):
            highlight.parse("#ffc94d")
        self.highlight_button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self.highlight_button.set_rgba(highlight)
        self.highlight_button.connect("notify::rgba", lambda *_: self._changed("highlight_color"))
        voice.add(self._row("Spoken-word highlight", self.highlight_button))

        self.model_row = Adw.ActionRow(title="Speech model")
        self.model_button = Gtk.Button(label="Download", valign=Gtk.Align.CENTER)
        self.model_button.connect("clicked", lambda *_: self._download_model())
        self.model_row.add_suffix(self.model_button)
        voice.add(self.model_row)
        self._refresh_model_row()

    # --- microphone ------------------------------------------------------------

    def _populate_microphones(self) -> None:
        if self._mic_monitor is None:
            try:
                self._mic_monitor = self.mic_monitor_factory(self._populate_microphones)
            except (ImportError, ValueError):  # no GStreamer typelib
                self._mic_ids = [""]
                self._mic_updating = True
                self.mic_row.set_model(Gtk.StringList.new(["System default"]))
                self._mic_updating = False
                self.mic_row.set_subtitle(GSTREAMER_MISSING)
                self.test_button.set_sensitive(False)
                return False
        mics = self._mic_monitor.list()
        default = next((m for m in mics if m.is_default), None)
        labels = [f"System default ({default.name})" if default else "System default"]
        ids = [""]
        for mic in mics:
            labels.append(mic.name)
            ids.append(mic.id)
        current = self.store.get("microphone")
        if current and current not in ids:  # saved mic is unplugged: keep showing it
            labels.append(f"{current} (not connected)")
            ids.append(current)
        self._mic_updating = True
        self.mic_row.set_model(Gtk.StringList.new(labels))
        self.mic_row.set_selected(ids.index(current) if current in ids else 0)
        self._mic_updating = False
        self._mic_ids = ids
        if not self._mic_monitor.available:
            self.mic_row.set_subtitle("Microphone list unavailable (no PulseAudio/PipeWire)")
        self._mic_monitor.start()  # hot-plug updates while the dialog is open
        return False

    def _on_mic_selected(self) -> None:
        if self._mic_updating or not self._mic_ids:
            return
        self._changed("microphone")
        if self.test_button.get_active():  # re-test on the newly chosen mic
            self._toggle_mic_test(False)
            self._toggle_mic_test(True)

    def selected_microphone(self) -> str:
        index = self.mic_row.get_selected()
        return self._mic_ids[index] if 0 <= index < len(self._mic_ids) else ""

    def _toggle_mic_test(self, on: bool) -> None:
        from teleprompter.speech.microphones import LevelMeter

        if self._meter is not None:
            self._meter.stop()
            self._meter = None
        self.level_bar.set_value(0)
        if on:
            def failed(message):
                self.test_button.set_active(False)
                self.mic_row.set_subtitle(f"Couldn't open this microphone: {message}")

            self._meter = LevelMeter(self.selected_microphone(), self.level_bar.set_value, failed)
            self._meter.start()

    def _shutdown_audio(self) -> None:
        if self._meter is not None:
            self._meter.stop()
            self._meter = None
        if self._mic_monitor is not None:
            self._mic_monitor.stop()

    # --- speech model ----------------------------------------------------------

    def _speech_spec(self):
        from teleprompter.speech.model import model_for
        return model_for(self.store.get("voice_language"))

    def _refresh_model_row(self, downloading: str | None = None) -> None:
        from teleprompter.speech.engine import engine_available
        from teleprompter.speech.model import Download, is_installed

        spec = self._speech_spec()
        problem = engine_available()
        if problem:
            self.model_row.set_subtitle(problem)
            self.model_button.set_visible(False)
        elif downloading is not None or Download.running(spec):
            self.model_row.set_subtitle(f"{spec.label} — downloading… {downloading or ''}")
            self.model_button.set_visible(False)
        elif is_installed(spec):
            self.model_row.set_subtitle(f"{spec.label} — installed")
            self.model_button.set_visible(False)
        else:
            self.model_row.set_subtitle(
                f"{spec.label} — not downloaded ({spec.download_mb} MB); "
                "downloads automatically the first time you use voice follow")
            self.model_button.set_visible(True)

    def _download_model(self) -> None:
        from teleprompter.speech.model import Download

        def progress(fraction):
            self._refresh_model_row(f"{int(fraction * 100)}%")

        def done(error):
            self._refresh_model_row()
            if error:
                self.model_row.set_subtitle(f"Download failed: {error}")
                self.model_button.set_visible(True)

        Download.start(self._speech_spec(), progress, done)
        self._refresh_model_row("0%")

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
            "display_mode": self._modes[self.display_mode_drop.get_selected()][0],
            "dropdown_width": int(self.dropdown_width_spin.get_value()),
            "dropdown_height": int(self.dropdown_height_spin.get_value()),
            "dropdown_font_size": int(self.dropdown_font_spin.get_value()),
            "voice_follow": self.voice_switch.get_active(),
            "microphone": self.selected_microphone(),
            "highlight_color": self.highlight_button.get_rgba().to_string(),
        }[key]
        self.store.set(key, value)
        self.store.save()
        if self._on_change is not None:
            self._on_change(key, value)
