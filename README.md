# Citeline

A teleprompter for GNOME, inspired by
[Textream](https://github.com/f/textream) for macOS. It lives in your system
tray; when you start a script, the prompter **drops down from the top of the
screen**, centred under the top bar and above your other windows, and scrolls
at a steady words-per-minute rate you can adjust on the fly — or **follows
your voice**, highlighting each word as you say it — in English and 34 other
languages.

Built with Python, GTK 4 and libadwaita, so it looks at home on GNOME, on any
distribution.

![The drop-down prompter following the speaker's voice: the words already read are dimmed and the next ones sit on the reading line](data/screenshots/dropdown.png)

> **Formerly Teleprompter.** Up to 0.5 this app was called *Teleprompter*
> (app ID `io.github.brent_holden.Teleprompter`, command `teleprompter`).
> RPM, .deb and source installs move their settings, scripts and speech
> models over by themselves on first start. The Flatpak has a new app ID, so
> install Citeline, copy your data across, then remove the old app:
>
> ```bash
> old=~/.var/app/io.github.brent_holden.Teleprompter new=~/.var/app/io.github.brent_holden.Citeline
> mkdir -p "$new/config" "$new/data"
> cp -a "$old/config/teleprompter" "$new/config/citeline"
> cp -a "$old/data/teleprompter" "$new/data/citeline"
> flatpak uninstall --user io.github.brent_holden.Teleprompter
> ```

## Features

<img src="data/screenshots/editor.png" alt="The editor window with a script pasted in, the scrolling mode buttons and the speed slider" width="610">

- **Tray app**: left-click the tray icon to show/hide the prompter, scroll over
  it to change speed, right-click for Show/Hide, Play/Pause, Edit Script, Open
  Script, Settings, About (version, links, credits and license) and Quit. Closing the editor keeps it running in the tray.
  It **starts in the tray** (just the icon; launch it again, or choose Edit
  Script, for the editor) and **starts at login** — turn that off in
  *Settings → Behavior → Start at login* (asked through the desktop's
  Background portal, so it works in the Flatpak). The tray is optional:
  without a tray host (GNOME without the AppIndicator extension) it opens
  the editor instead, and closing the editor still leaves it running — the
  drop-down, system-wide shortcuts and phone remote keep working, and
  launching it again brings the editor back. Quit from the editor's main
  menu (Ctrl+Q).
- **System-wide shortcuts**: control the drop-down while another app — your
  video call — has focus: Ctrl+Alt+P show/hide, Ctrl+Alt+Space play/pause,
  Ctrl+Alt+Up/Down speed, Ctrl+Alt+Home back to start, Ctrl+Alt+V voice
  follow. They go through the desktop's GlobalShortcuts portal: set them up
  once in *Settings → Behavior → System-wide shortcuts → Set Up…*, where
  GNOME lets you confirm (or change) the keys. Without the portal, bind
  `citeline --play-pause` etc. to keys yourself ([below](#keyboard-and-mouse)).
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
- **Markdown scripts**: `**bold**`, `*italic*` and `# headings` show as
  formatting (the markup characters are hidden), `- ` items as bullets, and
  stage cues like `[pause]` or `[take a breath]` as small chips that voice
  follow never waits for. See [Writing scripts](#writing-scripts).
- **Sections**: headings split the script into sections — jump to one from
  the *Sections* (list) button in the prompter's controls, or step through them
  with PageDown / PageUp
- Paste a script into the editor, or open `.txt` / `.md` files — or a
  **presentation or document**: PowerPoint `.pptx` and LibreOffice `.odp`
  decks become a script of their **speaker notes**, one section per slide
  starting with a `[Slide N]` line (voice follow skips `[...]` cues; a deck
  with no notes at all uses the text on the slides instead). Word `.docx`,
  LibreOffice `.odt` and `.pdf` files open as their text. See
  [Opening documents](#opening-documents). The editor
  **autosaves** (`~/.local/share/citeline/draft.txt`) and brings your
  text back next time; the 🕘 button lists **recently opened scripts**
- **Main menu** (☰ in the editor's header bar, or F10): *Settings*
  (Ctrl+,), *Keyboard Shortcuts* (Ctrl+?) — a list of every key below,
  including the system-wide ones — *About Citeline* and *Quit* (Ctrl+Q;
  closing the editor leaves Citeline running)
- **Phone remote** (off by default): control the prompter from a phone or
  tablet browser on the same network — play/pause, speed, jump, show/hide —
  and send it a new script (*Director mode*). See [Phone remote](#phone-remote).

## Install

### Requirements on GNOME

GNOME needs the **AppIndicator** extension to show tray icons (KDE has tray
support built in). The RPM and deb recommend it; to enable it:

```bash
sudo dnf install gnome-shell-extension-appindicator
gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com
```

Without a tray, Citeline still works: it opens the editor when started, and
closing the editor hides it rather than quitting (launch Citeline again to
bring it back; *Quit* in its main menu, or Ctrl+Q, ends it).

GNOME on Wayland doesn't let apps place their own windows or keep them on top,
so Citeline runs through XWayland (automatic; it needs `DISPLAY`, which
GNOME provides) to position the drop-down. Set `GDK_BACKEND` yourself to
override, or choose *In the editor window* in Settings to run natively on
Wayland. GTK is phasing out its X11 backend; what happens then (layer shell
on KDE and wlroots compositors, a GNOME Shell extension, in-window mode) is
planned in [docs/wayland.md](docs/wayland.md).

### Flatpak (recommended)

Install from Citeline's Flatpak repository (x86_64; the GNOME runtime
comes from Flathub, which is added automatically if needed) and get updates
through `flatpak update` or GNOME Software:

```bash
flatpak install --user https://brent-holden.github.io/citeline/io.github.brent_holden.Citeline.flatpakref
flatpak run io.github.brent_holden.Citeline
```

Or add the repository as a remote first:

```bash
flatpak remote-add --user --if-not-exists citeline https://brent-holden.github.io/citeline/citeline.flatpakrepo
flatpak install --user citeline io.github.brent_holden.Citeline
```

The repository is signed with the key in
[`packaging/flatpak/citeline-repo.gpg`](packaging/flatpak/citeline-repo.gpg).
Each [release](https://github.com/brent-holden/citeline/releases) also
has a single-file bundle (`flatpak install --user citeline-0.7.1.flatpak`),
which doesn't update itself, and `SHA256SUMS` for every download.

The Flatpak keeps its files under `~/.var/app/io.github.brent_holden.Citeline/`
(`config/citeline/`, `data/citeline/`, `cache/citeline/`) where this README
says `~/.config/citeline/`, `~/.local/share/citeline/` and
`~/.cache/citeline/`.

The Flatpak bundles the speech recogniser (x86_64) and has microphone access
(`--socket=pulseaudio` — Flatpak has no microphone portal yet) and network
access (used to download speech models, and by the phone remote when you
turn it on). It may also ask firewalld, read-only, whether the phone remote's
port is open (`--system-talk-name=org.fedoraproject.FirewallD1`); it can't
change the firewall.

### Fedora (RPM from the release)

```bash
sudo dnf install https://github.com/brent-holden/citeline/releases/latest/download/citeline-0.7.1-1.fc45.noarch.rpm
python3 -m pip install --user sherpa-onnx   # for voice follow (not packaged in Fedora)
```

### Ubuntu/Debian (.deb)

```bash
wget https://github.com/brent-holden/citeline/releases/latest/download/citeline_0.7.1-1_all.deb
sudo apt install ./citeline_0.7.1-1_all.deb
python3 -m pip install --user --break-system-packages sherpa-onnx   # for voice follow
```

The deb depends on `python3`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`
and `libx11-6`, installed automatically; GStreamer (for the microphone) and
Poppler (for opening PDFs) are recommended.

### From source

```bash
# Fedora
sudo dnf install python3-gobject gtk4 libadwaita
sudo dnf install poppler-glib   # optional: open PDFs as scripts
# macOS (for development)
brew install pygobject gtk4 libadwaita

pip install --user .
citeline script.txt          # opens the editor and drops the script down
citeline                     # opens the editor to paste a script
```

`CITELINE_DEMO=1 citeline` drops down a built-in sample script.

## Writing scripts

Scripts are plain text with a little Markdown:

```markdown
# Opening
**Good morning** everyone, and *thanks* for joining. [smile]

## The plan
- what we changed [slide]
- why it _matters_ [pause]
```

| You write | The prompter shows |
|---|---|
| `# Title`, `## Subtitle`, … (at the start of a line) | a larger bold heading, which starts a section |
| `**bold**` | **bold** |
| `*italic*` or `_italic_` | *italic* |
| `- item` or `* item` | • item |
| `[pause]`, `[slide]`, `[breathe]`, `[smile]`, any `[word or two]` | a small rounded cue chip, never spoken |

It's deliberately cautious, so ordinary text isn't mangled: `2*3*4`,
`snake_case_words`, a lone `*` and unmatched `**` stay as written, and a
script with no markup looks exactly as before. Longer bracketed notes
(more than three words, on one line) stay as plain text but, like cues, are
skipped by voice follow. Word counts (scroll speed, time left) leave out
markup and cues, and count each character of Chinese, Japanese and Thai as
a word, as voice follow does.

## Opening documents

*Open Script* (and `citeline FILE`) accept:

| File | What becomes the script |
|---|---|
| `.txt`, `.md` | The file as-is (UTF-8) |
| `.pptx` (PowerPoint), `.odp` (Impress) | Speaker/presenter notes, in slide order, each slide starting with `[Slide N]`; slide text if the deck has no notes |
| `.docx` (Word), `.odt` (Writer) | The paragraphs (footnotes and comments left out) |
| `.pdf` | The text of each page (needs Poppler, below) |

Office files are read directly (no LibreOffice needed). PDFs use the Poppler
GObject bindings (`poppler-glib` on Fedora, `gir1.2-poppler-0.18` on
Ubuntu/Debian — recommended by the RPM and deb) or, failing that, the
`pdftotext` command (`poppler-utils`). The Flatpak doesn't include Poppler
yet, so it opens every format except PDF. Edit
the imported text in the editor as usual; the original file isn't changed.
Files over 200 MB or with more than 5 MB of text are refused.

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
English model runs about 0.3 s behind your voice) — which is told the
script's rare words (names, jargon: anything the model splits into several
pieces, up to 100) as **hotwords**, so it hears "Prynne" rather than a near
miss (all models except the large multilingual one),
and matched against the script with fuzzy word alignment adapted from
Textream — tolerant of misrecognitions and ad-libs, forward-only, and able
to re-find your place if you skip ahead. Nothing is sent anywhere.

**Choosing the microphone**: *Settings → Voice follow → Microphone* lists
**System default (…)** first — the default — then every input (speaker
"Monitor of …" loopbacks are left out). Use **Test** to see a live input
level. A specific choice is remembered by the device's stable
PulseAudio/PipeWire name; if it's unplugged, voice follow uses the system
default and says so.

**Diagnostics**: `~/.cache/citeline/voice.log` records which mic and
model were used, whether any sound arrived, and errors — never audio. Run
with `CITELINE_DEBUG=1` to also log what was recognised.

Requirements: `sherpa-onnx` (bundled in the Flatpak; `pip install --user
sherpa-onnx` for the RPM, deb and source installs — it isn't packaged in
Fedora or Ubuntu), GStreamer with `pulsesrc` (PipeWire's
PulseAudio server provides it on Fedora). If something's missing, the
prompter says what. Voice follow works in both the drop-down and the
in-window (fullscreen) prompter.

## Phone remote

Control the prompter from a phone or tablet's web browser — handy when
someone else runs the prompter, or the computer is across the room. Nothing
to install on the phone.

### Setting it up

1. *Settings → Phone remote → Allow phone remote*.
2. Scan the QR code with the phone's camera, or open the link shown under it
   (`http://<your computer's address>:8765/?t=<secret>`; copy button
   alongside). The phone must be on the same network (Wi-Fi/LAN).
3. Under the link, Settings shows whether your firewall lets the phone in
   (see [Firewall](#firewall)). If it says the firewall blocks the phone
   remote, run the command it shows.

### What the phone page does

- Big buttons for **play/pause**, **restart**, **slower/faster** (with the
  current wpm), **voice follow** on/off and **show/hide the prompter**.
- A **progress bar** you can tap to jump anywhere in the script, and the
  **time left**.
- **Director mode**: type or paste a script and press **Send to prompter**.
  It replaces the script, drops the prompter down and waits, paused at the
  top, for someone to press Play. The script also appears in the editor.

The remote drives the drop-down prompter.

### How it works

Turning it on starts a small web server inside the app (Python's standard
library, on a background thread) on port **8765**; if that port is busy it
tries the next nine and shows the one it got (*Settings → Phone remote →
Port* to choose another). The server answers only:

| Request        | What it does                                                        |
|----------------|---------------------------------------------------------------------|
| `GET /`        | the remote page (one self-contained page, built into the app)       |
| `GET /state`   | play state, mode, wpm, progress, time left, script name (JSON)      |
| `POST /action` | play-pause, restart, faster, slower, toggle-voice, toggle-prompter, or jump to a fraction |
| `POST /script` | replace the script (Director mode)                                  |

The page polls `/state` to keep its display current and posts to `/action`
when you tap a button. Every action runs on the app's main loop, exactly as
if you'd pressed the key on the computer.

### Security

- **Off by default.** Nothing listens on the network until you turn it on;
  turning it off stops the server.
- **Secret link.** The link carries a random token (128 bits). Every request
  without it — or with an old one — is refused (403). Anyone who has the
  link can control the prompter, so share it only with your crew. **New
  link** in Settings makes a new token; the old link stops working at once.
- **Local network only, plain HTTP.** It's meant for your home/studio
  network: the traffic isn't encrypted, so don't use it on untrusted public
  Wi-Fi, and don't forward the port to the internet.
- It serves only its own built-in page and the JSON API above (no files from
  disk), caps request sizes and JSON nesting, and keeps the token out of logs
  and referrers.

### Firewall

A firewall that rejects incoming connections stops the phone from opening
the link (the page just times out). Fedora Workstation's default zone
(`FedoraWorkstation`) allows ports 1025–65535, but a network assigned to
another zone (`home`, `public`, …) usually doesn't.

When the remote is on, Settings checks for you, read-only and without root:

- **firewalld** (Fedora, RHEL, openSUSE): it asks firewalld over D-Bus which
  zone the network in the link is in, reads that zone and the active
  policies that apply to traffic into this computer (their ports, services
  and rich rules), and works out whether a phone on your network can reach
  the remote's port. It shows *The firewall lets your network connect* or
  *The firewall blocks the phone remote*, with the zone. The refresh button
  checks again.
- **ufw** (Ubuntu, Debian): ufw's rules can't be read without root, so if
  ufw is on (or, from the Flatpak, might be) it says the firewall *may*
  block the phone remote.

When it's blocked, Settings shows the command that opens the port **only to
your local network**, with a copy button. For firewalld on a
`192.168.0.0/23` network in zone `home`:

```sh
sudo firewall-cmd --permanent --zone=home --add-rich-rule='rule family="ipv4" source address="192.168.0.0/23" port port="8765" protocol="tcp" accept' && sudo firewall-cmd --reload
```

For ufw:

```sh
sudo ufw allow from 192.168.0.0/23 to any port 8765 proto tcp comment citeline
```

The RPM and .deb also offer **Fix Now**, which runs that command after
asking for your password (pkexec). The Flatpak can only show the command:
its sandbox can read the firewall but not change it. The rule covers the
network you were on when you ran it; run it again after moving to another
network, or after changing the port.

To remove the rule later, run the same command with `--remove-rich-rule`
instead of `--add-rich-rule` (firewalld), or
`sudo ufw delete allow from 192.168.0.0/23 to any port 8765 proto tcp` (ufw).

## Keyboard and mouse

<img src="data/screenshots/shortcuts.png" alt="The Keyboard Shortcuts dialog listing the editor, prompter and system-wide keys" width="420">

| Input                  | Drop-down prompter            | In-window prompter            |
|------------------------|-------------------------------|-------------------------------|
| Space                  | Play / pause (with voice follow: start / stop listening) | Play / pause |
| V                      | Voice follow on / off         | Voice follow on / off         |
| Up / Down              | Speed ±10 wpm (20–400)        | Speed ±10 wpm (20–400)        |
| PageDown / PageUp      | Next / previous section       | Next / previous section (not in the editor) |
| Esc                    | Slide away (pauses)           | Leave fullscreen              |
| F                      | —                             | Toggle fullscreen             |
| Click in the text      | Jump to that spot             | Jump to that spot             |
| Ctrl+Enter (editor)    | Start                         | Start                         |
| Ctrl+, (editor)        | Settings                      | Settings                      |
| Ctrl+? (editor)        | Keyboard Shortcuts dialog     | Keyboard Shortcuts dialog     |
| F10 (editor)           | Main menu                     | Main menu                     |
| Ctrl+Q (editor)        | Quit (closing the window keeps Citeline running) | Quit |
| Tray: left-click       | Show / hide                   | —                             |
| Tray: scroll           | Speed ±10 wpm                 | —                             |
| Ctrl+Alt+P (system-wide)     | Show / hide             | —                             |
| Ctrl+Alt+Space (system-wide) | Play / pause (slides down if hidden) | —              |
| Ctrl+Alt+Up / Down (system-wide) | Speed ±10 wpm       | —                             |
| Ctrl+Alt+Home (system-wide)  | Back to the start       | —                             |
| Ctrl+Alt+V (system-wide)     | Voice follow on / off   | —                             |

The editor's *Keyboard Shortcuts* dialog (main menu, or Ctrl+?) lists
these keys too.

The **system-wide** shortcuts work whichever app has focus (they act on the
drop-down, creating it if needed). They're registered with the desktop's
GlobalShortcuts portal (GNOME 48+, KDE Plasma), and set up from Settings:

1. *Settings → Behavior → System-wide shortcuts* says *Not set up yet*.
   Click **Set Up…**: your desktop shows the shortcuts for you to confirm,
   or to assign other keys.
2. Once confirmed, the row lists the keys your desktop bound, and **Change…**
   opens the desktop's own shortcut settings (portal version 2; older
   portals show the confirm dialog again).

Citeline never shows the desktop's dialog by itself at startup. It only
checks what's already bound, and re-binds keys you've confirmed before,
which the desktop accepts without asking again. If you cancel the dialog,
nothing changes until you click **Set Up…** again. Turning the switch off
releases the keys; turning it on in Settings sets them up.

**No portal?** The same controls are command-line flags that act on the
running Citeline, so you can bind them in *GNOME Settings → Keyboard →
View and Customize Shortcuts → Custom Shortcuts*:

| Command                       | Does                                   |
|-------------------------------|----------------------------------------|
| `citeline --toggle`       | Show / hide the prompter               |
| `citeline --play-pause`   | Play / pause (slides down if hidden)   |
| `citeline --faster`       | Speed +10 wpm                          |
| `citeline --slower`       | Speed −10 wpm                          |
| `citeline --restart`      | Back to the start                      |
| `citeline --toggle-voice` | Voice follow on / off                  |

If Citeline isn't running, these start it (opening the editor). In the
Flatpak, use `flatpak run io.github.brent_holden.Citeline --play-pause`.

The drop-down's controls (move handle, back to start, slower, play/pause,
faster, voice follow, sections — when the script has headings — and hide)
appear when the pointer is over it. The in-window control bar hides itself 3
seconds after scrolling starts and comes back when you move the mouse or pause.
Resuming mid-script doesn't repeat the countdown.

## Settings

<img src="data/screenshots/settings.png" alt="The Settings dialog: typography, prompter placement and behaviour switches" width="420">

Via *Settings* in the editor's main menu (☰ in the header bar, or Ctrl+,),
or the tray menu (saved in `~/.config/citeline/settings.ini`):

- Font family, size (16–200 pt), line spacing (0.8–3.0), text color
- Prompter: drop down from the top of the screen (default) or in the editor
  window; drop-down width, height and font size; which monitor it drops on
  (default: the one under the pointer) and its sideways offset; time left
  and pace on/off
- 3-second countdown on/off
- System-wide shortcuts on/off (default on), whether they're set up, and
  **Set Up…** / **Change…** (see [Keyboard and mouse](#keyboard-and-mouse))
- Default speed in words per minute (same value as the editor's Speed slider)
- Scrolling: fixed speed, while I talk, or follow my words (same as the
  editor's choice)
- Voice follow: on/off (a shortcut for *Follow my words*), language (35, searchable), speech model (recommended
  or an alternative; status, download, remove), microphone (system default
  or a specific input, with a live level test),
  spoken-word highlight colour
- Phone remote: on/off (off by default), the link(s) to open with a QR code
  and copy buttons, whether the firewall lets your network in (and the
  command that fixes it), *New link* (new secret token), port (default 8765)

## Troubleshooting

| Problem | Fix |
|---|---|
| No tray icon on GNOME | Install and enable the AppIndicator extension ([above](#requirements-on-gnome)). Citeline works without it: launch it again to bring back the editor, and quit from the editor's main menu. |
| The phone can't open the remote's link (it times out) | The firewall is blocking it: *Settings → Phone remote* shows the command that opens the port to your network ([Firewall](#firewall)). |
| Voice follow doesn't move | Check the mic meter in the prompter's top-right corner. If it's flat, pick your microphone in *Settings → Voice follow → Microphone* and use **Test**; if it moves but the text doesn't follow, check *Language*. `~/.cache/citeline/voice.log` says which mic and model were used. |
| The system-wide shortcuts do nothing | Set them up in *Settings → Behavior → System-wide shortcuts → Set Up…*; without the GlobalShortcuts portal, bind the [command-line flags](#keyboard-and-mouse) instead. |
| Every Flatpak fails to start with `bwrap: Can't find source path /run/user/…/doc/…` | The document portal stopped: `systemctl --user restart xdg-document-portal`. |
| Sharing the Citeline window (Google Meet, OBS window capture) shows only its top-left part at a fractional scale such as 125% | Citeline works around this GNOME window-cast bug by having GTK draw at a whole-number scale and letting GNOME scale it down. To keep GTK's sharper fractional drawing instead, start it with `CITELINE_FRACTIONAL_SCALING=1`. The drop-down mode runs on XWayland and isn't affected. |

## Development

```bash
sudo dnf install podman
scripts/test.sh -v          # any pytest arguments, e.g. tests/test_remote.py -k token
```

`scripts/test.sh` runs the suite in a rootless podman container, so it never
touches your desktop: the hundreds of windows the GTK tests open go to a
virtual display (Xvfb) inside the container, with a private D-Bus session,
no network, no access to your session's portals, microphone,
notifications or `/run/user/<uid>`, and the checkout mounted read-only. It
runs at low CPU and I/O priority on half the cores, so the computer stays
usable meanwhile. The image ([`scripts/Containerfile.test`](scripts/Containerfile.test):
Fedora 45 with the app's dependencies, sherpa-onnx and Xvfb) is built on first use and rebuilt when that
file changes. Plain `pytest` refuses to run inside a desktop session (set
`CITELINE_TESTS_ON_DESKTOP=1` to override).

`scripts/screenshots.sh` re-renders the pictures in
[`data/screenshots/`](data/screenshots/) (this README and the AppStream
metainfo) in the same container: the real editor, drop-down and dialogs, in
GNOME's dark style and Adwaita fonts, at 2x. Run it after changing the UI.

The core logic (`Script` and its Markdown conversion, `ScrollController`, `Countdown`, `SettingsStore`,
`PromptSession` — modes, countdown, time left and pace — drop-down placement, the speech-to-script matcher and model installer,
the phone remote's HTTP server and security checks, its QR encoder and
firewall check (route parsing, firewalld zones, policies and rich rules, the
fix commands; and against a fake firewalld on a private bus),
the document importers — on `.pptx`/`.docx`/`.odt`/`.odp` files built in the
test, and a PDF drawn with cairo, read with each installed Poppler backend)
is fully unit-tested headless; real speech recognition is tested on the
model's recorded sample clips (needs `sherpa-onnx` and the model under
`~/.cache/citeline/test-models/` or `$CITELINE_TEST_MODELS`, else
those tests skip), and voice follow is tested end to end on those recordings
(English, Chinese and Japanese): each clip is played through the
microphone's GStreamer pipeline into the real recogniser, and the test checks
that the followed position and scroll land just past the spoken words of a
longer script; the tray's D-Bus
protocol and the global shortcuts (against a fake GlobalShortcuts portal) are
tested on private buses (needs `dbus-daemon`); GTK-dependent tests skip automatically without a
display. The
App tests never hand off to a Citeline you're running (the CLI test
uses its own `CITELINE_APP_ID`). The
`PromptView` tests render real frames and check where the text lands —
padding, margins, scrolling, every flip mode, cue chips and headings — and
that spoken-word highlights land on the right words of Markdown scripts.

### Translating

The interface is translatable with gettext (domain `citeline`); no
translations ship yet. The template is [`po/citeline.pot`](po/citeline.pot).
To add a language (needs `gettext`: `sudo dnf install gettext`):

```bash
scripts/update-pot.sh                       # refresh the template from the code
cp po/citeline.pot po/de.po                 # your language code: de, fr, pt_BR…
echo de >> po/LINGUAS
# translate po/de.po (Poedit, GNOME Translation Editor, or a text editor), then check it:
msgfmt --check -o /dev/null po/de.po
```

Keep `{placeholders}` as they are (you may move them). Run
`scripts/update-pot.sh` again after strings change in the code: it also merges
the new strings into every `po/*.po`. The RPM, deb and Flatpak builds compile
each `po/<lang>.po` to `share/locale/<lang>/LC_MESSAGES/citeline.mo`, and
Citeline picks the language from your desktop (`LANGUAGE`/`LANG`). To try a
translation from a checkout, compile it into a folder and point
`CITELINE_LOCALEDIR` at it:

```bash
mkdir -p /tmp/locale/de/LC_MESSAGES && msgfmt -o /tmp/locale/de/LC_MESSAGES/citeline.mo po/de.po
CITELINE_LOCALEDIR=/tmp/locale LANGUAGE=de python3 -m citeline.main
```

For developers: wrap user-visible strings in `_()` (`from citeline.i18n import
_, ngettext, N_`), with named placeholders filled by `.format()` —
`_("{n} wpm").format(n=wpm)`, never pieces glued together — and `ngettext()`
for plurals. Constants defined at import time are marked with `N_()` and
translated where shown. Log messages, settings keys, D-Bus names and the phone
remote's web page stay in English. `tests/test_i18n.py` fails if
`po/citeline.pot` is out of date or a placeholder doesn't match its
`.format()` arguments. The `.desktop` file and AppStream metainfo aren't
translatable yet (that needs a build step merging translations into them).

### Packaging

One script per format in [`packaging/`](packaging/), output in `dist/`:

| Format  | Command                         | Needs                                          |
|---------|---------------------------------|------------------------------------------------|
| RPM     | `packaging/build-rpm.sh`        | `mock` (clean Fedora chroot; `--local` uses rpmbuild here) |
| deb     | `packaging/build-deb.sh`        | podman or docker (builds in `ubuntu:26.04`)    |
| Flatpak | `packaging/build-flatpak.sh`    | `flatpak-builder` (fetches GNOME 51 SDK)       |
| COPR SRPMs | `packaging/build-copr-srpms.sh` | `rpm-build curl` (citeline + python3-sherpa-onnx, into `dist/srpm/`; for a future COPR repository, see [docs/copr.md](docs/copr.md)) |

The RPM and deb builds run the test suite; every build works from the committed tree
(`git archive HEAD`), so commit first. Add `--install` to the Flatpak script
to install the bundle for your user.

`packaging/publish-flatpak-repo.sh` turns the Flatpak build into the signed
repository site (OSTree repo, `.flatpakrepo`, `.flatpakref`, and the landing
page `site/index.html` copied to `index.html`, in `dist/pages`) and, with
`--push`, force-pushes it to the `gh-pages` branch
that GitHub Pages serves. It signs with the dedicated key in
`~/.local/share/citeline-release/gnupg` (or `GNUPGHOME`), whose public half
is `packaging/flatpak/citeline-repo.gpg`. The repo is
regenerated from scratch for every release — a single commit per ref — which
updates fine (objects are content-addressed, so `flatpak update` only
downloads changed files) and avoids carrying history between Pages
deployments.

[`packaging/flathub/`](packaging/flathub/) holds the Flathub submission
manifest (built from a git tag instead of the checkout); see
[`docs/flathub-submission.md`](docs/flathub-submission.md).

### Releases

Releases are made locally; the GitHub Actions workflows in
[`.github/workflows/`](.github/workflows/) are kept for reference but
disabled. Run the suite with `scripts/test.sh` before releasing.

To release: bump `version` in `pyproject.toml` and `citeline/__init__.py`,
`Version` and `%changelog` in `packaging/citeline.spec`, the `<release>` in
the metainfo, the version in the README's install commands (and review the
rest of the README), and `tag`/`commit` in the Flathub manifest once the tag
exists. Commit and push main, write the release notes, then:

```bash
packaging/release.sh notes.md
```

It builds the RPM, deb and Flatpak at idle priority, tags the version,
creates the GitHub release with the packages and `SHA256SUMS`, and publishes
the Flatpak repository to Pages.

## Roadmap

- **Flathub**: the manifest is ready ([docs/flathub-submission.md](docs/flathub-submission.md))
- **Fedora COPR** with sherpa-onnx packaged, so voice follow needs no pip
  ([docs/copr.md](docs/copr.md))
- **Translations**: the interface is ready to translate ([Translating](#translating)); none ship yet
- **Native Wayland drop-down** (layer shell on KDE and wlroots compositors)
  before GTK drops X11 — see [docs/wayland.md](docs/wayland.md)
- Multi-page scripts

Design notes from the start of the project are in
[`docs/superpowers/`](docs/superpowers/).

## Credits

Inspired by [Textream](https://github.com/f/textream) (MIT). This is an
independent GTK4/Adwaita implementation, not a port. MIT licensed — see
[LICENSE](LICENSE).
