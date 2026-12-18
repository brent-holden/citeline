"""MainWindow: editor, prompter view, control bar, and shortcuts."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from citeline import importers  # noqa: E402
from citeline import library  # noqa: E402
from citeline import session as modes  # noqa: E402
from citeline import voice_follow  # noqa: E402
from citeline.dropdown import download_text, rgba, speed_text, wpm_text  # noqa: E402
from citeline.i18n import _  # noqa: E402
from citeline.prompt_view import PromptView  # noqa: E402
from citeline.script import Script, ScriptError  # noqa: E402
from citeline.sections_menu import SectionsButton  # noqa: E402
from citeline.scroll_controller import MAX_WPM, MIN_WPM, ScrollController  # noqa: E402
from citeline.settings import SettingsStore  # noqa: E402
from citeline.session import PromptSession  # noqa: E402
from citeline.settings_dialog import SettingsDialog  # noqa: E402
from citeline.shortcuts_dialog import (  # noqa: E402
    SETTINGS_ACCEL,
    SHORTCUTS_ACCEL,
    build_shortcuts_dialog,
)

WPM_STEP = 10
CONTROLS_HIDE_DELAY_S = 3.0
DRAFT_SAVE_DELAY_MS = 1000
TIME_REFRESH_MS = 500
# The primary menu's keyboard accelerators (shown in the menu, too).
WINDOW_ACCELS = {"win.settings": [SETTINGS_ACCEL], "win.shortcuts": [SHORTCUTS_ACCEL]}


def script_file_filters() -> Gio.ListStore:
    """Open-dialog filters: scripts and documents (default), then all files."""
    scripts = Gtk.FileFilter(name=_("Scripts and documents"))
    for mime in ("text/plain", "text/markdown", *importers.MIME_TYPES):
        scripts.add_mime_type(mime)
    for ext in ("txt", "md", *(e.lstrip(".") for e in importers.DOCUMENT_TYPES)):
        scripts.add_suffix(ext)
    everything = Gtk.FileFilter(name=_("All files"))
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
        self.session: PromptSession | None = None
        self.countdown_active: bool = False
        self._time_source: int | None = None
        self._draft_source: int | None = None
        self._draft_restored = False
        self._hide_source: int | None = None
        self.control_revealer: Gtk.Revealer | None = None
        self.flip_h_button: Gtk.ToggleButton | None = None
        self.flip_v_button: Gtk.ToggleButton | None = None
        self.sections_button: SectionsButton | None = None
        self.shortcuts_dialog: Adw.ShortcutsDialog | None = None
        self._local_accels: Gtk.ShortcutController | None = None

        self.set_default_size(1000, 700)
        self.set_title("Citeline")

        css = Gtk.CssProvider()
        css.load_from_string(
            ".citeline-countdown { font-size: 96pt; font-weight: bold; "
            "color: white; text-shadow: 0 0 24px rgba(0,0,0,0.8); }"
            ".citeline-status { border-radius: 10px; padding: 4px 10px; }"
        )
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._toolbar = Adw.ToolbarView()
        self.set_content(self._toolbar)

        self._build_header()
        self._build_shortcuts()
        self._add_actions()

        if script is not None:
            self.set_script(script)
        else:
            self._show_editor()

    # --- construction -----------------------------------------------------------

    def _build_header(self) -> None:
        bar = Gtk.HeaderBar()

        open_button = Gtk.Button(icon_name="document-open-symbolic")
        open_button.set_tooltip_text(_("Open a script file"))
        open_button.connect("clicked", self._on_open_clicked)
        bar.pack_start(open_button)

        self.recent_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.recent_list.add_css_class("navigation-sidebar")
        self.recent_list.connect("row-activated", self._on_recent_activated)
        recent_popover = Gtk.Popover(child=self.recent_list)
        recent_popover.connect("show", lambda *_: self.refresh_recent())
        self.recent_button = Gtk.MenuButton(icon_name="document-open-recent-symbolic",
                                            popover=recent_popover)
        self.recent_button.set_tooltip_text(_("Open a recent script"))
        bar.pack_start(self.recent_button)
        self.refresh_recent()

        self.header_title = Adw.WindowTitle(title="Citeline", subtitle="")
        bar.set_title_widget(self.header_title)

        # The primary menu (GNOME HIG): Settings, Keyboard Shortcuts, About, Quit.
        self.main_menu = Gio.Menu()
        section = Gio.Menu()
        section.append(_("_Settings"), "win.settings")
        section.append(_("_Keyboard Shortcuts"), "win.shortcuts")
        section.append(_("_About Citeline"), "win.about")
        self.main_menu.append_section(None, section)
        # Closing the window leaves Citeline running (drop-down, shortcuts,
        # remote); this ends it. app.quit comes from the Application.
        quit_section = Gio.Menu()
        quit_section.append(_("_Quit"), "app.quit")
        self.main_menu.append_section(None, quit_section)
        self.menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic",
                                          menu_model=self.main_menu, primary=True)
        self.menu_button.set_tooltip_text(_("Main Menu"))
        bar.pack_end(self.menu_button)

        self.fullscreen_button = Gtk.Button(icon_name="view-fullscreen-symbolic")
        self.fullscreen_button.set_tooltip_text(_("Toggle fullscreen (F)"))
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
        add("f", lambda *_: self._on_f())
        add("Escape", lambda *_: self._on_escape())
        add("v", lambda *_: self._on_v())
        add("Page_Down", lambda *_: self._on_section_step(+1))
        add("Page_Up", lambda *_: self._on_section_step(-1))
        add("Return", lambda *_: self._on_start_from_editor(),
            modifiers=Gdk.ModifierType.CONTROL_MASK)

        self.add_controller(controller)

    def _add_actions(self) -> None:
        """win.settings, win.shortcuts and win.about: the primary menu's items."""
        for name, handler in (("settings", self.open_settings),
                              ("shortcuts", self.show_shortcuts),
                              ("about", self.show_about)):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, fn=handler: fn())
            self.add_action(action)
        self._install_accels()
        self.connect("notify::application", lambda *_: self._install_accels())

    def _install_accels(self) -> None:
        """Ctrl+comma and Ctrl+? : the application's accels, or this window's own without one."""
        app = self.get_application()
        if app is not None:
            if self._local_accels is not None:  # an application arrived: it takes over
                self.remove_controller(self._local_accels)
                self._local_accels = None
            for action, accels in WINDOW_ACCELS.items():
                app.set_accels_for_action(action, accels)
        elif self._local_accels is None:
            self._local_accels = Gtk.ShortcutController()
            for action, accels in WINDOW_ACCELS.items():
                for accel in accels:
                    self._local_accels.add_shortcut(Gtk.Shortcut(
                        trigger=Gtk.ShortcutTrigger.parse_string(accel),
                        action=Gtk.NamedAction.new(action)))
            self.add_controller(self._local_accels)

    # --- editor (empty state) ----------------------------------------------------

    def _show_editor(self) -> None:
        self.prompt_view = None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        label = Gtk.Label(
            label=_("Paste your script here, then press Start (or Ctrl+Enter).")
        )
        label.set_halign(Gtk.Align.START)
        box.append(label)

        self.editor_buffer = Gtk.TextBuffer()
        if not self._draft_restored:
            # Pick up where you left off (the editor autosaves).
            self._draft_restored = True
            self.editor_buffer.set_text(library.load_draft())
        elif getattr(self, "_editor_text", ""):
            self.editor_buffer.set_text(self._editor_text)
        self._editor_text = self.editor_text()
        self.editor_buffer.connect("changed", lambda *_: self._schedule_draft_save())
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
        self.editor_speed_scale.set_tooltip_text(_("Reading speed — changes apply live while reading"))
        for mark in (100, 200, 300):
            self.editor_speed_scale.add_mark(mark, Gtk.PositionType.BOTTOM, None)
        self.editor_speed_label = Gtk.Label(label=wpm_text(self.editor_speed.get_value()))
        self.editor_speed_label.set_width_chars(8)
        self.editor_speed_label.set_xalign(1.0)
        self.editor_speed.connect("value-changed", self._on_editor_speed_changed)

        self.start_button = Gtk.Button(label=_("Start"))
        self.start_button.add_css_class("suggested-action")
        self.start_button.connect("clicked", lambda *_: self._on_start_from_editor())

        # How it scrolls: fixed speed, only while you talk, or following your words.
        self.mode_buttons = {}
        mode_box = Gtk.Box(css_classes=["linked"])
        icons = {modes.SPEED: "media-playback-start-symbolic",
                 modes.ACTIVATED: "microphone-sensitivity-medium-symbolic",
                 modes.VOICE: "audio-input-microphone-symbolic"}
        tips = {modes.SPEED: _("Scroll at the speed set here"),
                modes.ACTIVATED: _("Scroll at this speed, but only while you're talking"),
                modes.VOICE: _("Follow the words you say and highlight them")}
        group = None
        for mode in modes.MODES:
            button = Gtk.ToggleButton(tooltip_text=tips[mode])
            button.set_child(Adw.ButtonContent(icon_name=icons[mode], label=_(modes.MODE_LABELS[mode])))
            if group is not None:
                button.set_group(group)
            group = group or button
            button.set_active(self.settings.get("scroll_mode") == mode)
            button.connect("toggled", self._on_mode_toggled, mode)
            mode_box.append(button)
            self.mode_buttons[mode] = button
        if not any(b.get_active() for b in self.mode_buttons.values()):
            self.mode_buttons[modes.SPEED].set_active(True)
        self._sync_speed_sensitivity()

        bottom = Gtk.Box(spacing=12)
        speed_caption = Gtk.Label(label=_("Speed"))
        speed_caption.add_css_class("dim-label")
        bottom.append(speed_caption)
        bottom.append(self.editor_speed_scale)
        bottom.append(self.editor_speed_label)
        bottom.append(self.start_button)
        mode_row = Gtk.Box(spacing=12)
        mode_caption = Gtk.Label(label=_("Scrolling"))
        mode_caption.add_css_class("dim-label")
        mode_row.append(mode_caption)
        mode_row.append(mode_box)
        box.append(mode_row)
        box.append(bottom)

        self.editor_box = box
        self._toolbar.set_content(box)
        self.header_title.set_title("Citeline")
        self.header_title.set_subtitle("")

    def _on_editor_speed_changed(self, adjustment) -> None:
        wpm = int(round(adjustment.get_value()))
        self.editor_speed_label.set_text(wpm_text(wpm))
        self.controller.set_speed(wpm)  # in-window prompter picks it up on Start
        if self.settings.get("default_wpm") != wpm:
            self.settings.set("default_wpm", wpm)
            self._schedule_settings_save()
        app = self.get_application()
        if app is not None and hasattr(app, "set_speed"):
            app.set_speed(wpm)

    def _on_mode_toggled(self, button, mode: str) -> None:
        if not button.get_active():
            return  # the newly active button reports
        self._sync_speed_sensitivity()
        if self.settings.get("scroll_mode") != mode:
            self.settings.set("scroll_mode", mode)
            self.settings.save()
            if self.session is not None:
                self.session.set_mode(mode, save=False)
            app = self.get_application()
            if app is not None and hasattr(app, "settings_changed"):
                app.settings_changed("scroll_mode")

    def sync_mode(self, mode: str) -> None:
        """The scroll mode was switched elsewhere (drop-down mic button, Settings)."""
        if self.session is not None:
            self.session.set_mode(mode, save=False)
        buttons = getattr(self, "mode_buttons", None)
        if buttons and mode in buttons and not buttons[mode].get_active():
            buttons[mode].set_active(True)

    def _sync_speed_sensitivity(self) -> None:
        # The speed only matters when not following your words.
        voice = self.mode_buttons[modes.VOICE].get_active()
        self.editor_speed_scale.set_sensitive(not voice)
        self.editor_speed_label.set_sensitive(not voice)

    def sync_speed(self, wpm: float) -> None:
        """Move the editor slider to match a speed changed elsewhere."""
        if getattr(self, "editor_speed", None) is not None and round(self.editor_speed.get_value()) != round(wpm):
            self.editor_speed.set_value(wpm)

    def editor_text(self) -> str:
        buf = self.editor_buffer
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)

    def _schedule_draft_save(self) -> None:
        self._editor_text = self.editor_text()
        if self._draft_source is not None:
            GLib.source_remove(self._draft_source)
        self._draft_source = GLib.timeout_add(DRAFT_SAVE_DELAY_MS, self.save_draft_now)

    def save_draft_now(self) -> bool:
        if self._draft_source is not None:
            GLib.source_remove(self._draft_source)
            self._draft_source = None
        if hasattr(self, "_editor_text"):  # the editor was shown
            library.save_draft(self._editor_text)
        return GLib.SOURCE_REMOVE

    # --- recent scripts -----------------------------------------------------------------

    def refresh_recent(self) -> None:
        self.recent_list.remove_all()
        paths = library.recent_files()
        home = GLib.get_home_dir()
        for path in paths:
            folder = GLib.path_get_dirname(path)
            if folder.startswith(home):
                folder = "~" + folder[len(home):]
            row = Adw.ActionRow(title=GLib.markup_escape_text(GLib.path_get_basename(path)),
                                subtitle=GLib.markup_escape_text(folder), activatable=True)
            row.path = path
            self.recent_list.append(row)
        if not paths:
            empty = Gtk.Label(label=_("No recent scripts"), margin_top=12, margin_bottom=12,
                              margin_start=12, margin_end=12)
            empty.add_css_class("dim-label")
            self.recent_list.append(empty)
        self.recent_button.set_sensitive(True)

    def _on_recent_activated(self, _listbox, row) -> None:
        path = getattr(row, "path", None)
        if path is None:
            return
        self.recent_button.get_popover().popdown()
        self.open_path(path)

    def open_path(self, path: str) -> bool:
        """Load a script file (and remember it); False with an alert if it can't be read."""
        try:
            script = Script.from_file(path)
        except ScriptError as exc:
            library.remove_recent(path)
            Gtk.AlertDialog(message=str(exc)).show(self)
            return False
        library.add_recent(path)
        self.set_script(script)
        return True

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
            self.show_script_text(script)
            host.start_prompter(script)
            return
        self._load_into_window(script)

    def show_script_text(self, script: Script) -> None:
        """Put script in the editor (the drop-down plays it), without starting anything."""
        if self.prompt_view is not None:
            self._show_editor()
        current = self.editor_buffer.get_text(
            self.editor_buffer.get_start_iter(), self.editor_buffer.get_end_iter(), False
        )
        if current != script.text:
            self.editor_buffer.set_text(script.text)
        self.header_title.set_subtitle(script.name)

    def _load_into_window(self, script: Script) -> None:
        """Swap this window into prompter mode."""
        if self.session is not None:
            self.session.pause()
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
        self.prompt_view.set_text_color(rgba(self.settings.get("text_color")))
        self.prompt_view.set_highlight_color(rgba(self.settings.get("highlight_color")))
        self.prompt_view.connect("jump-requested", self._on_jump_requested)

        self.session = PromptSession(self.settings, self.prompt_view, self.controller)
        self.session.on_changed = self._sync
        self.session.on_countdown = self._on_countdown
        self.session.on_voice_status = self._on_voice_status
        self.session.on_level = lambda level: self.mic_level.set_value(level)
        self.session.on_speed_changed = self._on_session_speed

        self.speed_adjustment = Gtk.Adjustment(
            value=self.controller.wpm,
            lower=MIN_WPM, upper=MAX_WPM,
            step_increment=1, page_increment=WPM_STEP,
        )
        self.speed_adjustment.connect("value-changed", self._on_speed_changed)
        self.wpm_label = Gtk.Label(label=wpm_text(self.controller.wpm))
        self.wpm_label.set_width_chars(9)

        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.set_tooltip_text(_("Play/Pause (Space)"))
        self.play_button.connect("clicked", lambda *_: self.start_playback())

        self.speed_scale = Gtk.Scale(adjustment=self.speed_adjustment)
        self.speed_scale.set_draw_value(False)
        self.speed_scale.set_hexpand(True)

        self.mic_button = Gtk.ToggleButton(icon_name="audio-input-microphone-symbolic")
        self.mic_button.set_tooltip_text(_("Follow my words (V)"))
        self.mic_button.set_active(self.session.mode == modes.VOICE)
        self.mic_button.connect("toggled", self._on_mic_toggled)

        self.flip_h_button = Gtk.ToggleButton(
            icon_name="object-flip-horizontal-symbolic"
        )
        self.flip_h_button.set_tooltip_text(_("Flip horizontally (mirror rigs)"))
        self.flip_h_button.set_active(self.settings.get("flip_horizontal"))
        self.flip_v_button = Gtk.ToggleButton(
            icon_name="object-flip-vertical-symbolic"
        )
        self.flip_v_button.set_tooltip_text(_("Flip vertically (mirror rigs)"))
        self.flip_v_button.set_active(self.settings.get("flip_vertical"))
        self.flip_h_button.connect("toggled", lambda *_: self._on_flip_changed())
        self.flip_v_button.connect("toggled", lambda *_: self._on_flip_changed())

        self.sections_button = SectionsButton(lambda index: self.session.jump_to_section(index))

        control_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        control_bar.set_margin_top(12)
        control_bar.set_margin_bottom(12)
        control_bar.set_margin_start(18)
        control_bar.set_margin_end(18)
        control_bar.add_css_class("osd")
        for child in (self.play_button, self.speed_scale, self.wpm_label, self.mic_button,
                      self.sections_button, self.flip_h_button, self.flip_v_button):
            control_bar.append(child)

        self.control_revealer = Gtk.Revealer(valign=Gtk.Align.END,
                                             transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.control_revealer.set_child(control_bar)
        self.control_revealer.set_reveal_child(True)

        self.countdown_label = Gtk.Label()
        self.countdown_label.add_css_class("citeline-countdown")
        self.countdown_label.set_halign(Gtk.Align.CENTER)
        self.countdown_label.set_valign(Gtk.Align.CENTER)
        self.countdown_label.set_can_target(False)
        self.countdown_label.set_visible(False)

        self.status_label = Gtk.Label(halign=Gtk.Align.CENTER, valign=Gtk.Align.START,
                                      wrap=True, max_width_chars=70)
        self.status_label.add_css_class("osd")
        self.status_label.add_css_class("citeline-status")
        self.status_label.set_margin_top(12)
        self.status_label.set_can_target(False)
        self.status_label.set_visible(False)

        self.mic_level = Gtk.LevelBar(min_value=0, max_value=1, valign=Gtk.Align.CENTER)
        self.mic_level.set_size_request(72, 6)
        self.mic_indicator = Gtk.Box(spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.START)
        self.mic_indicator.add_css_class("osd")
        self.mic_indicator.add_css_class("citeline-status")
        self.mic_indicator.set_margin_top(12)
        self.mic_indicator.set_margin_end(12)
        self.mic_indicator.append(Gtk.Image(icon_name="audio-input-microphone-symbolic"))
        self.mic_indicator.append(self.mic_level)
        self.mic_indicator.set_can_target(False)
        self.mic_indicator.set_visible(False)

        self.time_label = Gtk.Label(halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.time_label.add_css_class("osd")
        self.time_label.add_css_class("citeline-status")
        self.time_label.set_margin_top(12)
        self.time_label.set_margin_start(12)
        self.time_label.set_can_target(False)
        self.time_label.set_visible(False)

        self._overlay = Gtk.Overlay()
        self._overlay.set_child(self.prompt_view)
        for child in (self.control_revealer, self.countdown_label, self.status_label,
                      self.mic_indicator, self.time_label):
            self._overlay.add_overlay(child)
        self._toolbar.set_content(self._overlay)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda *_: self._show_controls())
        self._overlay.add_controller(motion)

        self.header_title.set_title("Citeline")
        self.header_title.set_subtitle(script.name)
        self.prompt_view.add_tick_callback(self._on_frame, None)
        self.session.set_script(script)
        if self._time_source is None:
            self._time_source = GLib.timeout_add(TIME_REFRESH_MS, self._refresh_time)

    def set_script_from_text(self, text: str, name: str | None = None) -> None:
        self.set_script(Script(text=text, name=_("Untitled") if name is None else name))

    # --- playback -----------------------------------------------------------------

    def toggle_play(self) -> None:
        """Play/pause straight away (no countdown)."""
        if self.session is None:
            return
        if self.session.is_running:
            self.session.pause()
        else:
            self.session._start_running()
            self._sync()

    def start_playback(self) -> None:
        """Countdown-aware play/pause, used by Space and the play button."""
        if self.session is None:
            return
        self.session.toggle()
        if self.session.is_running:
            self._schedule_hide_controls()
        else:
            self._show_controls()

    def _on_countdown(self, digit) -> None:
        self.countdown_active = digit is not None
        if digit is None:
            self.countdown_label.set_visible(False)
        else:
            self.countdown_label.set_text(str(digit))
            self.countdown_label.set_visible(True)

    def _on_voice_status(self, state: str, detail: str) -> None:
        if state == voice_follow.ERROR:
            self._show_status(detail)
            self._show_controls()
        elif state == voice_follow.DOWNLOADING:
            spec = self.session.voice.spec
            self._show_status(download_text(spec, detail))
        elif state == voice_follow.LISTENING and detail:
            self._show_status(detail)
            GLib.timeout_add_seconds(8, self._hide_notice, detail)
        else:
            self.status_label.set_visible(False)

    def _show_status(self, text: str) -> None:
        self.status_label.set_text(text)
        self.status_label.set_visible(True)

    def _hide_notice(self, text: str) -> bool:
        if (self.prompt_view is not None and self.status_label.get_text() == text
                and self.session.voice.state == voice_follow.LISTENING):
            self.status_label.set_visible(False)
        return GLib.SOURCE_REMOVE

    def _on_mic_toggled(self, button) -> None:
        if self.session is None or button.get_active() == (self.session.mode == modes.VOICE):
            return
        mode = self.session.toggle_voice()
        self.sync_mode(mode)
        app = self.get_application()
        if app is not None and hasattr(app, "settings_changed"):
            app.settings_changed("scroll_mode")

    def _sync(self) -> None:
        """Bring the prompter's controls in line with the session."""
        if self.prompt_view is None or self.session is None:
            return
        mode = self.session.mode
        self.play_button.set_icon_name(
            "media-playback-pause-symbolic" if self.session.is_running
            else "media-playback-start-symbolic")
        if self.mic_button.get_active() != (mode == modes.VOICE):
            self.mic_button.set_active(mode == modes.VOICE)
        self.speed_scale.set_sensitive(mode != modes.VOICE)
        self.wpm_label.set_text(speed_text(mode, self.controller.wpm, self.session.voice))
        listening = ((mode == modes.VOICE and self.session.voice.state == voice_follow.LISTENING)
                     or (mode == modes.ACTIVATED and self.session.activity.running))
        self.mic_indicator.set_visible(listening)
        if not listening:
            self.mic_level.set_value(0)
        self.sections_button.set_sections(self.session.sections)
        self._refresh_time()

    def _refresh_time(self) -> bool:
        if self.prompt_view is None or self.session is None:
            self._time_source = None
            return GLib.SOURCE_REMOVE
        text = self.session.time_text() if self.settings.get("show_time") else ""
        self.time_label.set_text(text)
        self.time_label.set_visible(bool(text))
        return GLib.SOURCE_CONTINUE

    def _schedule_hide_controls(self) -> None:
        if self._hide_source is not None:
            GLib.source_remove(self._hide_source)
        self._hide_source = GLib.timeout_add_seconds(
            int(CONTROLS_HIDE_DELAY_S), self._hide_controls
        )

    def _hide_controls(self) -> bool:
        self._hide_source = None
        if (self.control_revealer is not None and self.session is not None
                and self.session.is_running and not self.sections_button.get_active()):
            self.control_revealer.set_reveal_child(False)
        return GLib.SOURCE_REMOVE

    def _show_controls(self) -> None:
        if self.control_revealer is not None:
            self.control_revealer.set_reveal_child(True)
        if self.session is not None and self.session.is_running:
            self._schedule_hide_controls()

    def _on_flip_changed(self) -> None:
        if self.prompt_view is None:
            return
        self.prompt_view.apply_flip(
            self.flip_h_button.get_active(), self.flip_v_button.get_active()
        )
        self.settings.set("flip_horizontal", self.flip_h_button.get_active())
        self.settings.set("flip_vertical", self.flip_v_button.get_active())
        self.settings.save()

    def _on_frame(self, widget, frame_clock, user_data) -> bool:
        if widget is not self.prompt_view:
            return GLib.SOURCE_REMOVE  # a replaced prompter
        now = frame_clock.get_frame_time()  # microseconds
        dt = min((now - self._last_frame_us) / 1e6, 0.25) if self._last_frame_us is not None else 0.0
        self._last_frame_us = now
        if self.session.tick(dt):
            widget.queue_draw()
        return GLib.SOURCE_CONTINUE

    def _on_jump_requested(self, view, fraction: float) -> None:
        self.session.jump_to_fraction(fraction)

    # --- speed ----------------------------------------------------------------------

    def _on_speed_changed(self, adjustment) -> None:
        wpm = adjustment.get_value()
        if round(wpm) != round(self.controller.wpm):
            self.session.change_speed(wpm - self.controller.wpm)
        self._sync()

    def _on_session_speed(self, wpm: float) -> None:
        self.sync_speed(wpm)
        if round(self.speed_adjustment.get_value()) != round(wpm):
            self.speed_adjustment.set_value(wpm)

    def _on_speed_step(self, delta: float) -> bool:
        if self.prompt_view is None:
            return False
        self.speed_adjustment.set_value(self.speed_adjustment.get_value() + delta)
        return True

    # --- fullscreen -------------------------------------------------------------------

    def toggle_fullscreen(self) -> None:
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def _update_fullscreen_icon(self) -> None:
        if self.is_fullscreen():
            self.fullscreen_button.set_icon_name("view-restore-symbolic")
        else:
            self.fullscreen_button.set_icon_name("view-fullscreen-symbolic")

    # --- keyboard -----------------------------------------------------------------------

    def _on_space(self) -> bool:
        if self.prompt_view is None:
            return False  # let the editor keep its spaces
        self.start_playback()
        return True

    def _on_v(self) -> bool:
        if self.prompt_view is None:
            return False  # typing in the editor
        self.mic_button.set_active(not self.mic_button.get_active())
        return True

    def _on_f(self) -> bool:
        if self.prompt_view is None:
            return False  # typing an "f" in the editor
        self.toggle_fullscreen()
        return True

    def _on_section_step(self, direction: int) -> bool:
        if self.prompt_view is None or self.session is None:
            return False  # the editor keeps PageUp/PageDown
        self.session.step_section(direction)
        return True

    def _on_escape(self) -> bool:
        if self.is_fullscreen():
            self.unfullscreen()
            return True
        return False

    # --- settings --------------------------------------------------------------------------

    def open_settings(self) -> None:
        app = self.get_application()
        dialog = SettingsDialog(self.settings, on_change=self._on_setting_changed,
                                remote_status=getattr(app, "remote_status", None),
                                shortcuts=app if hasattr(app, "shortcuts_state") else None)
        dialog.present(self)

    def _on_setting_changed(self, key: str, value) -> None:
        if key == "default_wpm":
            self.sync_speed(value)
        if key == "scroll_mode":
            self.sync_mode(value)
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
            self.prompt_view.set_text_color(rgba(value))
        elif key == "highlight_color":
            self.prompt_view.set_highlight_color(rgba(value))
        if key in ("microphone", "voice_language", "voice_model", "scroll_mode"):
            self.session.apply_settings()
        self._sync()

    # --- shortcuts and about ----------------------------------------------------------------

    def show_shortcuts(self) -> Adw.ShortcutsDialog:
        """The Keyboard Shortcuts dialog (Ctrl+?), over this window."""
        self.shortcuts_dialog = build_shortcuts_dialog()
        self.shortcuts_dialog.present(self)
        return self.shortcuts_dialog

    def show_about(self):
        """The About dialog over this window (through the application when there is one)."""
        app = self.get_application()
        if app is not None and hasattr(app, "show_about"):
            return app.show_about(self)
        from citeline.about import show_about
        return show_about(self)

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
        self.open_path(file.get_path())
