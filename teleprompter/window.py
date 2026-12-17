"""MainWindow: editor, prompter view, control bar, and shortcuts."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from teleprompter.prompt_view import PromptView  # noqa: E402
from teleprompter.script import Script, ScriptError  # noqa: E402
from teleprompter.scroll_controller import ScrollController  # noqa: E402
from teleprompter.settings import SettingsStore  # noqa: E402

WPM_STEP = 10


class MainWindow(Adw.ApplicationWindow):
    """The single application window: editor when empty, prompter when loaded."""

    def __init__(self, application=None, script: Script | None = None) -> None:
        super().__init__(application=application)
        self.settings = SettingsStore()
        self.controller = ScrollController(wpm=self.settings.get("default_wpm"))
        self.prompt_view: PromptView | None = None
        self._overlay: Gtk.Overlay | None = None
        self._last_frame_us: int | None = None

        self.set_default_size(1000, 700)
        self.set_title("Teleprompter")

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

        self.start_button = Gtk.Button(label="Start")
        self.start_button.add_css_class("suggested-action")
        self.start_button.set_halign(Gtk.Align.END)
        self.start_button.connect("clicked", lambda *_: self._on_start_from_editor())
        box.append(self.start_button)

        self.editor_box = box
        self._toolbar.set_content(box)
        self.header_title.set_title("Teleprompter")
        self.header_title.set_subtitle("")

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

    def set_script(self, script: Script) -> None:
        """Load a script and swap the window into prompter mode."""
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
        self.play_button.connect("clicked", lambda *_: self.toggle_play())

        scale = Gtk.Scale(adjustment=self.speed_adjustment)
        scale.set_draw_value(False)
        scale.set_hexpand(True)

        control_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        control_bar.set_margin_top(12)
        control_bar.set_margin_bottom(12)
        control_bar.set_margin_start(18)
        control_bar.set_margin_end(18)
        control_bar.add_css_class("osd")
        control_bar.append(self.play_button)
        control_bar.append(scale)
        control_bar.append(self.wpm_label)

        self.control_revealer = Gtk.Revealer(valign=Gtk.Align.END,
                                             transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.control_revealer.set_child(control_bar)
        self.control_revealer.set_reveal_child(True)

        self._overlay = Gtk.Overlay()
        self._overlay.set_child(self.prompt_view)
        self._overlay.add_overlay(self.control_revealer)
        self._toolbar.set_content(self._overlay)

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
        self.toggle_play()
        return True

    def _on_escape(self) -> bool:
        if self.get_fullscreened():
            self.unfullscreen()
            return True
        return False

    # --- open file ------------------------------------------------------------------------

    def _on_open_clicked(self, button) -> None:
        dialog = Gtk.FileDialog()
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
