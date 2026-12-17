# Teleprompter Classic

A teleprompter for Fedora Linux (and any GTK4 desktop), inspired by
[Textream](https://github.com/f/textream) for macOS. It lives in your system
tray; when you start a script, the prompter **drops down from the top of the
screen**, centred under the top bar and above your other windows, and scrolls
at a steady words-per-minute rate you can adjust on the fly — or **follows
your voice**, highlighting each word as you say it (English only for now).

Built with Python, GTK 4 and libadwaita, so it looks at home on GNOME and Fedora.

## Features

- **Tray app**: left-click the tray icon to show/hide the prompter, scroll over
  it to change speed, right-click for Show/Hide, Play/Pause, Edit Script, Open
  Script, Settings and Quit. Closing the editor keeps it running in the tray.
- **Drop-down prompter**: a dark panel with rounded corners slides down from
  the top centre of the screen you're using (the monitor under the mouse) and
  stays above other windows. Hover to reveal its controls; Esc slides it away
  (and pauses).
- **Adjustable speed**: a Speed slider next to Start in the editor, plus
  keyboard shortcuts, drop-down buttons and tray scroll — all in words per
  minute (20–400), tweakable mid-read. They stay in sync, and the slider's
  value is remembered as your default speed for next time.
- **Voice follow** (English only): turn on the mic button in the drop-down
  and it listens instead of scrolling at a fixed speed. Words you've said turn
  amber, the word you just said is underlined, and the text scrolls to keep
  your current line at the reading line. Ad-libs pause it; skipping ahead
  (even a whole paragraph) is picked up; clicking a line re-starts following
  from there. Recognition runs **offline on your computer** — audio never
  leaves it. See [Voice follow](#voice-follow-english-only) below.
- **Play/pause** with Space; click anywhere in the text to jump there
- **In-window mode** (Settings → Prompter) shows the prompter in the editor
  window instead, with **fullscreen** for recording setups (F / Esc)
- **3-2-1 countdown** before scrolling starts (optional)
- **Flip horizontally/vertically** for beam-splitter mirror rigs
- **Typography** — font family, size, line spacing, text color — on an
  always-dark background regardless of desktop theme, persisted between runs
  along with speed and flip settings
- Paste a script into the editor, or open `.txt` / `.md` files

## Install

### Requirements on GNOME

GNOME needs the **AppIndicator** extension to show tray icons (KDE has tray
support built in). The RPM and deb recommend it; to enable it:

```bash
sudo dnf install gnome-shell-extension-appindicator
gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com
```

Without a tray, Teleprompter still works: closing the editor window quits it.

GNOME on Wayland doesn't let apps place their own windows or keep them on top,
so Teleprompter runs through XWayland (automatic; it needs `DISPLAY`, which
GNOME provides) to position the drop-down. Set `GDK_BACKEND` yourself to
override, or choose *In the editor window* in Settings to run natively on
Wayland.

### Fedora (RPM)

```bash
sudo dnf install https://github.com/brent-holden/teleprompter/releases/latest/download/teleprompter-0.3.0-1.fc45.noarch.rpm
python3 -m pip install --user sherpa-onnx   # for voice follow (not packaged in Fedora)
```

### Ubuntu/Debian (.deb)

```bash
sudo apt install ./teleprompter_0.3.0-1_all.deb
python3 -m pip install --user --break-system-packages sherpa-onnx   # for voice follow
```

The deb depends on `python3`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`
and `libx11-6`, installed automatically; GStreamer (for the microphone) is
recommended.

### Flatpak

```bash
flatpak install --user teleprompter-0.3.0.flatpak
flatpak run io.github.brent_holden.Teleprompter
```

The Flatpak bundles the speech recogniser (x86_64) and has microphone access
(`--socket=pulseaudio` — Flatpak has no microphone portal yet) and network
access (only used to download the speech model once).

### From source

```bash
# Fedora
sudo dnf install python3-gobject gtk4 libadwaita
# macOS (for development)
brew install pygobject gtk4 libadwaita

pip install --user .
teleprompter script.txt          # opens the editor and drops the script down
teleprompter                     # opens the editor to paste a script
```

`TELEPROMPTER_DEMO=1 teleprompter` drops down a built-in sample script.

## Voice follow (English only)

Voice follow currently understands **English only** — the speech model it
uses is English, and other languages will be recognised poorly or not at
all. Multi-language support is planned (the model registry in
`teleprompter/speech/model.py` is keyed by language for this).

To use it, click the **microphone** button in the drop-down's controls (or
press **V**, or turn on *Settings → Voice follow*), then press **Space** or
play to start listening. The first time, Teleprompter downloads the English
speech model (122 MB download, 42 MB on disk, into
`~/.local/share/teleprompter/models/`) — progress shows in the drop-down. You
can also download it ahead of time from Settings.

How it works: microphone audio is captured with GStreamer, recognised by
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (a streaming Zipformer
model; about 0.3 s behind your voice, using a few percent of one CPU core),
and matched against the script with fuzzy word alignment adapted from
Textream — tolerant of misrecognitions and ad-libs, forward-only, and able
to re-find your place if you skip ahead. Nothing is sent anywhere.

**Choosing the microphone**: *Settings → Voice follow → Microphone* lists
your real inputs (speaker "Monitor of …" loopbacks are left out), with
**System default** first — the default choice, following whatever GNOME's
Sound settings call the default input. Pick a specific mic if your default
isn't the one you speak into (docks and webcams often grab the default);
use **Test** to see a live input level and check it hears you. The choice is
remembered by the device's stable PulseAudio/PipeWire name, the list updates
as you plug devices in and out, and if the chosen mic is unplugged voice
follow falls back to the system default and says so.

Requirements: `sherpa-onnx` (bundled in the Flatpak; `pip install --user
sherpa-onnx` for RPM/deb/source), GStreamer with `pulsesrc` (PipeWire's
PulseAudio server provides it on Fedora). If something's missing, the
drop-down says what. Voice follow works in the drop-down prompter; the
in-window prompter scrolls by speed only.

## Keyboard and mouse

| Input                  | Drop-down prompter            | In-window prompter            |
|------------------------|-------------------------------|-------------------------------|
| Space                  | Play / pause (with voice follow: start / stop listening) | Play / pause |
| V                      | Voice follow on / off         | —                             |
| Up / Down              | Speed ±10 wpm (20–400)        | Speed ±10 wpm (20–400)        |
| Esc                    | Slide away (pauses)           | Leave fullscreen              |
| F                      | —                             | Toggle fullscreen             |
| Click in the text      | Jump to that spot             | Jump to that spot             |
| Ctrl+Enter (editor)    | Start                         | Start                         |
| Tray: left-click       | Show / hide                   | —                             |
| Tray: scroll           | Speed ±10 wpm                 | —                             |

The drop-down's controls (back to start, slower, play/pause, faster, voice
follow, hide)
appear when the pointer is over it. The in-window control bar hides itself 3
seconds after scrolling starts and comes back when you move the mouse or pause.
Resuming mid-script doesn't repeat the countdown.

## Settings

Via the gear button in the header bar (written to
`~/.config/teleprompter/settings.ini`):

- Font family, size (16–200 pt), line spacing (0.8–3.0), text color
- Prompter: drop down from the top of the screen (default) or in the editor
  window; drop-down width, height and font size
- 3-second countdown on/off
- Default speed in words per minute (same value as the editor's Speed slider)
- Voice follow (English only): on/off, microphone (system default or a
  specific input, with a live level test), spoken-word highlight colour, and
  the speech model (status and download)

## Development

```bash
pip install --user pytest
python3 -m pytest -v
```

The core logic (`Script`, `ScrollController`, `Countdown`, `SettingsStore`,
drop-down placement maths, the speech-to-script matcher and model installer)
is fully unit-tested headless; real speech recognition is tested on the
model's recorded sample clips (needs `sherpa-onnx` and the model under
`~/.cache/teleprompter/test-models/` or `$TELEPROMPTER_TEST_MODELS`, else
those tests skip); the tray's D-Bus
protocol is tested on a private bus (`Gio.TestDBus`, needs `dbus-daemon`); GTK-dependent tests skip automatically without a
display (run them headless with `xvfb-run -a python3 -m pytest`). The
`PromptView` tests render real frames and check where the text lands —
padding, margins, scrolling and every flip mode.

### Packaging

One script per format in [`packaging/`](packaging/), output in `dist/`:

| Format  | Command                         | Needs                                          |
|---------|---------------------------------|------------------------------------------------|
| RPM     | `packaging/build-rpm.sh`        | `rpm-build python3-pytest gobject-introspection` |
| deb     | `packaging/build-deb.sh`        | podman or docker (builds in `ubuntu:26.04`)    |
| Flatpak | `packaging/build-flatpak.sh`    | `flatpak-builder` (fetches GNOME 51 SDK)       |

Each build runs the test suite. Add `--install` to the Flatpak script to
install the bundle for your user.

### CI and releases

GitHub Actions ([`.github/workflows/`](.github/workflows/)):

- **CI** (every branch push and PR): the full suite on Fedora 45 under Xvfb,
  with sherpa-onnx and the (cached) English model installed — the job fails
  if any test is skipped — plus desktop/appstream
  validation, then builds all three packages.
- **Release** (pushing a `v*` tag): builds all three packages and attaches
  them to a GitHub release.

To release: bump `version` in `pyproject.toml`, `Version` and `%changelog` in
`packaging/teleprompter.spec`, and the `<release>` in the metainfo, then:

```bash
git tag v0.3.0 && git push origin v0.3.0
```

## Roadmap

Planned on the same foundation (see
[`docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md`](docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md)):

- Voice follow in more languages (today: English only)
- Remote control / Director mode (browser-based script editing)
- `.pptx` presenter-notes import, multi-page scripts

## Credits

Inspired by [Textream](https://github.com/f/textream) (MIT). This is an
independent GTK4/Adwaita implementation, not a port. MIT licensed — see
[LICENSE](LICENSE).
