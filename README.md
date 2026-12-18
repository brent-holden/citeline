# Teleprompter Classic

A teleprompter for Fedora Linux (and any GTK4 desktop), inspired by
[Textream](https://github.com/f/textream) for macOS. It lives in your system
tray; when you start a script, the prompter **drops down from the top of the
screen**, centred under the top bar and above your other windows, and scrolls
at a steady words-per-minute rate you can adjust on the fly — or **follows
your voice**, highlighting each word as you say it — in English and 34 other
languages.

Built with Python, GTK 4 and libadwaita, so it looks at home on GNOME and Fedora.

## Features

- **Tray app**: left-click the tray icon to show/hide the prompter, scroll over
  it to change speed, right-click for Show/Hide, Play/Pause, Edit Script, Open
  Script, Settings and Quit. Closing the editor keeps it running in the tray.
- **System-wide shortcuts**: control the drop-down while another app — your
  video call — has focus: Ctrl+Alt+P show/hide, Ctrl+Alt+Space play/pause,
  Ctrl+Alt+Up/Down speed, Ctrl+Alt+Home back to start, Ctrl+Alt+V voice
  follow. They go through the desktop's GlobalShortcuts portal, so GNOME asks
  you to confirm (or change) them the first time. Without the portal, bind
  `teleprompter --play-pause` etc. to keys yourself ([below](#keyboard-and-mouse)).
- **Drop-down prompter**: a dark panel with rounded corners slides down from
  the top centre of the screen you're using (the monitor under the mouse, or
  one you choose) and stays above other windows. Drag the ⠿ handle in its
  controls to slide it sideways under your webcam (double-click to
  re-centre). Hover to reveal its controls; Esc slides it away (and pauses).
- **Three ways to scroll**, picked under the editor (*Scrolling*):
  **Fixed speed**; **While I talk** — that speed, but only while the mic
  hears you, pausing when you stop (no speech model needed); and **Follow my
  words** (voice follow, below).
- **Time left and pace** in the prompter's top-left corner: at a fixed speed
  the time to the end; in the mic modes, your measured words per minute over
  the last 30 s and the time left at that pace.
- **Adjustable speed**: a Speed slider next to Start in the editor, plus
  keyboard shortcuts, drop-down buttons and tray scroll — all in words per
  minute (20–400), tweakable mid-read. They stay in sync, and the slider's
  value is remembered as your default speed for next time.
- **Voice follow** in 35 languages, in the drop-down and the in-window
  prompter: it listens instead of scrolling at a fixed speed. Words you've said turn
  amber, the word you just said is underlined, and the text scrolls to keep
  your current line at the reading line. Ad-libs pause it; skipping ahead
  (even a whole paragraph) is picked up; clicking a line re-starts following
  from there. Recognition runs **offline on your computer** — audio never
  leaves it. See [Voice follow](#voice-follow) below.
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
sudo dnf install https://github.com/brent-holden/teleprompter/releases/latest/download/teleprompter-0.4.1-1.fc45.noarch.rpm
python3 -m pip install --user sherpa-onnx   # for voice follow (not packaged in Fedora)
```

### Ubuntu/Debian (.deb)

```bash
sudo apt install ./teleprompter_0.4.1-1_all.deb
python3 -m pip install --user --break-system-packages sherpa-onnx   # for voice follow
```

The deb depends on `python3`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`
and `libx11-6`, installed automatically; GStreamer (for the microphone) is
recommended.

### Flatpak

```bash
flatpak install --user teleprompter-0.4.1.flatpak
flatpak run io.github.brent_holden.Teleprompter
```

The Flatpak bundles the speech recogniser (x86_64) and has microphone access
(`--socket=pulseaudio` — Flatpak has no microphone portal yet) and network
access (only used to download speech models).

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

## Voice follow

1. In the editor, choose **🎤 Follow my words** under *Scrolling*.
2. Press **Start** and read aloud.

That's it. The prompter listens instead of scrolling at a fixed speed, and a
small **mic meter** in its top-right corner shows it can hear you. The first
time, it downloads the speech model for your language (progress shows in the
prompter). Pick another language in *Settings → Voice follow → Language*
(English by default).

**Microphone**: voice follow listens on your **system default input** —
whatever GNOME's Sound settings call the default — unless you pick another
in *Settings → Voice follow → Microphone*. If the mic hears nothing for a
few seconds, the drop-down says so; if it hears you but the words don't
match the script, it suggests checking the language.

You can also toggle voice follow with the 🎤 button in the prompter's
controls or **V** (turning it off returns to the mode you used before), and pause/resume listening with **Space**. Models you no
longer need can be removed in Settings (🗑).

### Languages and models

Each language has a recommended model, chosen automatically; where there's
a choice, *Settings → Speech model* lets you pick another. All are streaming
[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) models, tested with
real recordings in each language:

| Language | Recommended model | Download | Licence |
|---|---|---|---|
| English | Zipformer 20M (fast) | 122 MB | Apache-2.0 |
| Deutsch, Français | Kroko | 58 / 57 MB | CC-BY-SA 4.0 (Banafo) |
| Español | Kroko | 124 MB | CC-BY-SA 4.0 (Banafo) |
| Русский | Zipformer small | 24 MB | Apache-2.0 |
| 中文 | Zipformer CTC small | 21 MB | Apache-2.0 |
| 한국어 | Zipformer | 418 MB (132 MB on disk) | none stated upstream |
| 日本語 | Vosk small (Kaldi) | 39 MB | Apache-2.0 |
| 中文 + English, mixed | X-ASR (alternative for zh/en) | 134 MB | Apache-2.0 |
| Arabic, Bulgarian, Croatian, Czech, Danish, Dutch, Estonian, Finnish, Greek, Hebrew, Hindi, Hungarian, Italian, Latvian, Lithuanian, Maltese, Norwegian, Polish, Portuguese, Romanian, Slovak, Slovenian, Swedish, Thai, Turkish, Ukrainian, Vietnamese | Multilingual Nemotron 3.5 (also an alternative for the languages above) | 475 MB (682 MB on disk) | OpenMDW-1.1 (NVIDIA) |

The multilingual model is much larger and heavier (it uses 4 CPU threads);
the dedicated models run on a few percent of one core. Chinese, Japanese and
Thai are matched character by character, since they're written without
spaces. Models are downloaded at runtime from the
[sherpa-onnx releases](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models),
never bundled, so each keeps its own licence.

### How it works

Microphone audio is captured with GStreamer, recognised by sherpa-onnx (the
English model runs about 0.3 s behind your voice),
and matched against the script with fuzzy word alignment adapted from
Textream — tolerant of misrecognitions and ad-libs, forward-only, and able
to re-find your place if you skip ahead. Nothing is sent anywhere.

**Choosing the microphone**: *Settings → Voice follow → Microphone* lists
**System default (…)** first — the default — then every input (speaker
"Monitor of …" loopbacks are left out). Use **Test** to see a live input
level. A specific choice is remembered by the device's stable
PulseAudio/PipeWire name; if it's unplugged, voice follow uses the system
default and says so.

**Diagnostics**: `~/.cache/teleprompter/voice.log` records which mic and
model were used, whether any sound arrived, and errors — never audio. Run
with `TELEPROMPTER_DEBUG=1` to also log what was recognised.

Requirements: `sherpa-onnx` (bundled in the Flatpak; `pip install --user
sherpa-onnx` for RPM/deb/source), GStreamer with `pulsesrc` (PipeWire's
PulseAudio server provides it on Fedora). If something's missing, the
prompter says what. Voice follow works in both the drop-down and the
in-window (fullscreen) prompter.

## Keyboard and mouse

| Input                  | Drop-down prompter            | In-window prompter            |
|------------------------|-------------------------------|-------------------------------|
| Space                  | Play / pause (with voice follow: start / stop listening) | Play / pause |
| V                      | Voice follow on / off         | Voice follow on / off         |
| Up / Down              | Speed ±10 wpm (20–400)        | Speed ±10 wpm (20–400)        |
| Esc                    | Slide away (pauses)           | Leave fullscreen              |
| F                      | —                             | Toggle fullscreen             |
| Click in the text      | Jump to that spot             | Jump to that spot             |
| Ctrl+Enter (editor)    | Start                         | Start                         |
| Tray: left-click       | Show / hide                   | —                             |
| Tray: scroll           | Speed ±10 wpm                 | —                             |
| Ctrl+Alt+P (system-wide)     | Show / hide             | —                             |
| Ctrl+Alt+Space (system-wide) | Play / pause (slides down if hidden) | —              |
| Ctrl+Alt+Up / Down (system-wide) | Speed ±10 wpm       | —                             |
| Ctrl+Alt+Home (system-wide)  | Back to the start       | —                             |
| Ctrl+Alt+V (system-wide)     | Voice follow on / off   | —                             |

The **system-wide** shortcuts work whichever app has focus (they act on the
drop-down, creating it if needed). They're registered with the desktop's
GlobalShortcuts portal (GNOME 48+, KDE Plasma): the first time, your desktop
shows them for you to confirm or assign other keys. Turn them off in
*Settings → Behavior → System-wide shortcuts*.

**No portal?** The same controls are command-line flags that act on the
running Teleprompter, so you can bind them in *GNOME Settings → Keyboard →
View and Customize Shortcuts → Custom Shortcuts*:

| Command                       | Does                                   |
|-------------------------------|----------------------------------------|
| `teleprompter --toggle`       | Show / hide the prompter               |
| `teleprompter --play-pause`   | Play / pause (slides down if hidden)   |
| `teleprompter --faster`       | Speed +10 wpm                          |
| `teleprompter --slower`       | Speed −10 wpm                          |
| `teleprompter --restart`      | Back to the start                      |
| `teleprompter --toggle-voice` | Voice follow on / off                  |

If Teleprompter isn't running, these start it (opening the editor). In the
Flatpak, use `flatpak run io.github.brent_holden.Teleprompter --play-pause`.

The drop-down's controls (move handle, back to start, slower, play/pause,
faster, voice follow, hide)
appear when the pointer is over it. The in-window control bar hides itself 3
seconds after scrolling starts and comes back when you move the mouse or pause.
Resuming mid-script doesn't repeat the countdown.

## Settings

Via the gear button in the header bar (written to
`~/.config/teleprompter/settings.ini`):

- Font family, size (16–200 pt), line spacing (0.8–3.0), text color
- Prompter: drop down from the top of the screen (default) or in the editor
  window; drop-down width, height and font size; which monitor it drops on
  (default: the one under the pointer) and its sideways offset; time left
  and pace on/off
- 3-second countdown on/off
- System-wide shortcuts on/off (default on; see [Keyboard and mouse](#keyboard-and-mouse))
- Default speed in words per minute (same value as the editor's Speed slider)
- Scrolling: fixed speed, while I talk, or follow my words (same as the
  editor's choice)
- Voice follow: on/off (a shortcut for *Follow my words*), language (35, searchable), speech model (recommended
  or an alternative; status, download, remove), microphone (system default
  or a specific input, with a live level test),
  spoken-word highlight colour

## Development

```bash
pip install --user pytest
python3 -m pytest -v
```

The core logic (`Script`, `ScrollController`, `Countdown`, `SettingsStore`,
`PromptSession` — modes, countdown, time left and pace — drop-down placement, the speech-to-script matcher and model installer)
is fully unit-tested headless; real speech recognition is tested on the
model's recorded sample clips (needs `sherpa-onnx` and the model under
`~/.cache/teleprompter/test-models/` or `$TELEPROMPTER_TEST_MODELS`, else
those tests skip); the tray's D-Bus
protocol and the global shortcuts (against a fake GlobalShortcuts portal) are
tested on private buses (needs `dbus-daemon`); GTK-dependent tests skip automatically without a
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
  with sherpa-onnx and small (cached) English, Russian, Chinese and Japanese
  models installed, covering every recogniser type — the job fails
  if any test is skipped — plus desktop/appstream
  validation, then builds all three packages.
- **Release** (pushing a `v*` tag): builds all three packages and attaches
  them to a GitHub release.

To release: bump `version` in `pyproject.toml`, `Version` and `%changelog` in
`packaging/teleprompter.spec`, and the `<release>` in the metainfo, then:

```bash
git tag v0.4.1 && git push origin v0.4.1
```

## Roadmap

Planned on the same foundation (see
[`docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md`](docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md)):

- Remote control / Director mode (browser-based script editing)
- `.pptx` presenter-notes import, multi-page scripts

## Credits

Inspired by [Textream](https://github.com/f/textream) (MIT). This is an
independent GTK4/Adwaita implementation, not a port. MIT licensed — see
[LICENSE](LICENSE).
