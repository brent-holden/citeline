# Teleprompter Classic

A teleprompter for Fedora Linux (and any GTK4 desktop), inspired by
[Textream](https://github.com/f/textream) for macOS. Paste or open a script,
then read it while it scrolls at a steady words-per-minute rate you can adjust
on the fly.

Built with Python, GTK 4 and libadwaita, so it looks at home on GNOME and Fedora.

## Features

- **Adjustable speed**: slider and keyboard shortcuts, expressed in words per
  minute (20–400), tweakable mid-read
- **Play/pause** with Space; click anywhere in the text to jump there
- **Fullscreen** for recording setups (F to enter, Esc to leave)
- **3-2-1 countdown** before scrolling starts (optional)
- **Flip horizontally/vertically** for beam-splitter mirror rigs
- **Typography** — font family, size, line spacing, text color — on an
  always-dark background regardless of desktop theme, persisted between runs
  along with speed and flip settings
- Paste a script into the editor, or open `.txt` / `.md` files

## Install

### Fedora (RPM)

```bash
sudo dnf install python3-gobject gtk4 libadwaita
sudo dnf install https://github.com/brent-holden/teleprompter/releases/latest/download/teleprompter-0.1.0-1.fc45.noarch.rpm
```

### Ubuntu/Debian (.deb)

```bash
sudo apt install ./teleprompter_0.1.0-1_all.deb
```

The deb depends on `python3`, `python3-gi`, `gir1.2-gtk-4.0` and
`gir1.2-adw-1`, installed automatically.

### Flatpak

```bash
flatpak install --user teleprompter-0.1.0.flatpak
flatpak run io.github.brent_holden.Teleprompter
```

### From source

```bash
# Fedora
sudo dnf install python3-gobject gtk4 libadwaita
# macOS (for development)
brew install pygobject gtk4 libadwaita

pip install --user .
teleprompter script.txt          # or with no arguments to paste a script
```

`TELEPROMPTER_DEMO=1 teleprompter` opens a built-in sample script.

## Keyboard shortcuts

| Key                | Action                          |
|--------------------|---------------------------------|
| Space              | Play / pause                    |
| Up / Down          | Speed ±10 wpm (20–400)          |
| F                  | Toggle fullscreen               |
| Esc                | Leave fullscreen                |
| Click              | Jump to that spot in the script |
| Ctrl+Enter         | Start (from the paste editor)   |

The on-screen control bar hides itself 3 seconds after scrolling starts and
comes back when you move the mouse or pause.

## Settings

Via the gear button in the header bar (written to
`~/.config/teleprompter/settings.ini`):

- Font family, size (16–200 pt), line spacing (0.8–3.0), text color
- 3-second countdown on/off
- Default speed in words per minute

## Development

```bash
pip install --user pytest
python3 -m pytest -v
```

The core logic (`Script`, `ScrollController`, `Countdown`, `SettingsStore`) is
fully unit-tested headless; GTK-dependent tests skip automatically without a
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

- **CI** (every branch push and PR): the full suite on Fedora 45 under Xvfb —
  the job fails if any GTK test is skipped — plus desktop/appstream
  validation, then builds all three packages.
- **Release** (pushing a `v*` tag): builds all three packages and attaches
  them to a GitHub release.

To release: bump `version` in `pyproject.toml`, `Version` and `%changelog` in
`packaging/teleprompter.spec`, and the `<release>` in the metainfo, then:

```bash
git tag v0.1.0 && git push origin v0.1.0
```

## Roadmap

Planned on the same foundation (see
[`docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md`](docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md)):

- Word tracking via speech recognition
- Voice-activated scrolling
- Remote control / Director mode (browser-based script editing)
- `.pptx` presenter-notes import, multi-page scripts

## Credits

Inspired by [Textream](https://github.com/f/textream) (MIT). This is an
independent GTK4/Adwaita implementation, not a port. MIT licensed — see
[LICENSE](LICENSE).
