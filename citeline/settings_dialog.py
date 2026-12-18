"""Adwaita preferences dialog for typography and behavior settings."""

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("PangoCairo", "1.0")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from citeline.i18n import N_, _  # noqa: E402
from citeline.settings import SettingsStore  # noqa: E402


QR_SIZE = 200        # px
QR_QUIET_ZONE = 4    # modules of white border the QR spec asks for
# Short names for the shortcuts in the "System-wide shortcuts" subtitle (shown translated)
SHORTCUT_NAMES = {
    "toggle-prompter": N_("show/hide"),
    "play-pause": N_("play/pause"),
    "faster": N_("faster"),
    "slower": N_("slower"),
    "restart": N_("back to start"),
    "toggle-voice": N_("voice follow"),
}

GSTREAMER_MISSING = N_("Needs GStreamer (gir1.2-gstreamer-1.0 / gstreamer1) to list microphones")


def _shortcut_text(keys: str, shortcut_id: str) -> str:
    """One shortcut in a subtitle, e.g. "Ctrl+Alt+P show/hide"."""
    # Translators: {keys} is a key combination, {action} what it does (e.g. "show/hide")
    return _("{keys} {action}").format(keys=keys, action=_(SHORTCUT_NAMES[shortcut_id]))


def _default_mic_monitor(on_changed):
    from citeline.speech.microphones import MicrophoneMonitor
    return MicrophoneMonitor(on_changed=on_changed)


def _monitor_choices() -> list[tuple[str, str]]:
    """(connector, label) for each connected monitor."""
    display = Gdk.Display.get_default()
    if display is None:
        return []
    from citeline.placement import monitor_label
    return [(m.get_connector(), monitor_label(m)) for m in display.get_monitors()
            if m.get_connector()]


def _default_firewall_check(port: int, address: str | None):
    from citeline import firewall
    return firewall.check(port, address)


class SettingsDialog(Adw.PreferencesDialog):
    """Write-through settings dialog: every change is saved immediately."""

    # Swappable for tests; raises ImportError/ValueError without GStreamer.
    mic_monitor_factory = staticmethod(_default_mic_monitor)
    # Swappable for tests: (port, LAN address) -> firewall.Check. Runs on a thread.
    firewall_check = staticmethod(_default_firewall_check)

    def __init__(
        self,
        store: SettingsStore,
        on_change: Callable[[str, object], None] | None = None,
        remote_status: Callable[[], tuple] | None = None,
        shortcuts=None,
    ) -> None:
        super().__init__(title=_("Settings"))
        self.store = store
        self._on_change = on_change
        # () -> (listening port or None, error or None), from the Application
        self._remote_status = remote_status
        # The Application's system-wide shortcuts: shortcuts_state(), setup_shortcuts(),
        # configure_shortcuts(), add/remove_shortcuts_listener(). None: no app (tests).
        self._shortcuts = shortcuts

        page = Adw.PreferencesPage()
        self.add(page)

        # --- Typography -----------------------------------------------------
        typography = Adw.PreferencesGroup(title=_("Typography"))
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
        typography.add(self._row(_("Font family"), self.font_family_drop))

        self.font_size_spin = Gtk.SpinButton.new_with_range(16, 200, 1)
        self.font_size_spin.set_value(store.get("font_size"))
        self.font_size_spin.connect("value-changed", lambda *_: self._changed("font_size"))
        typography.add(self._row(_("Font size"), self.font_size_spin))

        self.line_spacing_spin = Gtk.SpinButton.new_with_range(0.8, 3.0, 0.1)
        self.line_spacing_spin.set_digits(1)
        self.line_spacing_spin.set_value(store.get("line_spacing"))
        self.line_spacing_spin.connect(
            "value-changed", lambda *_: self._changed("line_spacing")
        )
        typography.add(self._row(_("Line spacing"), self.line_spacing_spin))

        color = Gdk.RGBA()
        if not color.parse(store.get("text_color")):
            color.parse("#ffffff")
        self.color_button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self.color_button.set_rgba(color)
        self.color_button.connect("notify::rgba", lambda *_: self._changed("text_color"))
        typography.add(self._row(_("Text color"), self.color_button))

        # --- Prompter (display) ----------------------------------------------
        display = Adw.PreferencesGroup(title=_("Prompter"))
        page.add(display)

        self._modes = [("dropdown", _("Drop down from the top of the screen")),
                       ("window", _("In the editor window"))]
        self.display_mode_drop = Gtk.DropDown.new_from_strings([label for _key, label in self._modes])
        keys = [key for key, _label in self._modes]
        if store.get("display_mode") in keys:
            self.display_mode_drop.set_selected(keys.index(store.get("display_mode")))
        self.display_mode_drop.connect("notify::selected", lambda *_: self._changed("display_mode"))
        display.add(self._row(_("Show the prompter"), self.display_mode_drop))

        self.dropdown_width_spin = Gtk.SpinButton.new_with_range(360, 2000, 10)
        self.dropdown_width_spin.set_value(store.get("dropdown_width"))
        self.dropdown_width_spin.connect("value-changed", lambda *_: self._changed("dropdown_width"))
        display.add(self._row(_("Drop-down width"), self.dropdown_width_spin))

        self.dropdown_height_spin = Gtk.SpinButton.new_with_range(120, 1000, 10)
        self.dropdown_height_spin.set_value(store.get("dropdown_height"))
        self.dropdown_height_spin.connect("value-changed", lambda *_: self._changed("dropdown_height"))
        display.add(self._row(_("Drop-down height"), self.dropdown_height_spin))

        self.dropdown_font_spin = Gtk.SpinButton.new_with_range(12, 120, 1)
        self.dropdown_font_spin.set_value(store.get("dropdown_font_size"))
        self.dropdown_font_spin.connect("value-changed", lambda *_: self._changed("dropdown_font_size"))
        display.add(self._row(_("Drop-down font size"), self.dropdown_font_spin))

        # Which screen it drops on, and how far from the centre (drag the handle on
        # the drop-down's controls to move it under your camera).
        self._monitors = [("", _("The one under the pointer"))] + _monitor_choices()
        connectors = [c for c, _label in self._monitors]
        if store.get("dropdown_monitor") and store.get("dropdown_monitor") not in connectors:
            # Translators: {name} is a monitor (e.g. "HDMI-1") or a microphone
            self._monitors.append((store.get("dropdown_monitor"), _("{name} (not connected)").format(
                name=store.get("dropdown_monitor"))))
            connectors.append(store.get("dropdown_monitor"))
        self.monitor_drop = Gtk.DropDown.new_from_strings([label for _c, label in self._monitors])
        self.monitor_drop.set_selected(connectors.index(store.get("dropdown_monitor"))
                                       if store.get("dropdown_monitor") in connectors else 0)
        self.monitor_drop.connect("notify::selected", lambda *_: self._changed("dropdown_monitor"))
        display.add(self._row(_("Drop down on"), self.monitor_drop))

        self.offset_spin = Gtk.SpinButton.new_with_range(-4000, 4000, 10)
        self.offset_spin.set_value(store.get("dropdown_offset"))
        self.offset_spin.set_tooltip_text(_("Pixels right (+) or left (−) of the screen centre"))
        self.offset_spin.connect("value-changed", lambda *_: self._changed("dropdown_offset"))
        offset_row = self._row(_("Sideways offset"), self.offset_spin)
        offset_row.set_subtitle(_("Or drag the handle on the drop-down's controls"))
        display.add(offset_row)

        self.show_time_switch = Adw.SwitchRow(title=_("Show time left and pace"))
        self.show_time_switch.set_active(store.get("show_time"))
        self.show_time_switch.connect("notify::active", lambda *_: self._changed("show_time"))
        display.add(self.show_time_switch)

        # --- Behavior ---------------------------------------------------------
        behavior = Adw.PreferencesGroup(title=_("Behavior"))
        page.add(behavior)

        self.countdown_switch = Adw.SwitchRow(title=_("3-second countdown before scrolling"))
        self.countdown_switch.set_active(store.get("countdown_enabled"))
        self.countdown_switch.connect(
            "notify::active", lambda *_: self._changed("countdown_enabled")
        )
        behavior.add(self.countdown_switch)

        self.start_at_login_switch = Adw.SwitchRow(title=_("Start at login"))
        self.start_at_login_switch.set_active(store.get("start_at_login"))
        self.start_at_login_switch.connect("notify::active", lambda *_: self._changed("start_at_login"))
        self.start_at_login_switch.set_subtitle(_("In the system tray, ready to drop down"))
        behavior.add(self.start_at_login_switch)

        self.default_wpm_spin = Gtk.SpinButton.new_with_range(20, 400, 1)
        self.default_wpm_spin.set_value(store.get("default_wpm"))
        self.default_wpm_spin.connect(
            "value-changed", lambda *_: self._changed("default_wpm")
        )
        behavior.add(self._row(_("Default speed (words per minute)"), self.default_wpm_spin))

        from citeline.session import MODE_LABELS, MODES
        self._scroll_modes = list(MODES)
        self.scroll_mode_drop = Gtk.DropDown.new_from_strings([_(MODE_LABELS[m]) for m in MODES])
        if store.get("scroll_mode") in MODES:
            self.scroll_mode_drop.set_selected(MODES.index(store.get("scroll_mode")))
        self.scroll_mode_drop.connect("notify::selected", lambda *_: self._changed("scroll_mode"))
        mode_row = self._row(_("Scrolling"), self.scroll_mode_drop)
        mode_row.set_subtitle(_("Fixed speed · only while you talk · follow the words you say"))
        behavior.add(mode_row)

        self.global_shortcuts_switch = Adw.SwitchRow(title=_("System-wide shortcuts"))
        self.global_shortcuts_switch.set_active(store.get("global_shortcuts"))
        self.global_shortcuts_switch.connect(
            "notify::active", lambda *_: self._changed("global_shortcuts"))
        self.global_shortcuts_switch.set_subtitle(_("Control the prompter while another app has focus"))
        behavior.add(self.global_shortcuts_switch)
        # Its own row under the switch: which keys, and Set Up… / Change…
        self.shortcuts_button = Gtk.Button(label=_("Set Up…"), valign=Gtk.Align.CENTER)
        self.shortcuts_button.connect("clicked", lambda *_: self._on_shortcuts_button())
        self.shortcuts_row = Adw.ActionRow(title=_("Keys"))
        self.shortcuts_row.add_suffix(self.shortcuts_button)
        behavior.add(self.shortcuts_row)
        if self._shortcuts is not None:
            self._shortcuts.add_shortcuts_listener(self._refresh_shortcuts)
            self.connect("closed", lambda *_: self._shortcuts.remove_shortcuts_listener(
                self._refresh_shortcuts))
        self._refresh_shortcuts()

        # --- Voice follow -------------------------------------------------------
        voice = Adw.PreferencesGroup(
            title=_("Voice follow"),
            description=_("Scrolls the drop-down to keep up with your voice and highlights "
                          "the words you've said. Speech is recognised on this computer; "
                          "audio never leaves it. Models download once per language."),
        )
        page.add(voice)

        self.voice_switch = Adw.SwitchRow(title=_("Follow my words"))
        self.voice_switch.set_active(store.get("scroll_mode") == "voice")
        self.voice_switch.connect("notify::active", lambda *_: self._on_voice_switch())
        voice.add(self.voice_switch)

        # Language (searchable), then the models that speak it.
        from citeline.speech.model import SUPPORTED_LANGUAGES, LANGUAGES, language_name
        self._languages = sorted(SUPPORTED_LANGUAGES, key=lambda c: LANGUAGES[c][1])
        self.language_row = Adw.ComboRow(title=_("Language"), enable_search=True)
        self.language_row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.language_row.set_model(Gtk.StringList.new([language_name(c) for c in self._languages]))
        current_language = store.get("voice_language")
        if current_language in self._languages:
            self.language_row.set_selected(self._languages.index(current_language))
        self.language_row.connect("notify::selected", lambda *_: self._on_language_selected())
        voice.add(self.language_row)

        self.model_choice_row = Adw.ComboRow(title=_("Speech model"), use_subtitle=True)
        self._model_ids: list[str] = []
        self._models_updating = False
        self.model_choice_row.connect("notify::selected", lambda *_: self._on_model_selected())
        voice.add(self.model_choice_row)

        self.model_row = Adw.ActionRow(title=_("Model status"))
        self.model_button = Gtk.Button(label=_("Download"), valign=Gtk.Align.CENTER)
        self.model_button.add_css_class("suggested-action")
        self.model_button.connect("clicked", lambda *_: self._download_model())
        self.remove_button = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                        tooltip_text=_("Remove this model to free disk space"))
        self.remove_button.add_css_class("flat")
        self.remove_button.connect("clicked", lambda *_: self._remove_model())
        self.model_row.add_suffix(self.model_button)
        self.model_row.add_suffix(self.remove_button)
        voice.add(self.model_row)
        self._populate_models()

        # Microphone: "System default" first, then every real input.
        self.mic_row = Adw.ComboRow(title=_("Microphone"), use_subtitle=True)
        self._mic_ids: list[str] = []
        self._mic_monitor = None
        self._mic_updating = False
        self.mic_row.connect("notify::selected", lambda *_: self._on_mic_selected())
        voice.add(self.mic_row)

        self.level_bar = Gtk.LevelBar(min_value=0, max_value=1, valign=Gtk.Align.CENTER, hexpand=True)
        self.level_bar.set_size_request(160, -1)
        self.test_button = Gtk.ToggleButton(label=_("Test"), valign=Gtk.Align.CENTER)
        self.test_button.connect("toggled", lambda b: self._toggle_mic_test(b.get_active()))
        self._meter = None
        self.test_row = Adw.ActionRow(title=_("Input level"),
                                      subtitle=_("Speak to check this microphone hears you"))
        self.test_row.add_suffix(self.level_bar)
        self.test_row.add_suffix(self.test_button)
        voice.add(self.test_row)
        self._populate_microphones()
        self.connect("closed", lambda *_: self._shutdown_audio())

        highlight = Gdk.RGBA()
        if not highlight.parse(store.get("highlight_color")):
            highlight.parse("#ffc94d")
        self.highlight_button = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog())
        self.highlight_button.set_rgba(highlight)
        self.highlight_button.connect("notify::rgba", lambda *_: self._changed("highlight_color"))
        voice.add(self._row(_("Spoken-word highlight"), self.highlight_button))

        self._build_remote_group(page)

    # --- phone remote ------------------------------------------------------------

    def _build_remote_group(self, page) -> None:
        remote = Adw.PreferencesGroup(
            title=_("Phone remote"),
            description=_("Control the prompter from a phone or tablet on the same network: "
                          "play/pause, speed, jump, and send a new script. Anyone with the link "
                          "can control the prompter, so share it only with your crew."),
        )
        page.add(remote)
        self.remote_group = remote

        self.remote_switch = Adw.SwitchRow(title=_("Allow phone remote"))
        self.remote_switch.set_active(self.store.get("remote_enabled"))
        self.remote_switch.connect("notify::active", lambda *_: self._on_remote_switch())
        self.remote_switch_row = self.remote_switch
        remote.add(self.remote_switch_row)

        self.remote_qr = Gtk.DrawingArea(halign=Gtk.Align.CENTER)
        self.remote_qr.set_content_width(QR_SIZE)
        self.remote_qr.set_content_height(QR_SIZE)
        self.remote_qr.set_margin_top(12)
        self.remote_qr.set_margin_bottom(12)
        self.remote_qr.set_draw_func(self._draw_qr)
        self.remote_qr.set_tooltip_text(_("Scan with your phone's camera"))
        self._qr_modules = None
        self.remote_qr_row = Adw.PreferencesRow(activatable=False)
        self.remote_qr_row.set_child(self.remote_qr)
        # Groups can't insert rows mid-way, so the links (rebuilt on every change)
        # get their own group between the switch and the options.
        self.remote_links_group = Adw.PreferencesGroup()
        page.add(self.remote_links_group)
        self.remote_links_group.add(self.remote_qr_row)
        self.remote_url_rows: list[Adw.ActionRow] = []
        self.remote_urls: list[str] = []
        self._build_firewall_group(page)
        self.remote_options_group = Adw.PreferencesGroup()
        page.add(self.remote_options_group)

        self.remote_new_link = Gtk.Button(label=_("New link"), valign=Gtk.Align.CENTER)
        self.remote_new_link.connect("clicked", lambda *_: self._new_remote_link())
        self.remote_new_link_row = Adw.ActionRow(
            title=_("New link"), subtitle=_("Makes a new secret link; the old one stops working"))
        self.remote_new_link_row.add_suffix(self.remote_new_link)
        self.remote_options_group.add(self.remote_new_link_row)

        self.remote_port_spin = Gtk.SpinButton.new_with_range(1024, 65535, 1)
        self.remote_port_spin.set_value(self.store.get("remote_port") or 8765)
        self.remote_port_spin.connect("value-changed", lambda *_: self._changed("remote_port"))
        self.remote_port_row = self._row(_("Port"), self.remote_port_spin)
        self.remote_port_row.set_subtitle(_("If it's busy, the next free port is used"))
        self.remote_options_group.add(self.remote_port_row)
        self._refresh_remote()

    # --- system-wide shortcuts -----------------------------------------------------

    def _refresh_shortcuts(self) -> None:
        """Say whether the shortcuts work, and offer to set them up or change them."""
        from citeline.shortcuts import NEEDS_SETUP, READY, SHORTCUTS, STARTING

        if not self.global_shortcuts_switch.get_active():
            state, bound = "off", {}
        elif self._shortcuts is None:
            state, bound = NEEDS_SETUP, {}
        else:
            state, bound = self._shortcuts.shortcuts_state()
        defaults = " · ".join(_shortcut_text(s.label, s.id) for s in SHORTCUTS)
        subtitles = {
            # Translators: {shortcuts} lists the default keys, e.g. "Ctrl+Alt+P show/hide · …"
            "off": _("Off ({shortcuts})").format(shortcuts=defaults),
            STARTING: _("Checking…"),
            READY: " · ".join(_shortcut_text(bound[s.id] or s.label, s.id)
                              for s in SHORTCUTS if s.id in bound),
            NEEDS_SETUP: _("Not set up yet. Set Up asks your desktop to add {shortcuts} "
                           "(you can pick other keys there).").format(shortcuts=defaults),
        }
        self.shortcuts_row.set_subtitle(subtitles.get(
            state, _("Your desktop doesn't offer system-wide shortcuts ({shortcuts})").format(
                shortcuts=defaults)))
        self.shortcuts_button.set_label(_("Change…") if state == READY else _("Set Up…"))
        self.shortcuts_button.set_visible(state in (READY, NEEDS_SETUP))
        self.shortcuts_state = state

    def _on_shortcuts_button(self) -> None:
        from citeline.shortcuts import READY
        if self._shortcuts is None:
            return
        if self.shortcuts_state == READY:
            self._shortcuts.configure_shortcuts()
        else:
            self._shortcuts.setup_shortcuts()

    def _build_firewall_group(self, page) -> None:
        """Whether the firewall lets the phone in, and the command that fixes it."""
        self.firewall_group = Adw.PreferencesGroup()
        page.add(self.firewall_group)
        self.firewall_result = None
        self._firewall_generation = 0

        self.firewall_icon = Gtk.Image(icon_name="content-loading-symbolic")
        self.firewall_row = Adw.ActionRow(title=_("Checking the firewall…"), use_markup=False)
        self.firewall_row.add_prefix(self.firewall_icon)
        self.firewall_recheck = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER,
                                           tooltip_text=_("Check again"))
        self.firewall_recheck.add_css_class("flat")
        self.firewall_recheck.connect("clicked", lambda *_: self._check_firewall())
        self.firewall_row.add_suffix(self.firewall_recheck)
        self.firewall_group.add(self.firewall_row)

        self.firewall_command_row = Adw.ActionRow(title_selectable=True, use_markup=False)
        self.firewall_command_row.add_css_class("monospace")
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text=_("Copy command"))
        copy.add_css_class("flat")
        copy.connect("clicked", lambda *_: self._copy(self.firewall_result.fix_command))
        self.firewall_command_row.add_suffix(copy)
        self.firewall_fix_button = Gtk.Button(label=_("Fix Now"), valign=Gtk.Align.CENTER,
                                              tooltip_text=_("Asks for your password"))
        self.firewall_fix_button.add_css_class("suggested-action")
        self.firewall_fix_button.connect("clicked", lambda *_: self._fix_firewall())
        self.firewall_command_row.add_suffix(self.firewall_fix_button)
        self.firewall_command_row.set_visible(False)
        self.firewall_group.add(self.firewall_command_row)

    def _check_firewall(self) -> None:
        """Check (on a thread: it waits on D-Bus) whether a phone can reach the remote."""
        import threading
        from urllib.parse import urlsplit

        if not self.remote_urls:
            return
        url = urlsplit(self.remote_urls[0])
        port, address = url.port, url.hostname
        self._firewall_generation += 1
        generation = self._firewall_generation
        self.firewall_icon.set_from_icon_name("content-loading-symbolic")
        self.firewall_row.set_title(_("Checking the firewall…"))
        self.firewall_row.set_subtitle("")
        self.firewall_command_row.set_visible(False)
        check = self.firewall_check

        def work():
            try:
                result = check(port, address)
            except Exception as exc:  # noqa: BLE001 - a check must never break Settings
                from citeline import firewall
                result = firewall.Check(firewall.UNKNOWN, port, detail=str(exc))
            GLib.idle_add(self._show_firewall, generation, result)

        threading.Thread(target=work, name="firewall-check", daemon=True).start()

    def _show_firewall(self, generation: int, result) -> bool:
        from citeline import firewall

        if generation != self._firewall_generation:
            return False  # a newer check (other port/network) is on its way
        self.firewall_result = result
        port, zone = result.port, result.zone
        if result.state == firewall.OPEN:
            icon, title = "emblem-ok-symbolic", _("The firewall lets your network connect")
            if result.backend == "firewalld":
                # Translators: {zone} is a firewalld zone name, e.g. "FedoraWorkstation"
                subtitle = _("firewalld (zone “{zone}”) allows port {port}").format(zone=zone, port=port)
            elif result.backend == "ufw":
                subtitle = _("ufw, the firewall, is turned off")
            else:
                subtitle = _("No firewall found")
        elif result.state == firewall.BLOCKED:
            icon, title = "dialog-warning-symbolic", _("The firewall blocks the phone remote")
            subtitle = _("Your firewall (zone “{zone}”) rejects connections to port {port}, so the "
                         "link won't open on your phone.").format(zone=zone, port=port)
        elif result.state == firewall.MAYBE:
            icon, title = "dialog-warning-symbolic", _("The firewall (ufw) may block the phone remote")
            subtitle = (_("Citeline can't check ufw from inside its sandbox. ufw is off by default; "
                          "if you've turned it on, it blocks the link.")
                        if firewall.in_flatpak() else
                        _("ufw is on, and its rules can't be read without root. If the link doesn't "
                          "open on your phone, allow the port."))
        else:
            icon, title = "dialog-question-symbolic", _("Couldn't check the firewall")
            subtitle = f"{result.detail[:1].upper()}{result.detail[1:]}" if result.detail else ""
        self.firewall_icon.set_from_icon_name(icon)
        self.firewall_row.set_title(title)
        self.firewall_row.set_subtitle(subtitle)

        needs_fix = result.state in (firewall.BLOCKED, firewall.MAYBE) and bool(result.fix_argvs())
        self.firewall_command_row.set_visible(needs_fix)
        if needs_fix:
            can_fix = firewall.can_fix_here(result)
            how = (_("Click Fix Now (asks for your password), or run this in a terminal.")
                   if can_fix else
                   _("Run this in a terminal (the app can't change the firewall from its sandbox).")
                   if firewall.in_flatpak() else _("Run this in a terminal."))
            if result.subnet:
                # Translators: {subnet} is e.g. "192.168.1.0/24"
                allows = _("It allows port {port} only from your local network ({subnet}); run it "
                           "again if you move to another network.").format(port=port, subnet=result.subnet)
            else:
                allows = _("It allows port {port} only; run it again if you move to another "
                           "network.").format(port=port)
            self.firewall_command_row.set_title(result.fix_command)
            # Translators: how to run the command, then what it does
            self.firewall_command_row.set_subtitle(_("{how} {allows}").format(how=how, allows=allows))
            self.firewall_fix_button.set_visible(can_fix)
            self.firewall_fix_button.set_sensitive(True)
        return False

    def _fix_firewall(self) -> None:
        """Run the fix through pkexec (one password prompt), then check again."""
        from citeline import firewall

        result = self.firewall_result
        if result is None:
            return
        self.firewall_fix_button.set_sensitive(False)
        try:
            proc = Gio.Subprocess.new(firewall.pkexec_argv(result),
                                      Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error as exc:
            self.firewall_row.set_subtitle(_("Couldn't run pkexec: {error}").format(error=exc.message))
            self.firewall_fix_button.set_sensitive(True)
            return

        def done(proc, res):
            try:
                _ok, _out, err = proc.communicate_utf8_finish(res)
            except GLib.Error as exc:
                err = exc.message
            status = proc.get_exit_status() if proc.get_if_exited() else -1
            if status == 0:
                self._check_firewall()
                return
            self.firewall_fix_button.set_sensitive(True)
            reason = (err or "").strip() or _("exit status {status}").format(status=status)
            message = (_("Cancelled") if status in (126, 127)
                       else _("Didn't work: {reason}").format(reason=reason))
            self.firewall_row.set_subtitle(message)

        proc.communicate_utf8_async(None, None, done)

    def _on_remote_switch(self) -> None:
        if self.remote_switch.get_active():
            from citeline.remote import ensure_token
            ensure_token(self.store)
        self._changed("remote_enabled")

    def _new_remote_link(self) -> None:
        from citeline.remote import new_token
        self.store.set("remote_token", new_token())
        self.store.save()
        if self._on_change is not None:
            self._on_change("remote_token", self.store.get("remote_token"))
        self._refresh_remote()

    def _refresh_remote(self) -> None:
        """Show the link(s), QR code and controls for the current remote state."""
        from citeline.remote import remote_urls

        enabled = self.store.get("remote_enabled")
        port, error = self._remote_status() if self._remote_status is not None else (None, None)
        port = port or self.store.get("remote_port")
        for row in self.remote_url_rows:
            self.remote_links_group.remove(row)
        self.remote_url_rows = []
        self.remote_urls = remote_urls(port, self.store.get("remote_token")) if enabled else []

        if enabled and error:
            self.remote_switch_row.set_subtitle(_("Couldn't start: {error}").format(error=error))
        elif enabled and not self.remote_urls:
            self.remote_switch_row.set_subtitle(_("No network connection found"))
        elif enabled:
            self.remote_switch_row.set_subtitle(
                _("Open this link on your phone (same Wi-Fi or network)"))
        else:
            self.remote_switch_row.set_subtitle(_("Off"))
        for url in self.remote_urls:
            row = Adw.ActionRow(title=url, title_selectable=True)
            row.add_css_class("monospace")
            copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER,
                              tooltip_text=_("Copy link"))
            copy.add_css_class("flat")
            copy.connect("clicked", lambda _b, u=url: self._copy(u))
            row.add_suffix(copy)
            self.remote_links_group.add(row)
            self.remote_url_rows.append(row)

        from citeline import qr
        try:
            self._qr_modules = qr.encode(self.remote_urls[0]) if self.remote_urls else None
        except qr.QRError:
            self._qr_modules = None
        self.remote_qr_row.set_visible(self._qr_modules is not None)
        self.remote_qr.queue_draw()
        self.remote_links_group.set_visible(enabled and bool(self.remote_urls))
        self.remote_options_group.set_visible(enabled)
        self.firewall_group.set_visible(enabled and bool(self.remote_urls))
        if enabled and self.remote_urls:
            self._check_firewall()

    def _copy(self, text: str) -> None:
        self.get_clipboard().set(text)

    def _draw_qr(self, _area, cr, width, height) -> None:
        modules = self._qr_modules
        if not modules:
            return
        count = len(modules) + 2 * QR_QUIET_ZONE
        scale = max(1, min(width, height) // count)
        side = scale * count
        x0, y0 = (width - side) // 2, (height - side) // 2
        cr.set_source_rgb(1, 1, 1)  # light background, as scanners expect
        cr.rectangle(x0, y0, side, side)
        cr.fill()
        cr.set_source_rgb(0, 0, 0)
        for y, row in enumerate(modules):
            for x, dark in enumerate(row):
                if dark:
                    cr.rectangle(x0 + (x + QR_QUIET_ZONE) * scale,
                                 y0 + (y + QR_QUIET_ZONE) * scale, scale, scale)
        cr.fill()

    # --- microphone ------------------------------------------------------------

    def _populate_microphones(self) -> None:
        if self._mic_monitor is None:
            try:
                self._mic_monitor = self.mic_monitor_factory(self._populate_microphones)
            except (ImportError, ValueError):  # no GStreamer typelib
                self._mic_ids = [""]
                self._mic_updating = True
                self.mic_row.set_model(Gtk.StringList.new([_("System default")]))
                self._mic_updating = False
                self.test_row.set_subtitle(_(GSTREAMER_MISSING))
                self.test_button.set_sensitive(False)
                return False
        mics = self._mic_monitor.list()
        default = next((m for m in mics if m.is_default), None)
        # Translators: {name} is the microphone the system uses by default
        labels = [_("System default ({name})").format(name=default.name) if default
                  else _("System default")]
        ids = [""]
        for mic in mics:
            labels.append(mic.name)
            ids.append(mic.id)
        current = self.store.get("microphone")
        if current and current not in ids:  # saved mic is unplugged: keep showing it
            labels.append(_("{name} (not connected)").format(name=current))
            ids.append(current)
        self._mic_updating = True
        self.mic_row.set_model(Gtk.StringList.new(labels))
        self.mic_row.set_selected(ids.index(current) if current in ids else 0)
        self._mic_updating = False
        self._mic_ids = ids
        if not self._mic_monitor.available:
            self.test_row.set_subtitle(_("Microphone list unavailable (no PulseAudio/PipeWire)"))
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
        from citeline.speech.microphones import LevelMeter

        if self._meter is not None:
            self._meter.stop()
            self._meter = None
        self.level_bar.set_value(0)
        if on:
            def failed(message):
                self.test_button.set_active(False)
                self.test_row.set_subtitle(_("Couldn't open this microphone: {error}").format(error=message))

            from citeline.speech.microphones import choose
            choice = choose(self.selected_microphone(), self._mic_monitor)
            self._meter = LevelMeter("", self.level_bar.set_value, failed, source=choice.source)
            self._meter.start()

    def _shutdown_audio(self) -> None:
        if self._meter is not None:
            self._meter.stop()
            self._meter = None
        if self._mic_monitor is not None:
            self._mic_monitor.stop()

    # --- speech model ----------------------------------------------------------

    def selected_language(self) -> str:
        index = self.language_row.get_selected()
        return self._languages[index] if 0 <= index < len(self._languages) else "en"

    def selected_model(self) -> str:
        """Model id, or "" when the recommended model is chosen."""
        index = self.model_choice_row.get_selected()
        if index <= 0 or index >= len(self._model_ids):
            return ""
        return self._model_ids[index]

    def _speech_spec(self):
        from citeline.speech.model import model_for
        return model_for(self.selected_language(), self.selected_model())

    def _populate_models(self) -> None:
        from citeline.speech.model import is_installed, models_for

        models = models_for(self.selected_language())
        current = self.store.get("voice_model")
        labels, ids = [], []
        for i, spec in enumerate(models):
            # Translators: {model} is a speech model's name, {size} its download size
            label = _("{model} ({size} MB)").format(model=spec.label, size=spec.download_mb)
            if i == 0:
                # Translators: {model} is e.g. "English (Zipformer 20M, fast) (70 MB)"
                label = _("Recommended: {model}").format(model=label)
            if is_installed(spec):
                label += " ✓"
            labels.append(label)
            ids.append(spec.id)
        self._models_updating = True
        self.model_choice_row.set_model(Gtk.StringList.new(labels))
        self.model_choice_row.set_selected(ids.index(current) if current in ids else 0)
        self._models_updating = False
        self._model_ids = ids
        self._refresh_model_row()

    def _on_language_selected(self) -> None:
        self._changed("voice_language")
        self._populate_models()
        if self.store.get("voice_model") not in self._model_ids:
            self._changed("voice_model")  # previous language's model doesn't apply

    def _on_model_selected(self) -> None:
        if self._models_updating:
            return
        self._changed("voice_model")
        self._refresh_model_row()

    def _refresh_model_row(self, downloading: str | None = None) -> None:
        from citeline.speech.engine import engine_available
        from citeline.speech.model import Download, is_installed

        spec = self._speech_spec()
        problem = engine_available()
        installed = is_installed(spec)
        self.model_button.set_visible(False)
        self.remove_button.set_visible(False)
        if problem:
            self.model_row.set_subtitle(problem)
            self.remove_button.set_visible(installed)  # freeing disk always works
        elif downloading is not None or Download.running(spec):
            # Translators: {progress} is e.g. "42%" (or empty)
            self.model_row.set_subtitle(_("Downloading… {progress}").format(progress=downloading or ""))
        elif installed:
            # Translators: {license} is the model's license, e.g. "Apache-2.0"
            self.model_row.set_subtitle(_("Installed ({size} MB on disk) · {license}").format(
                size=spec.disk_mb, license=spec.license))
            self.remove_button.set_visible(True)
        else:
            self.model_row.set_subtitle(
                _("Not downloaded ({size} MB) · {license}. Downloads automatically the first "
                  "time you use voice follow.").format(size=spec.download_mb, license=spec.license))
            self.model_button.set_visible(True)

    def _download_model(self) -> None:
        from citeline.speech.model import Download

        spec = self._speech_spec()

        def progress(fraction):
            if self._speech_spec() == spec:
                self._refresh_model_row(f"{int(fraction * 100)}%")

        def done(error):
            self._populate_models()  # updates the ✓ marks
            if error and self._speech_spec() == spec:
                self.model_row.set_subtitle(_("Download failed: {error}").format(error=error))
                self.model_button.set_visible(True)

        Download.start(spec, progress, done)
        self._refresh_model_row("0%")

    def _remove_model(self) -> None:
        from citeline.speech.model import remove

        remove(self._speech_spec())
        self._populate_models()

    # --- helpers -------------------------------------------------------------

    @staticmethod
    def _row(title: str, suffix_widget) -> Adw.ActionRow:
        row = Adw.ActionRow(title=title)
        suffix_widget.set_valign(Gtk.Align.CENTER)  # else it stretches to the row's height
        row.add_suffix(suffix_widget)
        row.set_activatable_widget(suffix_widget)
        return row

    def _on_voice_switch(self) -> None:
        """The voice switch is a shortcut for the Scrolling choice."""
        from citeline.session import SPEED, VOICE
        want = VOICE if self.voice_switch.get_active() else SPEED
        current = self._scroll_modes[self.scroll_mode_drop.get_selected()]
        if (current == VOICE) != (want == VOICE):
            self.scroll_mode_drop.set_selected(self._scroll_modes.index(want))

    def _changed(self, key: str) -> None:
        if key == "scroll_mode":
            voice = self._scroll_modes[self.scroll_mode_drop.get_selected()] == "voice"
            if self.voice_switch.get_active() != voice:
                self.voice_switch.set_active(voice)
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
            "dropdown_monitor": self._monitors[self.monitor_drop.get_selected()][0],
            "dropdown_offset": int(self.offset_spin.get_value()),
            "show_time": self.show_time_switch.get_active(),
            "start_at_login": self.start_at_login_switch.get_active(),
            "scroll_mode": self._scroll_modes[self.scroll_mode_drop.get_selected()],
            "voice_language": self.selected_language(),
            "voice_model": self.selected_model(),
            "microphone": self.selected_microphone(),
            "highlight_color": self.highlight_button.get_rgba().to_string(),
            "remote_enabled": self.remote_switch.get_active(),
            "remote_port": int(self.remote_port_spin.get_value()),
            "global_shortcuts": self.global_shortcuts_switch.get_active(),
        }[key]
        self.store.set(key, value)
        self.store.save()
        if self._on_change is not None:
            self._on_change(key, value)
        if key.startswith("remote_"):
            self._refresh_remote()
        if key == "global_shortcuts":
            self._refresh_shortcuts()
