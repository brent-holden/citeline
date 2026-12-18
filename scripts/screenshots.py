"""Renders the README/AppStream screenshots into data/screenshots/.

Run it through scripts/screenshots.sh, which runs it in the test container
(Xvfb, private bus, no network), so it never opens windows on your desktop
and the pictures don't depend on your theme, fonts or settings.

Each shot builds the real widget, lets it lay out and draw, then renders it
to a PNG at 2x scale.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "data/screenshots"
SCALE = 2

SCRIPT = """\
# Opening
**Good morning**, everyone, and thanks for joining. [smile]
Today I want to walk you through how our team rebuilt the deployment pipeline, and what we learned along the way.

## What changed
We moved every service to the same build system. [slide]
Builds that took forty minutes now finish in six. [pause]

## What's next
Next quarter we'll bring the same approach to testing.
"""


def pump(ms: int) -> None:
    """Run the main loop for ms milliseconds (layout, drawing, animations)."""
    done = []
    GLib.timeout_add(ms, lambda: done.append(True) or False)
    ctx = GLib.MainContext.default()
    while not done:
        ctx.iteration(True)


def save(widget: Gtk.Widget, name: str) -> None:
    """Render widget, as drawn now, to OUT/name."""
    w, h = widget.get_width(), widget.get_height()
    paintable = Gtk.WidgetPaintable.new(widget)
    snapshot = Gtk.Snapshot()
    snapshot.scale(SCALE, SCALE)  # draws text and icons at SCALE, not an upscaled bitmap
    paintable.snapshot(snapshot, w, h)
    node = snapshot.to_node()
    rect = Graphene.Rect()
    rect.init(0, 0, w * SCALE, h * SCALE)
    texture = widget.get_native().get_renderer().render_texture(node, rect)
    path = os.path.join(OUT, name)
    texture.save_to_png(path)
    print(f"{path}: {texture.get_width()}x{texture.get_height()}")


def descendant(widget: Gtk.Widget, css_name: str):
    """The first descendant of widget with this CSS name, or None."""
    child = widget.get_first_child()
    while child:
        if child.get_css_name() == css_name:
            return child
        found = descendant(child, css_name)
        if found:
            return found
        child = child.get_next_sibling()
    return None


def settings_store():
    from citeline.settings import SettingsStore

    store = SettingsStore(path=os.path.join(tempfile.mkdtemp(), "settings.ini"))
    store.set("default_wpm", 140)
    return store


def editor_shot() -> None:
    from citeline.window import MainWindow

    win = MainWindow(settings=settings_store())
    win.set_default_size(620, 440)
    win.editor_buffer.set_text(SCRIPT)
    win.editor_buffer.place_cursor(win.editor_buffer.get_start_iter())
    win.present()
    pump(600)
    save(win, "editor.png")
    win.destroy()


def dropdown_shot() -> None:
    from citeline.dropdown import DropdownWindow
    from citeline.script import Script

    store = settings_store()
    store.set("dropdown_height", 300)
    win = DropdownWindow(store)
    win.set_default_size(900, 300)
    win.set_script(Script(SCRIPT))
    win.present()
    pump(400)
    # Voice follow part-way through the second paragraph: read words dimmed,
    # the next one on the reading line. The matcher is moved there directly
    # (no microphone in here; tests/test_voice_e2e.py covers real speech) and
    # the app highlights and scrolls as it would for a speaker.
    win.set_mode("voice")  # paused: doesn't open a microphone
    win._on_mic_level(0.6)
    win.controls_revealer.set_reveal_child(True)
    pump(300)
    voice = win.voice
    text = win.prompt_view.display.text.encode()
    voice.matcher.jump_to(voice.matcher.word_at_byte(text.index(b"walk")) + 1)
    voice._update_view()
    for _ in range(200):  # ease the scroll there
        voice.tick(0.05)
    pump(300)
    save(win, "dropdown.png")
    win.destroy()


def dialog_shot(dialog: Adw.Dialog, name: str, width: int, height: int) -> None:
    host = Adw.Window()
    host.set_default_size(width + 80, height + 80)
    host.present()
    dialog.set_content_width(width)
    dialog.set_content_height(height)
    dialog.present(host)
    pump(800)
    save(descendant(dialog, "sheet") or dialog, name)  # the dialog, not the dimmed window
    dialog.force_close()
    host.destroy()


def settings_shot() -> None:
    from citeline.settings_dialog import SettingsDialog

    dialog_shot(SettingsDialog(settings_store()), "settings.png", 620, 1000)


def shortcuts_shot() -> None:
    from citeline.shortcuts_dialog import build_shortcuts_dialog

    dialog_shot(build_shortcuts_dialog(), "shortcuts.png", 560, 700)


def about_shot() -> None:
    from citeline.about import build_about

    dialog_shot(build_about(), "about.png", 360, 520)


def main() -> int:
    Adw.init()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    # GNOME's interface font (the container has no GNOME settings to say so)
    Gtk.Settings.get_default().set_property("gtk-font-name", "Adwaita Sans 11")
    os.makedirs(OUT, exist_ok=True)
    # The app icon as installed (data/ only has it outside an icon theme)
    icons = tempfile.mkdtemp()
    apps = os.path.join(icons, "hicolor", "scalable", "apps")
    os.makedirs(apps)
    data = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    os.symlink(os.path.join(data, "io.github.brent_holden.Citeline.svg"),
               os.path.join(apps, "io.github.brent_holden.Citeline.svg"))
    from gi.repository import Gdk
    Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(icons)
    for shot in (editor_shot, dropdown_shot, settings_shot, shortcuts_shot, about_shot):
        shot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
