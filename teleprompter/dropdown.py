"""DropdownWindow: the prompter panel that slides down from the top of the screen.

Like Textream's notch: a dark panel with rounded bottom corners, centred
under the top bar, above other windows. Hovering reveals the controls;
Space/Up/Down/Esc work while it has focus.

On X11 (including XWayland) it's placed and animated with libX11 — see
overlay.py. Elsewhere it falls back to an ordinary window.
"""

import math

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from teleprompter.countdown import Countdown  # noqa: E402
from teleprompter.overlay import SLIDE_MS, X11, drop_position, slide_y  # noqa: E402
from teleprompter.prompt_view import PromptView  # noqa: E402
from teleprompter.script import Script  # noqa: E402
from teleprompter.scroll_controller import ScrollController  # noqa: E402
from teleprompter import voice_follow  # noqa: E402
from teleprompter.voice_follow import VoiceFollow  # noqa: E402

WPM_STEP = 10
COUNTDOWN_INTERVAL_MS = 100
COUNTDOWN_DIM = 0.25  # script opacity behind the 3-2-1, so the digit reads clearly

CSS = """
window.teleprompter-dropdown { background: transparent; }
.teleprompter-panel {
  background: #0b0b0f;
  border-radius: 0 0 22px 22px;
  border: 1px solid rgba(255,255,255,0.08);
  border-top: none;
}
.teleprompter-panel .dropdown-controls {
  background: rgba(30,30,36,0.92);
  border-radius: 14px;
  padding: 4px 8px;
}
.teleprompter-panel .dropdown-countdown {
  font-size: 54pt; font-weight: 800; color: white;
}
.teleprompter-panel .dropdown-mic {
  background: rgba(30,30,36,0.85); border-radius: 10px; padding: 3px 8px;
}
.teleprompter-panel .dropdown-mic levelbar block.filled { background: #ffc94d; }
.teleprompter-panel .dropdown-mic levelbar block.empty { background: rgba(255,255,255,0.15); }
.teleprompter-panel .dropdown-status {
  background: rgba(30,30,36,0.92); color: white;
  border-radius: 10px; padding: 4px 10px; font-size: 10pt;
}
"""

HIDDEN, SHOWING, SHOWN, HIDING = "hidden", "showing", "shown", "hiding"


def _x11_xid(surface):
    """XID of a GdkX11 surface, or None when not on the X11 backend."""
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
    except (ValueError, ImportError):
        return None
    if not isinstance(surface, GdkX11.X11Surface):
        return None
    return GdkX11.X11Surface.get_xid(surface)


class DropdownWindow(Gtk.Window):
    """The drop-down prompter. Owns its own ScrollController."""

    def __init__(self, settings, script: Script | None = None, application=None) -> None:
        super().__init__(application=application, decorated=False, resizable=False)
        self.settings = settings
        self.state = HIDDEN
        self.countdown_active = False
        self._countdown: Countdown | None = None
        self._countdown_source: int | None = None
        self._last_frame_us: int | None = None
        self._slide = None  # (start_y, end_y, start_us, on_done)
        self._x11: X11 | None = None
        self._xid: int | None = None
        self._pos = None
        self.on_state_changed = None  # callback(window), e.g. to update the tray menu
        self.on_speed_changed = None  # callback(wpm) when the user changes speed here
        self.on_voice_changed = None  # callback(enabled) when the mic toggle is flipped here

        self.add_css_class("teleprompter-dropdown")
        self.set_title("Teleprompter")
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
        color = Gdk.RGBA()
        color.parse(settings.get("text_color"))
        self.prompt_view.set_text_color(color)
        self.prompt_view.set_hexpand(True)
        self.prompt_view.set_vexpand(True)
        self.prompt_view.connect("jump-requested", self._on_jump)
        self.prompt_view.add_tick_callback(self._on_frame, None)
        highlight = Gdk.RGBA()
        highlight.parse(settings.get("highlight_color"))
        self.prompt_view.set_highlight_color(highlight)

        self.voice = VoiceFollow(
            self.prompt_view, self.controller, on_status=self._on_voice_status,
            language=settings.get("voice_language"),
            model_id=settings.get("voice_model"),
            microphone=settings.get("microphone"),
            on_level=self._on_mic_level,
        )

        self._build_controls()

        self.countdown_label = Gtk.Label()
        self.countdown_label.add_css_class("dropdown-countdown")
        self.countdown_label.set_can_target(False)
        self.countdown_label.set_visible(False)

        overlay = Gtk.Overlay()
        overlay.set_child(self.prompt_view)
        overlay.add_overlay(self.controls_revealer)
        overlay.add_overlay(self.countdown_label)
        self.status_label = Gtk.Label(halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        self.status_label.add_css_class("dropdown-status")
        self.status_label.set_margin_top(8)
        self.status_label.set_wrap(True)
        self.status_label.set_max_width_chars(60)
        self.status_label.set_can_target(False)
        self.status_label.set_visible(False)
        overlay.add_overlay(self.status_label)

        # Live mic meter (top-right) while listening: proof it can hear you.
        self.mic_level = Gtk.LevelBar(min_value=0, max_value=1, valign=Gtk.Align.CENTER)
        self.mic_level.set_size_request(56, 6)
        mic_icon = Gtk.Image(icon_name="audio-input-microphone-symbolic")
        self.mic_indicator = Gtk.Box(spacing=6, halign=Gtk.Align.END, valign=Gtk.Align.START)
        self.mic_indicator.add_css_class("dropdown-mic")
        self.mic_indicator.set_margin_top(8)
        self.mic_indicator.set_margin_end(10)
        self.mic_indicator.append(mic_icon)
        self.mic_indicator.append(self.mic_level)
        self.mic_indicator.set_can_target(False)
        self.mic_indicator.set_visible(False)
        overlay.add_overlay(self.mic_indicator)
        overlay.add_css_class("teleprompter-panel")
        overlay.set_overflow(Gtk.Overflow.HIDDEN)  # clip to the rounded corners
        self.set_child(overlay)

        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_: self.controls_revealer.set_reveal_child(True))
        hover.connect("leave", lambda *_: self._maybe_hide_controls())
        self.add_controller(hover)
        self._build_shortcuts()
        self.apply_size()
        self.connect("close-request", self._on_close_request)
        self._sync_voice_controls()

    # --- construction -------------------------------------------------------------

    def _build_controls(self) -> None:
        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.set_tooltip_text("Play/Pause (Space)")
        self.play_button.connect("clicked", lambda *_: self.toggle_playback())
        slower = self.slower_button = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="Slower (Down)")
        slower.connect("clicked", lambda *_: self.change_speed(-WPM_STEP))
        faster = self.faster_button = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Faster (Up)")
        faster.connect("clicked", lambda *_: self.change_speed(+WPM_STEP))
        self.mic_button = Gtk.ToggleButton(icon_name="audio-input-microphone-symbolic")
        self.mic_button.set_tooltip_text("Follow my voice (V)")
        self.mic_button.set_active(self.settings.get("voice_follow"))
        self.mic_button.connect("toggled", self._on_mic_toggled)
        restart = Gtk.Button(icon_name="media-skip-backward-symbolic", tooltip_text="Back to start")
        restart.connect("clicked", lambda *_: self.restart())
        close = Gtk.Button(icon_name="window-close-symbolic", tooltip_text="Hide (Esc)")
        close.connect("clicked", lambda *_: self.slide_up())
        self.wpm_label = Gtk.Label(label=self._wpm_text())
        self.wpm_label.set_width_chars(8)

        box = Gtk.Box(spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
        box.set_margin_bottom(10)
        box.add_css_class("dropdown-controls")
        for child in (restart, slower, self.play_button, faster, self.wpm_label, self.mic_button, close):
            if isinstance(child, (Gtk.Button, Gtk.ToggleButton)):
                child.add_css_class("flat")
                child.add_css_class("circular")
            box.append(child)

        self.controls_revealer = Gtk.Revealer(
            transition_type=Gtk.RevealerTransitionType.CROSSFADE,
            valign=Gtk.Align.END, halign=Gtk.Align.CENTER,
        )
        self.controls_revealer.set_child(box)
        self.controls_revealer.set_reveal_child(False)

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
        self.add_controller(sc)

    # --- script / settings ----------------------------------------------------------

    def set_script(self, script: Script) -> None:
        self._cancel_countdown()
        self.controller.pause()
        self.prompt_view.script = script
        self.controller.set_word_count(script.word_count)
        self.prompt_view.apply_typography(
            self.settings.get("font_family"),
            self.settings.get("dropdown_font_size"),
            self.settings.get("line_spacing"),
        )
        self.controller.jump_to_fraction(0.0)
        self.voice.set_script(script.text)
        self._update_play_icon()

    def apply_settings(self) -> None:
        """Re-read typography/colour/flip/size after a settings change."""
        self.prompt_view.apply_typography(
            self.settings.get("font_family"),
            self.settings.get("dropdown_font_size"),
            self.settings.get("line_spacing"),
        )
        color = Gdk.RGBA()
        color.parse(self.settings.get("text_color"))
        self.prompt_view.set_text_color(color)
        self.prompt_view.apply_flip(
            self.settings.get("flip_horizontal"), self.settings.get("flip_vertical")
        )
        highlight = Gdk.RGBA()
        highlight.parse(self.settings.get("highlight_color"))
        self.prompt_view.set_highlight_color(highlight)
        self.voice.set_microphone(self.settings.get("microphone"))
        self.voice.set_model(self.settings.get("voice_language"), self.settings.get("voice_model"))
        if self.mic_button.get_active() != self.settings.get("voice_follow"):
            self.mic_button.set_active(self.settings.get("voice_follow"))
        self.apply_size()

    def apply_size(self) -> None:
        self.set_size_request(self.settings.get("dropdown_width"), self.settings.get("dropdown_height"))
        self.set_default_size(self.settings.get("dropdown_width"), self.settings.get("dropdown_height"))
        if self.state == SHOWN and self._xid is not None:
            GLib.idle_add(self._reposition)

    # --- voice follow --------------------------------------------------------------------

    @property
    def voice_mode(self) -> bool:
        return self.mic_button.get_active()

    @property
    def is_running(self) -> bool:
        """Scrolling, counting down, or listening."""
        return self.controller.is_playing or self.countdown_active or self.voice.listening

    def set_voice_mode(self, enabled: bool) -> None:
        """Turn voice follow on/off (from outside, e.g. Settings)."""
        if self.mic_button.get_active() != enabled:
            self.mic_button.set_active(enabled)

    def _on_mic_toggled(self, button) -> None:
        enabled = button.get_active()
        was_running = self.is_running
        if enabled:
            self._cancel_countdown()
            self.controller.pause()
            if was_running:
                self.voice.start()
            else:
                self.voice._set(voice_follow.PAUSED)
        else:
            self.voice.disable()
            if was_running:
                self._play()
        if self.settings.get("voice_follow") != enabled:
            self.settings.set("voice_follow", enabled)
            self.settings.save()
            if self.on_voice_changed:
                self.on_voice_changed(enabled)
        self._sync_voice_controls()
        self._update_play_icon()
        self._notify()

    def _sync_voice_controls(self) -> None:
        voice = self.voice_mode
        self.slower_button.set_visible(not voice)
        self.faster_button.set_visible(not voice)
        self.wpm_label.set_text(self._voice_text() if voice else self._wpm_text())

    def _voice_text(self) -> str:
        return {
            voice_follow.LISTENING: "Listening",
            voice_follow.LOADING: "Starting…",
            voice_follow.DOWNLOADING: f"Model {self.voice.detail}",
            voice_follow.ERROR: "Mic off",
        }.get(self.voice.state, "Voice")

    def _on_voice_status(self, state: str, detail: str) -> None:
        if state == voice_follow.ERROR:
            self.status_label.set_text(detail)
            self.status_label.set_visible(True)
            self.controls_revealer.set_reveal_child(True)
        elif state == voice_follow.DOWNLOADING:
            self.status_label.set_text(
                f"Downloading the {self.voice.spec.label} speech model "
                f"({self.voice.spec.download_mb} MB)… {detail}")
            self.status_label.set_visible(True)
        elif state == voice_follow.LISTENING and detail:
            self.status_label.set_text(detail)  # switched mic, can't hear you, ...
            self.status_label.set_visible(True)
            GLib.timeout_add_seconds(8, self._hide_notice, detail)
        elif state == voice_follow.LISTENING:
            self.status_label.set_visible(False)
        else:
            self.status_label.set_visible(False)
        listening = state == voice_follow.LISTENING
        self.mic_indicator.set_visible(listening)
        if not listening:
            self.mic_level.set_value(0)
        if self.voice_mode:
            self.wpm_label.set_text(self._voice_text())
        self._update_play_icon()
        self._notify()

    # --- playback ----------------------------------------------------------------------

    def _on_mic_level(self, level: float) -> None:
        self.mic_level.set_value(level)

    def _hide_notice(self, text: str) -> bool:
        if self.status_label.get_text() == text and self.voice.state == voice_follow.LISTENING:
            self.status_label.set_visible(False)
        return GLib.SOURCE_REMOVE

    def toggle_playback(self) -> None:
        if self.voice_mode:
            self.voice.toggle()
            if self.voice.listening:
                self.controls_revealer.set_reveal_child(False)
            else:
                self.controls_revealer.set_reveal_child(True)
            self._update_play_icon()
            self._notify()
            return
        if self.controller.is_playing or self.countdown_active:
            self._cancel_countdown()
            self.controller.pause()
            self.controls_revealer.set_reveal_child(True)
        elif self.settings.get("countdown_enabled") and self.controller.progress_fraction == 0.0:
            self._begin_countdown()
        else:
            self._play()
        self._update_play_icon()
        self._notify()

    def start(self) -> None:
        """Slide down (if needed) and begin playback, with countdown if enabled."""
        self.slide_down()
        if not self.is_running:
            self.toggle_playback()

    def restart(self) -> None:
        self.controller.jump_to_fraction(0.0)
        self.voice.restart()
        self.prompt_view.queue_draw()

    def change_speed(self, delta: float) -> None:
        """User changed speed here (keys/buttons/tray scroll): tell listeners."""
        self.set_speed(self.controller.wpm + delta)
        if self.on_speed_changed:
            self.on_speed_changed(self.controller.wpm)

    def set_speed(self, wpm: float) -> None:
        """Set speed from outside (e.g. the editor slider); doesn't call back."""
        self.controller.set_speed(wpm)
        self.wpm_label.set_text(self._wpm_text())

    def _wpm_text(self) -> str:
        return f"{int(round(self.controller.wpm))} wpm"

    def _play(self) -> None:
        self.controller.play()
        self._last_frame_us = None
        self.controls_revealer.set_reveal_child(False)

    def _begin_countdown(self) -> None:
        self._countdown = Countdown(3.0)
        self._countdown.start()
        self.countdown_active = True
        self.countdown_label.set_text("3")
        self.countdown_label.set_visible(True)
        self.prompt_view.set_opacity(COUNTDOWN_DIM)
        self._countdown_source = GLib.timeout_add(COUNTDOWN_INTERVAL_MS, self._on_countdown_tick)

    def _on_countdown_tick(self) -> bool:
        remaining = self._countdown.tick(COUNTDOWN_INTERVAL_MS / 1000.0)
        if remaining is None:
            self._countdown_source = None
            self.countdown_active = False
            self.countdown_label.set_visible(False)
            self.prompt_view.set_opacity(1.0)
            self._play()
            self._update_play_icon()
            self._notify()
            return GLib.SOURCE_REMOVE
        self.countdown_label.set_text(str(max(1, math.ceil(remaining))))
        return GLib.SOURCE_CONTINUE

    def _cancel_countdown(self) -> None:
        if self._countdown_source is not None:
            GLib.source_remove(self._countdown_source)
            self._countdown_source = None
        self.countdown_active = False
        self.countdown_label.set_visible(False)
        self.prompt_view.set_opacity(1.0)

    def _update_play_icon(self) -> None:
        playing = self.is_running
        self.play_button.set_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic"
        )

    def _maybe_hide_controls(self) -> None:
        if self.controller.is_playing or self.voice.listening:
            self.controls_revealer.set_reveal_child(False)

    def _on_jump(self, view, fraction: float) -> None:
        self.controller.jump_to_fraction(fraction)
        if self.voice_mode:
            self.voice.jump_to_fraction(fraction)
        view.queue_draw()

    def _on_frame(self, widget, clock, _data) -> bool:
        now = clock.get_frame_time()
        dt = min((now - self._last_frame_us) / 1e6, 0.25) if self._last_frame_us is not None else 0.0
        self._last_frame_us = now
        self.controller.tick(dt)
        moved = self.voice_mode and self.voice.tick(dt)
        if self.controller.is_playing or moved:
            widget.queue_draw()
        return GLib.SOURCE_CONTINUE

    # --- slide in/out ---------------------------------------------------------------------

    def slide_down(self) -> None:
        if self.state in (SHOWN, SHOWING):
            self.present()
            return
        if not self.get_realized():
            self.realize()
        self._setup_x11()
        if self._xid is None:  # not X11: plain window
            self.present()
            self._set_state(SHOWN)
            return
        self._pos = self._compute_position()
        start = self._pos.hidden_y if self.state == HIDDEN else self._current_y
        self._x11.move(self._xid, self._pos.x, start)
        self.present()
        self._set_state(SHOWING)
        self._animate(start, self._pos.shown_y, lambda: self._set_state(SHOWN))

    def slide_up(self) -> None:
        if self.state in (HIDDEN, HIDING):
            return
        # Hidden means paused: reopening resumes where you left off.
        self._cancel_countdown()
        self.controller.pause()
        self.voice.stop()
        self._update_play_icon()
        if self._xid is None:
            self.set_visible(False)
            self._set_state(HIDDEN)
            return
        self._pos = self._compute_position()
        self._set_state(HIDING)

        def done():
            self.set_visible(False)
            self._set_state(HIDDEN)

        self._animate(self._current_y, self._pos.hidden_y, done)

    def toggle(self) -> None:
        if self.state in (SHOWN, SHOWING):
            self.slide_up()
        else:
            self.slide_down()

    def _setup_x11(self) -> None:
        if self._xid is not None:
            return
        xid = _x11_xid(self.get_surface())
        if xid is None:
            return
        try:
            self._x11 = self._x11 or X11()
        except OSError:
            return
        self._xid = xid
        self._x11.make_overlay(xid)
        self._current_y = 0

    def _monitor(self):
        """The monitor under the pointer (so it drops on the screen you're using)."""
        monitors = [m for m in self.get_display().get_monitors()]
        pointer = self._x11.pointer() if self._x11 is not None else None
        if pointer is not None:
            px, py = pointer  # device pixels
            for m in monitors:
                g, s = m.get_geometry(), m.get_scale_factor()
                if g.x * s <= px < (g.x + g.width) * s and g.y * s <= py < (g.y + g.height) * s:
                    return m
        return monitors[0]

    def _compute_position(self):
        monitor = self._monitor()
        geo = monitor.get_geometry()
        top = geo.y
        get_workarea = getattr(monitor, "get_workarea", None)
        if get_workarea is not None:
            top = get_workarea().y
        return drop_position(
            monitor_x=geo.x, monitor_width=geo.width, workarea_top=top,
            scale=self.get_scale_factor(),
            width=self.settings.get("dropdown_width"),
            height=self.settings.get("dropdown_height"),
        )

    def _reposition(self) -> bool:
        if self._xid is not None and self.state == SHOWN:
            self._pos = self._compute_position()
            self._current_y = self._pos.shown_y
            self._x11.move(self._xid, self._pos.x, self._pos.shown_y)
        return GLib.SOURCE_REMOVE

    def _animate(self, start_y: int, end_y: int, on_done) -> None:
        start_us = GLib.get_monotonic_time()
        self._slide = (start_y, end_y, start_us, on_done)
        GLib.timeout_add(8, self._slide_step, self._slide)

    def _slide_step(self, slide) -> bool:
        if slide is not self._slide:  # superseded by a newer slide
            return GLib.SOURCE_REMOVE
        start_y, end_y, start_us, on_done = slide
        elapsed_ms = (GLib.get_monotonic_time() - start_us) / 1000.0
        self._current_y = slide_y(start_y, end_y, elapsed_ms)
        self._x11.move(self._xid, self._pos.x, self._current_y)
        if elapsed_ms >= SLIDE_MS:
            self._slide = None
            on_done()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _set_state(self, state: str) -> None:
        self.state = state
        self._notify()

    def _notify(self) -> None:
        if self.on_state_changed:
            self.on_state_changed(self)

    def _on_close_request(self, *_):
        self.slide_up()
        return True  # keep the window; the app lives in the tray
