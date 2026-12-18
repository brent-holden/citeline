import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from gi.repository import GLib, Gtk  # noqa: E402

from citeline.application import Application  # noqa: E402
from citeline.script import Script  # noqa: E402
from citeline.window import MainWindow  # noqa: E402
from tests.loop import press  # noqa: E402


def test_app_opens_with_sample_text():
    app = Application(script=Script("one two three"), use_tray=False)
    # Quit from the main loop itself: app.run() iterates the default
    # main context, so a timeout source scheduled here will fire there.
    GLib.timeout_add(500, app.quit)
    assert app.run([]) == 0


def test_header_shows_script_name():
    w = MainWindow(script=Script("one two three", name="my-script.md"))
    assert w.header_title.get_subtitle() == "my-script.md"


def test_slider_maps_to_controller_speed():
    w = MainWindow(script=Script("one two three"))
    w.speed_adjustment.set_value(200)
    assert w.controller.wpm == 200


def test_set_script_from_text_updates_word_count():
    w = MainWindow(script=Script("one two three"))
    w.set_script_from_text("a b c d e")
    assert w.controller.word_count == 5


def test_toggle_play_flips_button_icon():
    w = MainWindow(script=Script("one two three"))
    assert w.play_button.get_icon_name() == "media-playback-start-symbolic"
    w.toggle_play()
    assert w.play_button.get_icon_name() == "media-playback-pause-symbolic"
    assert w.controller.is_playing
    w.toggle_play()
    assert w.play_button.get_icon_name() == "media-playback-start-symbolic"
    assert not w.controller.is_playing


def test_jump_signal_moves_controller():
    w = MainWindow(script=Script("one two three"))
    # render a frame so the controller knows the script height
    w.prompt_view.render(Gtk.Snapshot(), 800, 600)
    w.prompt_view.emit("jump-requested", 0.5)
    assert w.controller.progress_fraction == pytest.approx(0.5)


def test_in_window_prompter_follows_voice(tmp_path):
    from citeline.settings import SettingsStore
    settings = SettingsStore(path=str(tmp_path / "s.ini"))
    settings.set("scroll_mode", "voice")
    w = MainWindow(settings=settings, script=Script("one two three"))
    w.session.voice._engine_check = lambda: "sherpa-onnx is not installed"
    assert w.mic_button.get_active()
    assert not w.speed_scale.get_sensitive()
    w.start_playback()
    assert not w.controller.is_playing           # voice mode never scrolls by time
    assert w.status_label.get_visible()
    assert "sherpa-onnx" in w.status_label.get_text()
    assert w.wpm_label.get_text() == "Mic off"
    w.mic_button.set_active(False)               # back to fixed speed
    assert settings.get("scroll_mode") == "speed"
    assert w.speed_scale.get_sensitive()


def test_in_window_time_left(tmp_path):
    from citeline.settings import SettingsStore
    settings = SettingsStore(path=str(tmp_path / "s.ini"))
    w = MainWindow(settings=settings, script=Script("word " * 140))
    w._refresh_time()
    assert w.time_label.get_text() == "1:00 left"


def test_editor_restores_and_autosaves_the_draft():
    from citeline import library
    from tests.loop import pump_until
    library.save_draft("my saved draft")
    w = MainWindow()
    assert w.editor_text() == "my saved draft"
    w.editor_buffer.set_text("edited")
    assert pump_until(lambda: library.load_draft() == "edited", timeout_ms=3000)
    w.editor_buffer.set_text("again")
    w.save_draft_now()                    # flush (app shutdown)
    assert library.load_draft() == "again"


def test_window_without_editor_keeps_the_draft():
    from citeline import library
    library.save_draft("keep me")
    w = MainWindow(script=Script("one two"))
    w.save_draft_now()
    assert library.load_draft() == "keep me"


def test_open_path_remembers_and_lists_recent(tmp_path):
    from citeline import library
    path = tmp_path / "talk.md"
    path.write_text("hello from a file")
    w = MainWindow()
    assert w.open_path(str(path))
    assert library.recent_files() == [str(path)]
    assert w.controller.word_count == 4
    w.refresh_recent()
    rows = []
    child = w.recent_list.get_first_child()
    while child is not None:
        rows.append(child)
        child = child.get_next_sibling()
    assert len(rows) == 1 and rows[0].get_title() == "talk.md"


def test_open_path_unreadable_is_forgotten(tmp_path):
    from citeline import library
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe")
    library.add_recent(str(bad))
    w = MainWindow()
    assert not w.open_path(str(bad))
    assert library.recent_files() == []


# --- sections (markdown headings) --------------------------------------------------------------

MD_TEXT = "# One\n" + "alpha " * 80 + "\n## Two\n" + "beta " * 80 + "\n# Three\n" + "gamma " * 80


def test_sections_button_only_with_headings():
    w = MainWindow(script=Script("one two three"))
    assert not w.sections_button.get_visible()
    w.set_script_from_text(MD_TEXT)
    assert w.sections_button.get_visible()
    assert w.sections_button.titles == ["One", "Two", "Three"]


def test_section_menu_and_page_keys_jump():
    w = MainWindow(script=Script(MD_TEXT, "talk.md"))
    view = w.prompt_view
    view.render(Gtk.Snapshot(), 800, 600)
    tops = [view.line_top_px(s.byte) for s in view.sections]
    w.sections_button.choose(1)
    assert w.controller.position_px == pytest.approx(tops[1]) and tops[1] > 0
    assert press(w, "Page_Down")
    assert w.controller.position_px == pytest.approx(tops[2])
    assert press(w, "Page_Up")
    assert w.controller.position_px == pytest.approx(tops[1])


def test_page_keys_stay_with_the_editor():
    w = MainWindow()  # editor, no prompter
    assert press(w, "Page_Down") is False
    assert press(w, "Page_Up") is False


def test_open_dialog_filters_include_documents():
    from citeline.window import script_file_filters

    filters = script_file_filters()
    assert filters.get_n_items() == 2
    first = filters.get_item(0)
    assert first.get_name() == "Scripts and documents"
    name, rules = first.to_gvariant().unpack()
    patterns = {value.replace("[", "").replace("]", "")[2::2] for kind, value in rules if kind == 0}
    assert patterns >= {"txt", "md", "pptx", "docx", "odt", "odp", "pdf"}
    assert "application/pdf" in {value for kind, value in rules if kind == 1}


# --- audit: keys, modes, speed, drafts, recent scripts, settings while running ---------------------

import functools  # noqa: E402

from citeline import library  # noqa: E402
from citeline import session as session_module  # noqa: E402
from citeline.settings import SettingsStore  # noqa: E402
from tests.loop import pump_until  # noqa: E402


class FakeMeter:
    """Never opens a real microphone."""

    meters = []

    def __init__(self, mic, on_level, on_error):
        self.mic, self.on_level, self.on_error = mic, on_level, on_error
        self.running = False
        FakeMeter.meters.append(self)

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


@pytest.fixture
def no_mic(monkeypatch):
    """In-window sessions get a fake level meter and no speech engine."""
    from citeline import window
    from citeline.voice_follow import VoiceFollow

    FakeMeter.meters = []

    def activity(**kw):
        return session_module.VoiceActivity(meter_factory=FakeMeter, **kw)

    voice = functools.partial(VoiceFollow, engine_check=lambda: "not in tests")
    monkeypatch.setattr(window, "PromptSession", functools.partial(
        session_module.PromptSession, voice_factory=voice, activity_factory=activity))
    return FakeMeter


@pytest.fixture
def settings(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    s.set("countdown_enabled", False)
    return s


def prompter(settings, text="word " * 140):
    return MainWindow(settings=settings, script=Script(text, "talk.md"))


def test_f_in_the_editor_types_instead_of_going_fullscreen(settings):
    """Regression: typing an "f" in the editor toggled fullscreen."""
    w = MainWindow(settings=settings)
    toggles = []
    w.toggle_fullscreen = lambda: toggles.append(1)
    assert press(w, "f") is False
    assert toggles == []


def test_f_in_the_prompter_toggles_fullscreen(settings):
    w = prompter(settings)
    toggles = []
    w.toggle_fullscreen = lambda: toggles.append(1)
    assert press(w, "f") is True
    assert toggles == [1]


def test_editor_keeps_space_v_arrows_and_escape(settings):
    w = MainWindow(settings=settings)
    wpm = w.controller.wpm
    for key in ("space", "v", "Up", "Down", "Escape", "Page_Up", "Page_Down"):
        assert press(w, key) is False, key
    assert w.controller.wpm == wpm
    assert w.prompt_view is None and not w.controller.is_playing


def test_space_in_the_prompter_plays_and_pauses(settings):
    w = prompter(settings)
    assert press(w, "space") is True
    assert w.controller.is_playing
    assert w.play_button.get_icon_name() == "media-playback-pause-symbolic"
    assert press(w, "space") is True
    assert not w.controller.is_playing


def test_space_in_the_prompter_counts_down_at_the_top(settings):
    settings.set("countdown_enabled", True)
    w = prompter(settings)
    press(w, "space")
    assert w.countdown_active and not w.controller.is_playing
    press(w, "space")                       # pause during the countdown
    assert not w.countdown_active and not w.countdown_label.get_visible()
    assert not w.session.is_running


def test_up_down_in_the_prompter_change_speed_and_the_slider(settings):
    w = prompter(settings)
    start = w.controller.wpm
    assert press(w, "Up") is True
    assert w.controller.wpm == start + 10
    assert w.speed_adjustment.get_value() == start + 10
    assert w.wpm_label.get_text() == f"{int(start + 10)} wpm"
    press(w, "Down")
    press(w, "Down")
    assert w.controller.wpm == start - 10


def test_speed_keys_stop_at_the_limits(settings):
    w = prompter(settings)
    w.speed_adjustment.set_value(400)
    press(w, "Up")
    assert w.controller.wpm == 400


def test_v_in_the_prompter_toggles_voice_follow(settings, no_mic):
    w = prompter(settings)
    assert press(w, "v") is True
    assert w.session.mode == "voice" and w.mic_button.get_active()
    assert not w.speed_scale.get_sensitive()
    assert settings.get("scroll_mode") == "voice"
    press(w, "v")
    assert w.session.mode == "speed" and w.speed_scale.get_sensitive()
    assert settings.get("scroll_mode") == "speed"


def test_v_returns_to_while_i_talk(settings, no_mic):
    settings.set("scroll_mode", "activated")
    w = prompter(settings)
    press(w, "v")
    press(w, "v")
    assert w.session.mode == "activated"
    assert w.wpm_label.get_text().endswith("· talk")


def test_ctrl_enter_starts_from_the_editor_only(settings):
    w = MainWindow(settings=settings)
    w.editor_buffer.set_text("   ")
    assert w._on_start_from_editor() is False      # nothing to read
    assert w.prompt_view is None
    w.editor_buffer.set_text("read this aloud")
    assert w._on_start_from_editor() is True
    assert w.prompt_view is not None and w.controller.word_count == 3
    assert w._on_start_from_editor() is False      # already in the prompter


def test_escape_leaves_fullscreen_only_when_fullscreen(settings, monkeypatch):
    w = prompter(settings)
    assert press(w, "Escape") is False
    left = []
    monkeypatch.setattr(w, "is_fullscreen", lambda: True)
    monkeypatch.setattr(w, "unfullscreen", lambda: left.append(1))
    assert press(w, "Escape") is True and left == [1]


# --- editor: mode buttons and speed slider --------------------------------------------------------

def test_mode_buttons_reflect_and_save_the_mode(settings):
    settings.set("scroll_mode", "activated")
    w = MainWindow(settings=settings)
    assert w.mode_buttons["activated"].get_active()
    assert not w.mode_buttons["speed"].get_active()
    w.mode_buttons["voice"].set_active(True)
    assert not w.mode_buttons["activated"].get_active()     # one at a time
    assert SettingsStore(path=settings.path).get("scroll_mode") == "voice"
    assert not w.editor_speed_scale.get_sensitive()          # speed doesn't apply
    w.mode_buttons["speed"].set_active(True)
    assert settings.get("scroll_mode") == "speed"
    assert w.editor_speed_scale.get_sensitive()


def test_unknown_saved_mode_selects_fixed_speed(settings):
    settings.set("scroll_mode", "warp")
    w = MainWindow(settings=settings)
    assert w.mode_buttons["speed"].get_active()


def test_mode_chosen_in_the_editor_applies_on_start(settings, no_mic):
    w = MainWindow(settings=settings)
    w.mode_buttons["activated"].set_active(True)
    w.editor_buffer.set_text("one two three")
    w._on_start_from_editor()
    assert w.session.mode == "activated"
    w.start_playback()
    assert no_mic.meters and no_mic.meters[-1].running
    assert w.mic_indicator.get_visible()


def test_sync_mode_moves_the_buttons(settings):
    w = MainWindow(settings=settings)
    settings.set("scroll_mode", "voice")   # saved by whoever switched it
    w.sync_mode("voice")
    assert w.mode_buttons["voice"].get_active()
    assert not w.editor_speed_scale.get_sensitive()


def test_editor_slider_sets_speed_and_saves_the_default(settings):
    w = MainWindow(settings=settings)
    w.editor_speed.set_value(210)
    assert w.controller.wpm == 210
    assert w.editor_speed_label.get_text() == "210 wpm"
    assert settings.get("default_wpm") == 210
    assert pump_until(lambda: SettingsStore(path=settings.path).get("default_wpm") == 210, 3000)


def test_sync_speed_moves_the_editor_slider(settings):
    w = MainWindow(settings=settings)
    w.sync_speed(260)
    assert w.editor_speed.get_value() == 260
    assert w.editor_speed_label.get_text() == "260 wpm"


def test_editor_slider_speed_carries_into_the_prompter(settings):
    w = MainWindow(settings=settings)
    w.editor_speed.set_value(180)
    w.editor_buffer.set_text("one two three")
    w._on_start_from_editor()
    assert w.controller.wpm == 180 and w.speed_adjustment.get_value() == 180


# --- draft -----------------------------------------------------------------------------------------

def test_starting_in_the_window_keeps_the_draft(settings):
    w = MainWindow(settings=settings)
    w.editor_buffer.set_text("my talk, typed in the editor")
    w._on_start_from_editor()
    assert w.prompt_view is not None
    assert pump_until(lambda: library.load_draft() == "my talk, typed in the editor", 3000)
    w.save_draft_now()                       # app shutdown with the prompter showing
    assert library.load_draft() == "my talk, typed in the editor"


def test_opening_a_file_in_the_window_keeps_the_draft(settings, tmp_path):
    library.save_draft("unsaved thoughts")
    path = tmp_path / "talk.txt"
    path.write_text("from a file")
    w = MainWindow(settings=settings)
    assert w.open_path(str(path))
    w.save_draft_now()
    assert library.load_draft() == "unsaved thoughts"


def test_back_to_the_editor_shows_what_was_typed(settings):
    library.save_draft("old draft on disk")
    w = MainWindow(settings=settings)
    w.editor_buffer.set_text("typed this session")
    w._on_start_from_editor()
    w.show_script_text(Script("typed this session", "Untitled"))   # back to the editor
    assert w.prompt_view is None
    assert w.editor_text() == "typed this session"   # not the old draft from disk


def test_show_script_text_puts_it_in_the_editor(settings):
    w = MainWindow(settings=settings)
    w.show_script_text(Script("sent from the phone", "phone"))
    assert w.editor_text() == "sent from the phone"
    assert w.header_title.get_subtitle() == "phone"


def test_show_script_text_with_the_same_text_leaves_the_buffer(settings):
    w = MainWindow(settings=settings)
    w.editor_buffer.set_text("same words")
    changes = []
    w.editor_buffer.connect("changed", lambda *_: changes.append(1))
    w.show_script_text(Script("same words", "x"))
    assert changes == []                     # cursor and undo history survive


def test_clearing_the_editor_forgets_the_draft(settings):
    library.save_draft("something")
    w = MainWindow(settings=settings)
    w.editor_buffer.set_text("")
    w.save_draft_now()
    assert library.load_draft() == ""


# --- recent scripts --------------------------------------------------------------------------------

def rows(listbox):
    out = []
    child = listbox.get_first_child()
    while child is not None:
        out.append(child)
        child = child.get_next_sibling()
    return out


def test_recent_list_is_newest_first(settings, tmp_path):
    w = MainWindow(settings=settings)
    paths = []
    for name in ("a.txt", "b.md", "c.txt"):
        p = tmp_path / name
        p.write_text(f"script {name}")
        paths.append(str(p))
        assert w.open_path(str(p))
    w.open_path(paths[0])                    # opened again: back to the top
    w.refresh_recent()
    assert [r.get_title() for r in rows(w.recent_list)] == ["a.txt", "c.txt", "b.md"]


def test_recent_list_empty_says_so(settings):
    w = MainWindow(settings=settings)
    w.refresh_recent()
    only = rows(w.recent_list)
    assert len(only) == 1 and getattr(only[0], "path", None) is None
    w._on_recent_activated(w.recent_list, only[0])   # clicking the label does nothing
    assert w.prompt_view is None


def test_recent_list_abbreviates_home_and_escapes_markup(settings, monkeypatch, tmp_path):
    from gi.repository import GLib
    monkeypatch.setattr(GLib, "get_home_dir", lambda: str(tmp_path))
    folder = tmp_path / "talks"
    folder.mkdir()
    path = folder / "Q&A <draft>.txt"
    path.write_text("questions")
    library.add_recent(str(path))
    w = MainWindow(settings=settings)
    row = rows(w.recent_list)[0]
    assert row.get_subtitle() == "~/talks"
    assert row.get_title() == "Q&amp;A &lt;draft&gt;.txt"
    assert row.path == str(path)


def test_choosing_a_recent_script_opens_it(settings, tmp_path):
    path = tmp_path / "talk.md"
    path.write_text("# Intro\nhello there everyone")
    library.add_recent(str(path))
    w = MainWindow(settings=settings)
    row = rows(w.recent_list)[0]
    w._on_recent_activated(w.recent_list, row)
    assert w.prompt_view is not None
    assert w.header_title.get_subtitle() == "talk.md"


def test_recent_list_refreshes_when_opened(settings, tmp_path):
    w = MainWindow(settings=settings)
    path = tmp_path / "later.txt"
    path.write_text("x")
    library.add_recent(str(path))            # e.g. opened from the command line
    w.recent_button.get_popover().emit("show")
    assert [r.get_title() for r in rows(w.recent_list)] == ["later.txt"]


# --- in-window prompter: settings while running, time, set_script mid-run -------------------------

def test_scroll_mode_setting_applies_while_running(settings, no_mic):
    w = prompter(settings)
    w.start_playback()
    assert w.controller.is_playing
    settings.set("scroll_mode", "activated")     # what the dialog does, then tells us
    w._on_setting_changed("scroll_mode", "activated")
    assert w.session.mode == "activated" and w.session.is_running
    assert no_mic.meters and no_mic.meters[-1].running
    assert w.wpm_label.get_text().endswith("· talk")


def test_default_wpm_setting_moves_the_editor_slider(settings):
    w = MainWindow(settings=settings)
    settings.set("default_wpm", 300)
    w._on_setting_changed("default_wpm", 300)
    assert w.editor_speed.get_value() == 300


def test_show_time_setting_applies_live_in_the_window(settings):
    w = prompter(settings)
    w._refresh_time()
    assert w.time_label.get_visible()
    settings.set("show_time", False)
    w._on_setting_changed("show_time", False)
    assert not w.time_label.get_visible()


def test_typography_and_colour_settings_apply_while_running(settings):
    w = prompter(settings)
    w.start_playback()
    settings.set("line_spacing", 2.0)
    w._on_setting_changed("line_spacing", 2.0)
    settings.set("text_color", "#00ff00")
    w._on_setting_changed("text_color", "#00ff00")
    assert w.controller.is_playing


def test_in_window_time_text_by_mode(settings, no_mic):
    settings.set("scroll_mode", "activated")
    w = prompter(settings)                   # 140 words at 140 wpm
    w._refresh_time()
    assert w.time_label.get_text() == "1:00 left"
    press(w, "v")                            # voice follow: nothing said yet
    w._refresh_time()
    assert w.time_label.get_text() == "1:00 left"


def test_new_script_mid_run_starts_paused_at_the_top(settings):
    w = prompter(settings)
    w.prompt_view.render(Gtk.Snapshot(), 800, 600)
    w.start_playback()
    w.session.jump_to_fraction(0.5)
    old_session = w.session
    w.set_script_from_text("a fresh script")
    assert not old_session.is_running
    assert not w.session.is_running and not w.controller.is_playing
    assert w.controller.progress_fraction == 0 and w.controller.word_count == 3
    assert w.play_button.get_icon_name() == "media-playback-start-symbolic"


def test_new_script_mid_countdown_cancels_it(settings):
    from tests.loop import pump_for
    settings.set("countdown_enabled", True)
    w = prompter(settings)
    w.start_playback()
    assert w.countdown_active
    w.set_script_from_text("a fresh script")
    assert not w.countdown_active
    pump_for(3300)
    assert not w.controller.is_playing


def test_controls_hide_while_running_and_stay_when_paused(settings):
    w = prompter(settings)
    w.start_playback()
    w._hide_controls()
    assert not w.control_revealer.get_reveal_child()
    w._show_controls()                       # mouse moved
    assert w.control_revealer.get_reveal_child()
    w.start_playback()                       # pause
    w._hide_controls()
    assert w.control_revealer.get_reveal_child()


def test_flip_buttons_save(settings):
    w = prompter(settings)
    w.flip_v_button.set_active(True)
    assert SettingsStore(path=settings.path).get("flip_vertical") is True


def test_fullscreen_toggle_and_icon_work(settings, monkeypatch):
    """Regression: GTK 4 has no get_fullscreened(); F, Esc and the button all raised."""
    w = prompter(settings)
    calls = []
    monkeypatch.setattr(w, "fullscreen", lambda: calls.append("full"))
    monkeypatch.setattr(w, "unfullscreen", lambda: calls.append("restore"))
    w.toggle_fullscreen()                   # real is_fullscreen(): not fullscreen yet
    assert calls == ["full"]
    w._update_fullscreen_icon()
    assert w.fullscreen_button.get_icon_name() == "view-fullscreen-symbolic"
    assert w._on_escape() is False
    monkeypatch.setattr(w, "is_fullscreen", lambda: True)
    w.toggle_fullscreen()
    assert calls == ["full", "restore"]
    w._update_fullscreen_icon()
    assert w.fullscreen_button.get_icon_name() == "view-restore-symbolic"


# --- primary menu ---------------------------------------------------------------------


def menu_items(model):
    """[(label, action)] of a Gio.MenuModel, sections flattened."""
    items = []
    for i in range(model.get_n_items()):
        section = model.get_item_link(i, "section")
        if section is not None:
            items += menu_items(section)
            continue
        label = model.get_item_attribute_value(i, "label", None).get_string()
        action = model.get_item_attribute_value(i, "action", None).get_string()
        items.append((label, action))
    return items


def test_primary_menu_replaces_the_gear(settings):
    w = MainWindow(settings=settings)
    assert not hasattr(w, "settings_button")
    button = w.menu_button
    assert isinstance(button, Gtk.MenuButton)
    assert button.get_icon_name() == "open-menu-symbolic"
    assert button.get_tooltip_text() == "Main Menu"
    assert button.get_primary()  # F10 opens it
    assert button.get_menu_model() is w.main_menu
    assert [(label.replace("_", ""), action) for label, action in menu_items(w.main_menu)] == [
        ("Settings", "win.settings"),
        ("Keyboard Shortcuts", "win.shortcuts"),
        ("About Citeline", "win.about"),
        ("Quit", "app.quit"),
    ]
    for _label, action in menu_items(w.main_menu):
        if action.startswith("win."):  # app.quit is the Application's
            assert w.lookup_action(action.removeprefix("win.")) is not None


def test_menu_settings_opens_the_settings_dialog(settings):
    from citeline.settings_dialog import SettingsDialog
    w = MainWindow(settings=settings)
    w.present()
    w.activate_action("win.settings", None)
    assert isinstance(w.get_visible_dialog(), SettingsDialog)
    w.get_visible_dialog().force_close()
    w.destroy()


def test_menu_shortcuts_opens_the_shortcuts_dialog(settings):
    from gi.repository import Adw
    w = MainWindow(settings=settings)
    w.present()
    w.activate_action("win.shortcuts", None)
    dialog = w.get_visible_dialog()
    assert isinstance(dialog, Adw.ShortcutsDialog) and dialog is w.shortcuts_dialog
    dialog.force_close()
    w.destroy()


def local_accels(window):
    """{accelerator: action name} of the window's own NamedAction shortcuts."""
    found = {}
    controllers = window.observe_controllers()
    for i in range(controllers.get_n_items()):
        c = controllers.get_item(i)
        if isinstance(c, Gtk.ShortcutController):
            for j in range(c.get_n_items()):
                sc = c.get_item(j)
                if isinstance(sc.get_action(), Gtk.NamedAction):
                    found[sc.get_trigger().to_string()] = sc.get_action().get_action_name()
    return found


def test_accelerators_without_an_application(settings):
    w = MainWindow(settings=settings)
    assert w.get_application() is None
    assert local_accels(w) == {"<Control>comma": "win.settings",
                               "<Control>question": "win.shortcuts"}


def test_about_from_the_menu_without_an_application(settings, monkeypatch):
    from citeline import about
    shown = []
    monkeypatch.setattr(about, "show_about", lambda parent=None: shown.append(parent) or "dialog")
    w = MainWindow(settings=settings)
    w.activate_action("win.about", None)
    assert shown == [w]  # over the editor
