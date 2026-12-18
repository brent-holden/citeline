"""DropdownWindow: the prompter panel that slides down from the top of the screen.

Like Textream's notch: a dark panel with rounded bottom corners, centred
under the top bar (or offset sideways to sit under your camera), above other
windows. Hovering reveals the controls; Space/Up/Down/Esc/V work while it has
focus, and system-wide through global shortcuts (shortcuts.py).

Playback, modes and timing live in session.PromptSession; position and the
slide animation in placement.Placement. This module is the view.
"""

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from citeline import session as modes  # noqa: E402
from citeline import voice_follow  # noqa: E402
from citeline.i18n import _  # noqa: E402
from citeline.placement import Placement  # noqa: E402
from citeline.prompt_view import PromptView  # noqa: E402
from citeline.script import Script  # noqa: E402
from citeline.sections_menu import SectionsButton  # noqa: E402
from citeline.scroll_controller import ScrollController  # noqa: E402
from citeline.session import PromptSession  # noqa: E402

WPM_STEP = 10
COUNTDOWN_DIM = 0.25  # script opacity behind the 3-2-1, so the digit reads clearly
TIME_REFRESH_MS = 500

CSS = """
window.citeline-dropdown { background: transparent; }
.citeline-panel {
  background: #0b0b0f;
  border-radius: 0 0 22px 22px;
  border: 1px solid rgba(255,255,255,0.08);
  border-top: none;
}
.citeline-panel .dropdown-controls {
  background: rgba(30,30,36,0.92);
  border-radius: 14px;
  padding: 4px 8px;
}
.citeline-panel .dropdown-countdown {
  font-size: 54pt; font-weight: 800; color: white;
}
.citeline-panel .dropdown-mic {
  background: rgba(30,30,36,0.85); border-radius: 10px; padding: 3px 8px;
}
.citeline-panel .dropdown-mic levelbar block.filled { background: #ffc94d; }
.citeline-panel .dropdown-mic levelbar block.empty { background: rgba(255,255,255,0.15); }
.citeline-panel .dropdown-time {
  background: rgba(30,30,36,0.85); color: rgba(255,255,255,0.85);
  border-radius: 10px; padding: 3px 8px; font-size: 9pt; font-feature-settings: "tnum";
}
.citeline-panel .dropdown-status {
  background: rgba(30,30,36,0.92); color: white;
  border-radius: 10px; padding: 4px 10px; font-size: 10pt;
}
.citeline-panel .drag-handle { opacity: 0.6; }
"""

HIDDEN, SHOWING, SHOWN, HIDING = "hidden", "showing", "shown", "hiding"


def rgba(spec: str) -> Gdk.RGBA:
    color = Gdk.RGBA()
    if not color.parse(spec):
        color.parse("#ffffff")
    return color


def voice_text(voice) -> str:
    """Short voice-follow status for a label."""
    if voice.state == voice_follow.LISTENING:
        return _("Listening")
    if voice.state == voice_follow.LOADING:
        return _("Starting…")
    if voice.state == voice_follow.DOWNLOADING:
        # Translators: a speech model is downloading; {progress} is e.g. "42%"
        return _("Model {progress}").format(progress=voice.detail)
    if voice.state == voice_follow.ERROR:
        return _("Mic off")
    return _("Voice")


def wpm_text(wpm: float) -> str:
    """The reading speed for a label, e.g. "150 wpm"."""
    # Translators: reading speed in words per minute
    return _("{wpm} wpm").format(wpm=int(round(wpm)))


def speed_text(mode: str, wpm: float, voice) -> str:
    """The speed label beside the controls, for the scroll mode."""
    if mode == modes.VOICE:
        return voice_text(voice)
    if mode == modes.ACTIVATED:
        # Translators: {wpm} is e.g. "150 wpm"; it scrolls only while you talk
        return _("{wpm} · talk").format(wpm=wpm_text(wpm))
    return wpm_text(wpm)


def download_text(spec, progress: str) -> str:
    """The status shown while a speech model downloads."""
    # Translators: {model} is a speech model's name, {progress} e.g. "42%"
    return _("Downloading the {model} speech model ({size} MB)… {progress}").format(
        model=spec.label, size=spec.download_mb, progress=progress)


class DropdownWindow(Gtk.Window):
    """The drop-down prompter view over a PromptSession."""

    def __init__(self, settings, script: Script | None = None, application=None) -> None:
        super().__init__(application=application, decorated=False, resizable=False)
        self.settings = settings
        self.state = HIDDEN
        self._last_frame_us: int | None = None
        self.placement = Placement(self, settings)
        self.on_state_changed = None  # callback(window), e.g. to update the tray menu
        self.on_speed_changed = None  # callback(wpm) when the user changes speed here
        self.on_mode_changed = None   # callback(mode) when the mode is switched here
        self.on_voice_changed = None  # callback(enabled): voice follow switched here

        self.add_css_class("citeline-dropdown")
        self.set_title("Citeline")
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.controller = ScrollController(wpm=settings.get("default_wpm"))
        self.prompt_view = PromptView(
            script or Script(""),
            self.controller,
            font_family=settings.get("font_family"),
            font_size=settings.get("dropdown_font_size"),
            line_spacing=settings.get("line_spacing"),
            flip_horizontal=settings.get("flip_horizontal"),
            flip_vertical=settings.get("flip_vertical"),
        )
        self.prompt_view.set_text_color(rgba(settings.get("text_color")))
        self.prompt_view.set_highlight_color(rgba(settings.get("highlight_color")))
        self.prompt_view.set_hexpand(True)
        self.prompt_view.set_vexpand(True)
        self.prompt_view.connect("jump-requested", self._on_jump)
        self.prompt_view.add_tick_callback(self._on_frame, None)

        self.session = PromptSession(settings, self.prompt_view, self.controller)
        self.session.on_changed = self._sync
        self.session.on_countdown = self._on_countdown
        self.session.on_voice_status = self._on_voice_status
        self.session.on_level = self._on_mic_level
        self.session.on_speed_changed = self._on_session_speed

        self._build_controls()
        self._build_overlays()
        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_: self.controls_revealer.set_reveal_child(True))
        hover.connect("leave", lambda *_: self._maybe_hide_controls())
        self.add_controller(hover)
        self._build_shortcuts()
        self.apply_size()
        self.connect("close-request", self._on_close_request)
        self._time_source = GLib.timeout_add(TIME_REFRESH_MS, self._refresh_time)
        self._sync()

    # --- session shortcuts --------------------------------------------------------------

    @property
    def voice(self):
        return self.session.voice

    @property
    def countdown_active(self) -> bool:
        return self.session.countdown_active

    @property
    def is_running(self) -> bool:
        """Scrolling, counting down, or listening."""
        return self.session.is_running

    @property
    def voice_mode(self) -> bool:
        return self.session.mode == modes.VOICE

    # --- construction --------------------------------------------------------------------

    def _build_controls(self) -> None:
        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.set_tooltip_text(_("Play/Pause (Space)"))
        self.play_button.connect("clicked", lambda *_: self.toggle_playback())
        self.slower_button = Gtk.Button(icon_name="go-down-symbolic", tooltip_text=_("Slower (Down)"))
        self.slower_button.connect("clicked", lambda *_: self.change_speed(-WPM_STEP))
        self.faster_button = Gtk.Button(icon_name="go-up-symbolic", tooltip_text=_("Faster (Up)"))
        self.faster_button.connect("clicked", lambda *_: self.change_speed(+WPM_STEP))
        restart = Gtk.Button(icon_name="media-skip-backward-symbolic", tooltip_text=_("Back to start"))
        restart.connect("clicked", lambda *_: self.restart())
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text=_("Hide (Esc)"))
        close.connect("clicked", lambda *_: self.slide_up())
        self.mic_button = Gtk.ToggleButton(icon_name="audio-input-microphone-symbolic")
        self.mic_button.set_tooltip_text(_("Follow my words (V)"))
        self.mic_button.set_active(self.session.mode == modes.VOICE)
        self.mic_button.connect("toggled", self._on_mic_toggled)
        self.wpm_label = Gtk.Label()
        self.wpm_label.set_width_chars(9)
        self.sections_button = SectionsButton(self.jump_to_section)
        self.sections_button.popover.connect("closed", lambda *_: self._maybe_hide_controls())

        # Drag sideways to sit the panel under your camera.
        self.drag_handle = Gtk.Image(icon_name="list-drag-handle-symbolic")
        self.drag_handle.add_css_class("drag-handle")
        self.drag_handle.set_tooltip_text(_("Drag to move sideways · double-click to re-centre"))
        drag = Gtk.GestureDrag()
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.drag_handle.add_controller(drag)
        recentre = Gtk.GestureClick()
        recentre.connect("pressed", lambda _g, n, *_: n == 2 and self.set_offset(0))
        self.drag_handle.add_controller(recentre)

        box = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
        box.set_margin_bottom(10)
        box.add_css_class("dropdown-controls")
        for child in (self.drag_handle, restart, self.slower_button, self.play_button,
                      self.faster_button, self.wpm_label, self.mic_button,
                      self.sections_button, close):
            if isinstance(child, (Gtk.Button, Gtk.MenuButton)):  # ToggleButton is a Button
                child.add_css_class("flat")
                child.add_css_class("circular")
            box.append(child)

        self.controls_revealer = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.CROSSFADE,
            valign=Gtk.Align.END, halign=Gtk.Align.CENTER,
        )
        self.controls_revealer.set_child(box)
        self.controls_revealer.set_reveal_child(False)

    def _build_overlays(self) -> None:
        self.countdown_label = Gtk.Label()
        self.countdown_label.add_css_class("dropdown-countdown")
        self.countdown_label.set_can_target(False)
        self.countdown_label.set_visible(False)

        self.status_label = Gtk.Label(halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        self.status_label.add_css_class("dropdown-status")
        self.status_label.set_margin_top(8)
        self.status_label.set_wrap(True)
        self.status_label.set_max_width_chars(60)
        self.status_label.set_can_target(False)
        self.status_label.set_visible(False)

        # Live mic meter (top-right) while listening: proof it can hear you.
        self.mic_level = Gtk.LevelBar(min_value=0, max_value=1, valign=Gtk.Align.CENTER)
        self.mic_level.set_size_request(56, 6)
        self.mic_indicator = Gtk.Box(spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.START)
        self.mic_indicator.add_css_class("dropdown-mic")
        self.mic_indicator.set_margin_top(8)
        self.mic_indicator.set_margin_end(10)
        self.mic_indicator.append(Gtk.Image(icon_name="audio-input-microphone-symbolic"))
        self.mic_indicator.append(self.mic_level)
        self.mic_indicator.set_can_target(False)
        self.mic_indicator.set_visible(False)

        # Time left / pace (top-left)
        self.time_label = Gtk.Label(halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.time_label.add_css_class("dropdown-time")
        self.time_label.set_margin_top(8)
        self.time_label.set_margin_start(10)
        self.time_label.set_can_target(False)
        self.time_label.set_visible(False)

        overlay = Gtk.Overlay()
        overlay.set_child(self.prompt_view)
        for child in (self.controls_revealer, self.countdown_label, self.status_label,
                      self.mic_indicator, self.time_label):
            overlay.add_overlay(child)
        overlay.add_css_class("citeline-panel")
        overlay.set_overflow(Gtk.Overflow.HIDDEN)  # clip to the rounded corners
        self.set_child(overlay)

    def _build_shortcuts(self) -> None:
        sc = Gtk.ShortcutController()
        sc.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def add(key, fn):
            sc.add_shortcut(Gtk.Shortcut(
                trigger=Gtk.KeyvalTrigger(keyval=Gdk.keyval_from_name(key), modifiers=0),
                action=Gtk.CallbackAction.new(lambda *_: fn() or True),
            ))

        add("space", self.toggle_playback)
        add("Up", lambda: self.change_speed(+WPM_STEP))
        add("Down", lambda: self.change_speed(-WPM_STEP))
        add("Escape", self.slide_up)
        add("v", lambda: self.mic_button.set_active(not self.mic_button.get_active()))
        add("Page_Down", lambda: self.session.step_section(+1))
        add("Page_Up", lambda: self.session.step_section(-1))
        self.add_controller(sc)

    # --- script / settings ------------------------------------------------------------------

    def set_script(self, script: Script) -> None:
        self.prompt_view.apply_typography(
            self.settings.get("font_family"),
            self.settings.get("dropdown_font_size"),
            self.settings.get("line_spacing"),
        )
        self.session.set_script(script)

    def apply_settings(self) -> None:
        """Re-read typography/colour/flip/size/mode after a settings change."""
        self.prompt_view.apply_typography(
            self.settings.get("font_family"),
            self.settings.get("dropdown_font_size"),
            self.settings.get("line_spacing"),
        )
        self.prompt_view.set_text_color(rgba(self.settings.get("text_color")))
        self.prompt_view.set_highlight_color(rgba(self.settings.get("highlight_color")))
        self.prompt_view.apply_flip(
            self.settings.get("flip_horizontal"), self.settings.get("flip_vertical")
        )
        self.session.apply_settings()
        self.apply_size()
        self._sync()

    def apply_size(self) -> None:
        width, height = self.settings.get("dropdown_width"), self.settings.get("dropdown_height")
        self.set_size_request(width, height)
        self.set_default_size(width, height)
        if self.state == SHOWN and self.placement.active:
            GLib.idle_add(self.placement.reposition)

    def set_offset(self, offset: float) -> None:
        """Horizontal offset from the screen centre (logical px); saved."""
        self.settings.set("dropdown_offset", int(round(offset)))
        self.settings.save()
        if self.state == SHOWN:
            self.placement.reposition()

    # --- modes ------------------------------------------------------------------------------

    def set_mode(self, mode: str) -> None:
        """Switch scroll mode from outside (editor, Settings); doesn't call back."""
        self.session.set_mode(mode)

    def set_voice_mode(self, enabled: bool) -> None:
        if self.mic_button.get_active() != enabled:
            self.mic_button.set_active(enabled)

    def toggle_voice(self) -> None:
        self.mic_button.set_active(not self.mic_button.get_active())

    def _on_mic_toggled(self, button) -> None:
        if button.get_active() == self.voice_mode:
            return  # in sync already (set from the session)
        mode = self.session.toggle_voice()
        if self.on_mode_changed:
            self.on_mode_changed(mode)
        if self.on_voice_changed:
            self.on_voice_changed(mode == modes.VOICE)
        self._notify()

    def _on_voice_status(self, state: str, detail: str) -> None:
        if state == voice_follow.ERROR:
            self._show_status(detail)
            self.controls_revealer.set_reveal_child(True)
        elif state == voice_follow.DOWNLOADING:
            self._show_status(download_text(self.voice.spec, detail))
        elif state == voice_follow.LISTENING and detail:
            self._show_status(detail)  # can't hear you, wrong language, ...
            GLib.timeout_add_seconds(8, self._hide_notice, detail)
        else:
            self.status_label.set_visible(False)
        self._notify()

    def _show_status(self, text: str) -> None:
        self.status_label.set_text(text)
        self.status_label.set_visible(True)

    def _hide_notice(self, text: str) -> bool:
        if self.status_label.get_text() == text and self.voice.state == voice_follow.LISTENING:
            self.status_label.set_visible(False)
        return GLib.SOURCE_REMOVE

    def _on_mic_level(self, level: float) -> None:
        self.mic_level.set_value(level)

    # --- playback -----------------------------------------------------------------------------

    def toggle_playback(self) -> None:
        self.session.toggle()
        # Controls stay up while paused (and during the countdown); out of the way when going.
        self.controls_revealer.set_reveal_child(
            not self.session.is_running or self.session.countdown_active)
        self._notify()

    def start(self) -> None:
        """Slide down (if needed) and begin playback, with countdown if enabled."""
        self.slide_down()
        if not self.session.is_running:
            self.toggle_playback()

    def restart(self) -> None:
        self.session.restart()

    def jump_to_section(self, index: int) -> None:
        self.session.jump_to_section(index)

    def change_speed(self, delta: float) -> None:
        """User changed speed here (keys/buttons/tray scroll): tell listeners."""
        self.session.change_speed(delta)

    def set_speed(self, wpm: float) -> None:
        """Set speed from outside (e.g. the editor slider); doesn't call back."""
        self.session.set_speed(wpm)

    def _on_session_speed(self, wpm: float) -> None:
        if self.on_speed_changed:
            self.on_speed_changed(wpm)

    def _on_countdown(self, digit) -> None:
        if digit is None:
            self.countdown_label.set_visible(False)
            self.prompt_view.set_opacity(1.0)
            if self.session.is_running:
                self.controls_revealer.set_reveal_child(False)
            self._notify()
        else:
            self.countdown_label.set_text(str(digit))
            self.countdown_label.set_visible(True)
            self.prompt_view.set_opacity(COUNTDOWN_DIM)

    def _sync(self) -> None:
        """Bring buttons and labels in line with the session."""
        mode = self.session.mode
        self.play_button.set_icon_name(
            "media-playback-pause-symbolic" if self.session.is_running
            else "media-playback-start-symbolic")
        timed = mode != modes.VOICE
        self.slower_button.set_visible(timed)
        self.faster_button.set_visible(timed)
        if self.mic_button.get_active() != (mode == modes.VOICE):
            self.mic_button.set_active(mode == modes.VOICE)
        self.wpm_label.set_text(speed_text(mode, self.controller.wpm, self.voice))
        listening = ((mode == modes.VOICE and self.voice.state == voice_follow.LISTENING)
                     or (mode == modes.ACTIVATED and self.session.activity.running))
        self.mic_indicator.set_visible(listening)
        if not listening:
            self.mic_level.set_value(0)
        self.sections_button.set_sections(self.session.sections)
        self._refresh_time()

    def _refresh_time(self) -> bool:
        text = self.session.time_text() if self.settings.get("show_time") else ""
        self.time_label.set_text(text)
        self.time_label.set_visible(bool(text) and self.state != HIDDEN)
        return GLib.SOURCE_CONTINUE

    def _maybe_hide_controls(self) -> None:
        if self.session.is_running and not self.sections_button.get_active():
            self.controls_revealer.set_reveal_child(False)

    def _on_jump(self, view, fraction: float) -> None:
        self.session.jump_to_fraction(fraction)

    def _on_frame(self, widget, clock, _data) -> bool:
        now = clock.get_frame_time()
        dt = min((now - self._last_frame_us) / 1e6, 0.25) if self._last_frame_us is not None else 0.0
        self._last_frame_us = now
        if self.session.tick(dt):
            widget.queue_draw()
        return GLib.SOURCE_CONTINUE

    # --- moving sideways -------------------------------------------------------------------------

    def _on_drag_update(self, _gesture, dx, _dy) -> None:
        self.placement.nudge(dx * self.get_scale_factor())

    def _on_drag_end(self, _gesture, dx, _dy) -> None:
        if abs(dx) >= 2:
            self.set_offset(self.settings.get("dropdown_offset") + dx)

    # --- slide in/out ------------------------------------------------------------------------------

    def slide_down(self) -> None:
        if self.state in (SHOWN, SHOWING):
            self.present()
            return
        if not self.get_realized():
            self.realize()
        if not self.placement.setup():  # not X11: plain window
            self.present()
            self._set_state(SHOWN)
            return
        from_hidden = self.state == HIDDEN
        self.present()
        self._set_state(SHOWING)
        self.placement.slide_in(from_hidden, lambda: self._set_state(SHOWN))

    def slide_up(self) -> None:
        if self.state in (HIDDEN, HIDING):
            return
        # Hidden means paused: reopening resumes where you left off.
        self.session.pause()
        if not self.placement.active:
            self.set_visible(False)
            self._set_state(HIDDEN)
            return
        self._set_state(HIDING)

        def done():
            self.set_visible(False)
            self._set_state(HIDDEN)

        self.placement.slide_out(done)

    def toggle(self) -> None:
        if self.state in (SHOWN, SHOWING):
            self.slide_up()
        else:
            self.slide_down()

    def _set_state(self, state: str) -> None:
        self.state = state
        self._refresh_time()
        self._notify()

    def _notify(self) -> None:
        if self.on_state_changed:
            self.on_state_changed(self)

    def _on_close_request(self, *_):
        self.slide_up()
        return True  # keep the window; the app lives in the tray
