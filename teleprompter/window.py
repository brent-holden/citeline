"""MainWindow: editor, prompter view, control bar, and shortcuts."""

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from teleprompter import importers  # noqa: E402
from teleprompter.countdown import Countdown  # noqa: E402
from teleprompter.prompt_view import PromptView  # noqa: E402
from teleprompter.script import Script, ScriptError  # noqa: E402
from teleprompter.scroll_controller import MAX_WPM, MIN_WPM, ScrollController  # noqa: E402
from teleprompter.settings import SettingsStore  # noqa: E402
from teleprompter.settings_dialog import SettingsDialog  # noqa: E402

WPM_STEP = 10
COUNTDOWN_INTERVAL_MS = 100
CONTROLS_HIDE_DELAY_S = 3.0


def script_file_filters() -> Gio.ListStore:
    """Open-dialog filters: scripts and documents (default), then all files."""
    scripts = Gtk.FileFilter(name="Scripts and documents")
    for mime in ("text/plain", "text/markdown", *importers.MIME_TYPES):
        scripts.add_mime_type(mime)
    for ext in ("txt", "md", *(e.lstrip(".") for e in importers.DOCUMENT_TYPES)):
        scripts.add_suffix(ext)
    everything = Gtk.FileFilter(name="All files")
    everything.add_pattern("*")
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(scripts)
    filters.append(everything)
    return filters


class MainWindow(Adw.ApplicationWindow):
    """The single application window: editor when empty, prompter when loaded."""

    def __init__(
        self,
        application=None,
        script: Script | None = None,
        settings_path: str | None = None,
        settings: SettingsStore | None = None,
    ) -> None:
        super().__init__(application=application)
        self.settings = settings or SettingsStore(path=settings_path)
        self.controller = ScrollController(wpm=self.settings.get("default_wpm"))
        self.prompt_view: PromptView | None = None
        self._overlay: Gtk.Overlay | None = None
        self._last_frame_us: int | None = None
        self._countdown: Countdown | None = None
        self._countdown_source: int | None = None
        self.countdown_active: bool = False
        self._hide_source: int | None = None
        self.control_revealer: Gtk.Revealer | None = None
        self.flip_h_button: Gtk.ToggleButton | None = None
        self.flip_v_button: Gtk.ToggleButton | None = None

        self.set_default_size(1000, 700)
        self.set_title("Teleprompter")

        css = Gtk.CssProvider()
        css.load_from_string(
            ".teleprompter-countdown { font-size: 96pt; font-weight: bold; "
            "color: white; text-shadow: 0 0 24px rgba(0,0,0,0.8); }"
        )
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._toolbar = Adw.ToolbarView()
        self.set_content(self._toolbar)

        self._build_header()
        self._build_shortcuts()

        if script is not None:
            self.set_script(script)
        else:
            self._show_editor()

    # --- construction -----------------------------------------------------------

    def _build_header(self) -> None:
        bar = Gtk.HeaderBar()

        open_button = Gtk.Button(icon_name="document-open-symbolic")
        open_button.set_tooltip_text("Open a script file")
        open_button.connect("clicked", self._on_open_clicked)
        bar.pack_start(open_button)

        self.header_title = Adw.WindowTitle(title="Teleprompter", subtitle="")
        bar.set_title_widget(self.header_title)

        self.settings_button = Gtk.Button(icon_name="emblem-system-symbolic")
        self.settings_button.set_tooltip_text("Settings")
        self.settings_button.connect("clicked", lambda *_: self._on_settings_clicked())
        bar.pack_end(self.settings_button)

        self.fullscreen_button = Gtk.Button(icon_name="view-fullscreen-symbolic")
        self.fullscreen_button.set_tooltip_text("Toggle fullscreen (F)")
        self.fullscreen_button.connect("clicked", lambda *_: self.toggle_fullscreen())
        bar.pack_end(self.fullscreen_button)
        self.connect(
            "notify::fullscreened", lambda *_: self._update_fullscreen_icon()
        )

        self._toolbar.add_top_bar(bar)

    def _build_shortcuts(self) -> None:
        controller = Gtk.ShortcutController()
        controller.set_scope(Gtk.ShortcutScope.LOCAL)
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def add(keyval_name, callback, modifiers=0):
            trigger = Gtk.KeyvalTrigger(keyval=Gdk.keyval_from_name(keyval_name),
                                         modifiers=modifiers)
            action = Gtk.CallbackAction.new(callback)
            controller.add_shortcut(Gtk.Shortcut(trigger=trigger, action=action))

        add("space", lambda *_: self._on_space())
        add("Up", lambda *_: self._on_speed_step(+WPM_STEP))
        add("Down", lambda *_: self._on_speed_step(-WPM_STEP))
        add("f", lambda *_: self.toggle_fullscreen())
        add("Escape", lambda *_: self._on_escape())
        add("Return", lambda *_: self._on_start_from_editor(),
            modifiers=Gdk.ModifierType.CONTROL_MASK)

        self.add_controller(controller)

    # --- editor (empty state) ----------------------------------------------------

    def _show_editor(self) -> None:
        self.prompt_view = None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        label = Gtk.Label(
            label="Paste your script here, then press Start (or Ctrl+Enter)."
        )
        label.set_halign(Gtk.Align.START)
        box.append(label)

        self.editor_buffer = Gtk.TextBuffer()
        scrolled = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.editor_view = Gtk.TextView(buffer=self.editor_buffer)
        self.editor_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scrolled.set_child(self.editor_view)
        box.append(scrolled)

        # Speed slider + Start, under the script
        self.editor_speed = Gtk.Adjustment(
            value=self.settings.get("default_wpm"), lower=MIN_WPM, upper=MAX_WPM,
            step_increment=1, page_increment=WPM_STEP,
        )
        self.editor_speed_scale = Gtk.Scale(adjustment=self.editor_speed, hexpand=True)
        self.editor_speed_scale.set_draw_value(False)
        self.editor_speed_scale.set_tooltip_text("Reading speed — changes apply live while reading")
        for mark in (100, 200, 300):
            self.editor_speed_scale.add_mark(mark, Gtk.PositionType.BOTTOM, None)
        self.editor_speed_label = Gtk.Label(label=f"{int(self.editor_speed.get_value())} wpm")
        self.editor_speed_label.set_width_chars(8)
        self.editor_speed_label.set_xalign(1.0)
        self.editor_speed.connect("value-changed", self._on_editor_speed_changed)

        self.start_button = Gtk.Button(label="Start")
        self.start_button.add_css_class("suggested-action")
        self.start_button.connect("clicked", lambda *_: self._on_start_from_editor())

        # One click to switch from fixed speed to following your voice.
        self.voice_toggle = Gtk.ToggleButton()
        voice_content = Adw.ButtonContent(icon_name="audio-input-microphone-symbolic",
                                          label="Follow my voice")
        self.voice_toggle.set_child(voice_content)
        self.voice_toggle.set_tooltip_text(
            "Scroll by listening to you instead of at a fixed speed")
        self.voice_toggle.set_active(self.settings.get("voice_follow"))
        self.voice_toggle.connect("toggled", self._on_voice_toggled)
        self._sync_speed_sensitivity()

        bottom = Gtk.Box(spacing=12)
        speed_caption = Gtk.Label(label="Speed")
        speed_caption.add_css_class("dim-label")
        bottom.append(speed_caption)
        bottom.append(self.editor_speed_scale)
        bottom.append(self.editor_speed_label)
        bottom.append(self.voice_toggle)
        bottom.append(self.start_button)
        box.append(bottom)

        self.editor_box = box
        self._toolbar.set_content(box)
        self.header_title.set_title("Teleprompter")
        self.header_title.set_subtitle("")

    def _on_editor_speed_changed(self, adjustment) -> None:
        wpm = int(round(adjustment.get_value()))
        self.editor_speed_label.set_text(f"{wpm} wpm")
        self.controller.set_speed(wpm)  # in-window prompter picks it up on Start
        if self.settings.get("default_wpm") != wpm:
            self.settings.set("default_wpm", wpm)
            self._schedule_settings_save()
        app = self.get_application()
        if app is not None and hasattr(app, "set_speed"):
            app.set_speed(wpm)

    def _on_voice_toggled(self, button) -> None:
        enabled = button.get_active()
        self._sync_speed_sensitivity()
        if self.settings.get("voice_follow") != enabled:
            self.settings.set("voice_follow", enabled)
            self.settings.save()
            app = self.get_application()
            if app is not None and hasattr(app, "settings_changed"):
                app.settings_changed("voice_follow")

    def sync_voice(self, enabled: bool) -> None:
        """Voice follow was switched elsewhere (drop-down mic button, Settings)."""
        if getattr(self, "voice_toggle", None) is not None and self.voice_toggle.get_active() != enabled:
            self.voice_toggle.set_active(enabled)

    def _sync_speed_sensitivity(self) -> None:
        # The speed only matters when not following your voice.
        voice = self.voice_toggle.get_active()
        self.editor_speed_scale.set_sensitive(not voice)
        self.editor_speed_label.set_sensitive(not voice)

    def sync_speed(self, wpm: float) -> None:
        """Move the editor slider to match a speed changed elsewhere."""
        if getattr(self, "editor_speed", None) is not None and round(self.editor_speed.get_value()) != round(wpm):
            self.editor_speed.set_value(wpm)

    def _schedule_settings_save(self) -> None:
        # Dragging fires many value-changed signals; write the file once it settles.
        if getattr(self, "_save_source", None):
            GLib.source_remove(self._save_source)
        self._save_source = GLib.timeout_add(400, self._save_settings_now)

    def _save_settings_now(self) -> bool:
        self._save_source = None
        self.settings.save()
        return GLib.SOURCE_REMOVE

    def _on_start_from_editor(self) -> bool:
        if self.prompt_view is not None:
            return False
        text = self.editor_buffer.get_text(
            self.editor_buffer.get_start_iter(), self.editor_buffer.get_end_iter(),
            False,
        )
        if not text.strip():
            return False
        self.set_script_from_text(text)
        return True

    # --- prompter state ------------------------------------------------------------

    def _dropdown_host(self):
        """The application, when scripts should play in its drop-down prompter."""
        app = self.get_application()
        if app is not None and getattr(app, "uses_dropdown", False):
            return app
        return None

    def set_script(self, script: Script) -> None:
        """Load a script: into the drop-down (dropdown mode) or this window."""
        host = self._dropdown_host()
        if host is not None:
            if self.prompt_view is not None:
                self._show_editor()
            current = self.editor_buffer.get_text(
                self.editor_buffer.get_start_iter(), self.editor_buffer.get_end_iter(), False
            )
            if current != script.text:
                self.editor_buffer.set_text(script.text)
            self.header_title.set_subtitle(script.name)
            host.start_prompter(script)
            return
        self._load_into_window(script)

    def _load_into_window(self, script: Script) -> None:
        """Swap this window into prompter mode."""
        self.controller.pause()
        self.controller.set_word_count(script.word_count)
        self.controller.jump_to_fraction(0.0)
        self._last_frame_us = None

        self.prompt_view = PromptView(
            script,
            self.controller,
            font_family=self.settings.get("font_family"),
            font_size=self.settings.get("font_size"),
            line_spacing=self.settings.get("line_spacing"),
            flip_horizontal=self.settings.get("flip_horizontal"),
            flip_vertical=self.settings.get("flip_vertical"),
        )
        self.prompt_view.set_text_color(self._parse_color(self.settings.get("text_color")))
        self.prompt_view.connect("jump-requested", self._on_jump_requested)

        self.speed_adjustment = Gtk.Adjustment(
            value=self.controller.wpm,
            lower=20, upper=400,
            step_increment=1, page_increment=WPM_STEP,
        )
        self.speed_adjustment.connect("value-changed", self._on_speed_changed)
        self.wpm_label = Gtk.Label(label=f"{int(self.controller.wpm)} wpm")

        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.set_tooltip_text("Play/Pause (Space)")
        self.play_button.connect("clicked", lambda *_: self.start_playback())

        scale = Gtk.Scale(adjustment=self.speed_adjustment)
        scale.set_draw_value(False)
        scale.set_hexpand(True)

        self.flip_h_button = Gtk.ToggleButton(
            icon_name="object-flip-horizontal-symbolic"
        )
        self.flip_h_button.set_tooltip_text("Flip horizontally (mirror rigs)")
        self.flip_h_button.set_active(self.settings.get("flip_horizontal"))
        self.flip_v_button = Gtk.ToggleButton(
            icon_name="object-flip-vertical-symbolic"
        )
        self.flip_v_button.set_tooltip_text("Flip vertically (mirror rigs)")
        self.flip_v_button.set_active(self.settings.get("flip_vertical"))
        self.flip_h_button.connect("toggled", lambda *_: self._on_flip_changed())
        self.flip_v_button.connect("toggled", lambda *_: self._on_flip_changed())

        control_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        control_bar.set_margin_top(12)
        control_bar.set_margin_bottom(12)
        control_bar.set_margin_start(18)
        control_bar.set_margin_end(18)
        control_bar.add_css_class("osd")
        control_bar.append(self.play_button)
        control_bar.append(scale)
        control_bar.append(self.wpm_label)
        control_bar.append(self.flip_h_button)
        control_bar.append(self.flip_v_button)

        self.control_revealer = Gtk.Revealer(valign=Gtk.Align.END,
                                             transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.control_revealer.set_child(control_bar)
        self.control_revealer.set_reveal_child(True)

        self.countdown_label = Gtk.Label()
        self.countdown_label.add_css_class("teleprompter-countdown")
        self.countdown_label.set_halign(Gtk.Align.CENTER)
        self.countdown_label.set_valign(Gtk.Align.CENTER)
        self.countdown_label.set_can_target(False)
        self.countdown_label.set_visible(False)

        self._overlay = Gtk.Overlay()
        self._overlay.set_child(self.prompt_view)
        self._overlay.add_overlay(self.control_revealer)
        self._overlay.add_overlay(self.countdown_label)
        self._toolbar.set_content(self._overlay)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda *_: self._show_controls())
        self._overlay.add_controller(motion)

        self.header_title.set_title("Teleprompter")
        self.header_title.set_subtitle(script.name)
        self.prompt_view.add_tick_callback(self._on_frame, None)

    def set_script_from_text(self, text: str, name: str = "Untitled") -> None:
        self.set_script(Script(text=text, name=name))

    # --- playback -----------------------------------------------------------------

    def toggle_play(self) -> None:
        if self.prompt_view is None:
            return
        self.controller.toggle()
        self._update_play_icon()
        if self.controller.is_playing:
            self._last_frame_us = None

    def start_playback(self) -> None:
        """Countdown-aware play/pause, used by Space and the play button."""
        if self.prompt_view is None:
            return
        if self.controller.is_playing:
            self._cancel_countdown()
            self.controller.pause()
            self._update_play_icon()
            self._show_controls()
            return
        if self.settings.get("countdown_enabled") and not self.countdown_active:
            self._begin_countdown()
        else:
            self._start_scrolling()

    def _begin_countdown(self) -> None:
        self._countdown = Countdown(3.0)
        self._countdown.start()
        self.countdown_label.set_text("3")
        self.countdown_label.set_visible(True)
        self.countdown_active = True
        self._countdown_source = GLib.timeout_add(
            COUNTDOWN_INTERVAL_MS, self._on_countdown_tick
        )

    def _on_countdown_tick(self) -> bool:
        assert self._countdown is not None
        remaining = self._countdown.tick(COUNTDOWN_INTERVAL_MS / 1000.0)
        if remaining is None:
            self._end_countdown()
            return GLib.SOURCE_REMOVE
        self.countdown_label.set_text(str(max(1, math.ceil(remaining))))
        return GLib.SOURCE_CONTINUE

    def _end_countdown(self) -> None:
        self.countdown_label.set_visible(False)
        self.countdown_active = False
        self._countdown_source = None
        self._start_scrolling()

    def _cancel_countdown(self) -> None:
        if self._countdown_source is not None:
            GLib.source_remove(self._countdown_source)
            self._countdown_source = None
        self.countdown_label.set_visible(False)
        self.countdown_active = False

    def _start_scrolling(self) -> None:
        self.controller.play()
        self._update_play_icon()
        self._last_frame_us = None
        if self._hide_source is not None:
            GLib.source_remove(self._hide_source)
        self._hide_source = GLib.timeout_add_seconds(
            int(CONTROLS_HIDE_DELAY_S), self._hide_controls
        )

    def _hide_controls(self) -> bool:
        self.control_revealer.set_reveal_child(False)
        self._hide_source = None
        return GLib.SOURCE_REMOVE

    def _show_controls(self) -> None:
        if self.control_revealer is not None:
            self.control_revealer.set_reveal_child(True)

    def _on_flip_changed(self) -> None:
        if self.prompt_view is None:
            return
        self.prompt_view.apply_flip(
            self.flip_h_button.get_active(), self.flip_v_button.get_active()
        )
        self.settings.set("flip_horizontal", self.flip_h_button.get_active())
        self.settings.set("flip_vertical", self.flip_v_button.get_active())
        self.settings.save()

    def _update_play_icon(self) -> None:
        icon = ("media-playback-pause-symbolic" if self.controller.is_playing
                else "media-playback-start-symbolic")
        self.play_button.set_icon_name(icon)

    def _on_frame(self, widget, frame_clock, user_data) -> bool:
        now = frame_clock.get_frame_time()  # microseconds
        if self._last_frame_us is None:
            self._last_frame_us = now
            return GLib.SOURCE_CONTINUE
        dt = min((now - self._last_frame_us) / 1e6, 0.25)
        self._last_frame_us = now
        self.controller.tick(dt)
        if self.controller.is_playing:
            self.prompt_view.queue_draw()
        return GLib.SOURCE_CONTINUE

    def _on_jump_requested(self, view, fraction: float) -> None:
        self.controller.jump_to_fraction(fraction)
        view.queue_draw()

    # --- speed ----------------------------------------------------------------------

    def _on_speed_changed(self, adjustment) -> None:
        wpm = adjustment.get_value()
        self.controller.set_speed(wpm)
        self.wpm_label.set_text(f"{int(round(self.controller.wpm))} wpm")

    def _on_speed_step(self, delta: float) -> bool:
        if self.prompt_view is None:
            return False
        self.speed_adjustment.set_value(self.speed_adjustment.get_value() + delta)
        return True

    # --- fullscreen -------------------------------------------------------------------

    def toggle_fullscreen(self) -> None:
        if self.get_fullscreened():
            self.unfullscreen()
        else:
            self.fullscreen()

    def _update_fullscreen_icon(self) -> None:
        if self.get_fullscreened():
            self.fullscreen_button.set_icon_name("view-restore-symbolic")
        else:
            self.fullscreen_button.set_icon_name("view-fullscreen-symbolic")

    # --- keyboard -----------------------------------------------------------------------

    def _on_space(self) -> bool:
        if self.prompt_view is None:
            return False  # let the editor keep its spaces
        self.start_playback()
        return True

    def _on_escape(self) -> bool:
        if self.get_fullscreened():
            self.unfullscreen()
            return True
        return False

    # --- settings --------------------------------------------------------------------------

    def _on_settings_clicked(self) -> None:
        self.open_settings()

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, on_change=self._on_setting_changed)
        dialog.present(self)

    def _on_setting_changed(self, key: str, value) -> None:
        if key == "default_wpm":
            self.sync_speed(value)
        if key == "voice_follow":
            self.sync_voice(value)
        app = self.get_application()
        if app is not None and hasattr(app, "settings_changed"):
            app.settings_changed(key)
        if self.prompt_view is None:
            return
        if key in ("font_family", "font_size", "line_spacing"):
            self.prompt_view.apply_typography(
                self.settings.get("font_family"),
                self.settings.get("font_size"),
                self.settings.get("line_spacing"),
            )
        elif key == "text_color":
            self.prompt_view.set_text_color(self._parse_color(value))

    # --- open file ------------------------------------------------------------------------

    def _on_open_clicked(self, button) -> None:
        self.open_file_dialog()

    def open_file_dialog(self) -> None:
        dialog = Gtk.FileDialog(filters=script_file_filters())
        dialog.open(self, None, self._on_open_response, None)

    def _on_open_response(self, dialog, result) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return  # cancelled
        try:
            script = Script.from_file(file.get_path())
        except ScriptError as exc:
            alert = Gtk.AlertDialog(message=str(exc))
            alert.show(self)
            return
        self.set_script(script)

    # --- misc --------------------------------------------------------------------------------

    @staticmethod
    def _parse_color(spec: str) -> Gdk.RGBA:
        color = Gdk.RGBA()
        if not color.parse(spec):
            color.parse("#ffffff")
        return color
