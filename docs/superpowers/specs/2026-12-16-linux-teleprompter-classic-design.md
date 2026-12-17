# Teleprompter Classic — Design

Date: 2026-12-16
Status: Approved by Brent

## Intent

Brent found [Textream](https://github.com/f/textream) (a macOS teleprompter app) and wants an
equivalent that runs on Fedora Linux. Textream is MIT-licensed and Swift/SwiftUI, so this is a
rebuild, not a port. We are starting with the "Classic" constant-auto-scroll mode; live
word-tracking (speech recognition) is a planned later addition on the same foundation.

## Why

A teleprompter for recording videos / presenting, running natively on Fedora. Adjustable speed is
the core need.

## Goals (v1)

- Paste or open a script (.txt / .md) into a large, readable prompter window
- Adjustable scroll speed: slider **and** keyboard shortcuts (arrow keys) so speed can be
  tweaked mid-read
- Play/pause (spacebar), tap/click-to-jump within the script
- Fullscreen mode (Esc to exit) and a resizable floating window
- Font size/family, line spacing, text color on dark background
- Flip output horizontally/vertically for beam-splitter mirror rigs
- Optional 3-second countdown before scrolling starts
- Settings persisted between runs (QSettings)

## Non-goals (v1)

- Word tracking (speech recognition) — later
- Voice-activated scrolling — later
- Remote control / Director mode (browser-based script editing) — later
- .pptx presenter-notes import, multi-page scripts, `.textream`-style file format

## Constraints

- Target OS: Fedora Linux (Wayland/X11). Development happens on macOS, so the stack must be
  runnable on both for testing.
- GNOME Wayland ignores always-on-top for any toolkit: a floating prompter window can't be
  forced above other windows there (fullscreen/normal windows fine; KDE honors it).

## Approaches considered

1. **Python + GTK4 + libadwaita** — chosen (Brent wants a modern Adwaita interface). This is
   GNOME's native design language and the most at-home look on Fedora. Caveat: GTK4 dropped
   always-on-top (consistent with the Wayland caveat below) and macOS testing runs through
   Homebrew's GTK rather than pip.
2. **Python + PySide6 (Qt 6)** — easier cross-platform testing, but Qt widgets don't give the
   Adwaita look Brent asked for.
3. **Tauri/Electron web stack** — heavier packaging; browser speech APIs are uneven on Firefox,
   which hurts the later word-tracking goal.

## How it gets made

- Python 3.9+ with PyGObject, GTK 4, and libadwaita as runtime dependencies
   (Fedora: `python3-gobject gtk4 libadwaita`; macOS dev: `brew install pygobject gtk4 libadwaita`)
- Adwaita-styled application: `Adw.Application` with an `Adw.ApplicationWindow`, header bar,
   and an `Adw.PreferencesDialog`-backed settings view
- Scrolling implemented as a custom GTK4 widget: Pango layout drawn in a `snapshot()` callback,
   offset driven by the frame clock (smooth sub-pixel scroll, not line jumps)
- Speed expressed in words/minute (displayed) mapped internally to pixels/second
- Flip implemented via a snapshot transform on the custom widget
- Settings persisted via `Gio.Settings`-backed keyfile (`~/.config/…` on Linux)
- Distribution v1: plain Python project runnable from source; Flatpak/RPM packaging is
   out of scope for v1

## Left to the builder

- Exact keyboard-shortcut map and slider ranges
- Default typography choices (large sans-serif, dark background)
- Where the countdown toggle lives in the UI
