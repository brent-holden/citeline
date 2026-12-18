%global app_id io.github.brent_holden.Citeline

Name:           citeline
Version:        0.7.1
Release:        1%{?dist}
Summary:        Scroll a script at your reading speed

License:        MIT
URL:            https://github.com/brent-holden/citeline
Source0:        %{name}-%{version}.tar.gz

BuildArch:       noarch

BuildRequires:  python3-devel
BuildRequires:  python3-gobject
BuildRequires:  gtk4
BuildRequires:  libadwaita
BuildRequires:  gobject-introspection
BuildRequires:  python3-pytest
# the tray's D-Bus tests run on a private bus
BuildRequires:  dbus-daemon
BuildRequires:  desktop-file-utils
# PDF import tests (both backends; the test builds its PDF with cairo)
BuildRequires:  poppler-glib
BuildRequires:  poppler-utils
BuildRequires:  python3-cairo
BuildRequires:  libappstream-glib
# msgfmt: compiles po/*.po (none yet) to .mo; xgettext: the POT freshness test
BuildRequires:  gettext

Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
# cairo-1.0.typelib, which the Gtk bindings import; only a weak dep otherwise
Requires:       gobject-introspection
# The drop-down is placed through XWayland on GNOME Wayland
Requires:       libX11
# Shows the tray icon on GNOME (KDE has tray support built in)
Recommends:     gnome-shell-extension-appindicator
# Voice follow: the recogniser (sherpa-onnx) isn't in Fedora; the COPR
# project brent-holden/citeline ships it (x86_64 only, so this stays
# a weak dep and the package stays noarch). Otherwise pip; see README.
Recommends:     python3-sherpa-onnx
# Microphone capture via GStreamer
Recommends:     gstreamer1-plugins-base
Recommends:     gstreamer1-plugins-good
Recommends:     pipewire-pulseaudio
# Opening PDFs as scripts (Poppler bindings; pdftotext is the fallback)
Recommends:     poppler-glib

%description
A teleprompter for recording videos and presenting, inspired by Textream
for macOS. Paste or open a script, then read it while it scrolls at a
steady words-per-minute rate you can adjust on the fly with the slider or
the arrow keys. Includes fullscreen mode, a 3-second countdown,
click-to-jump within the script, and horizontal/vertical flip for
beam-splitter mirror rigs.

%prep
%autosetup -n %{name}-%{version}

%build
# Pure Python; nothing to compile.

%install
install -d %{buildroot}%{python3_sitelib}
cp -a citeline %{buildroot}%{python3_sitelib}/
install -Dpm0755 packaging/citeline.sh %{buildroot}%{_bindir}/citeline
install -Dpm0644 data/%{app_id}.desktop %{buildroot}%{_datadir}/applications/%{app_id}.desktop
install -Dpm0644 data/%{app_id}.metainfo.xml %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
install -Dpm0644 data/%{app_id}.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
install -Dpm0644 data/icons/hicolor/symbolic/apps/%{app_id}-symbolic.svg %{buildroot}%{_datadir}/icons/hicolor/symbolic/apps/%{app_id}-symbolic.svg
# Interface translations: po/<lang>.po -> <lang>/LC_MESSAGES/citeline.mo (none yet)
for po in po/*.po; do
    [ -e "$po" ] || continue
    lang=$(basename "$po" .po)
    install -d %{buildroot}%{_datadir}/locale/$lang/LC_MESSAGES
    msgfmt --check -o %{buildroot}%{_datadir}/locale/$lang/LC_MESSAGES/%{name}.mo "$po"
done
# The file list: the command, plus the translations once there are any
# (%files -f can't be given an empty file, and there are none yet).
echo "%{_bindir}/citeline" > %{name}.files
if ls %{buildroot}%{_datadir}/locale/*/LC_MESSAGES/%{name}.mo >/dev/null 2>&1; then
%find_lang %{name}
    cat %{name}.lang >> %{name}.files
fi

%check
# Core logic runs headless; GTK-dependent tests skip without a display
# (CI runs them under Xvfb).
%{python3} -m pytest -v
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
appstream-util validate-relax --nonet %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml

%files -f %{name}.files
%license LICENSE
%doc README.md
%{python3_sitelib}/citeline/
%{_datadir}/applications/%{app_id}.desktop
%{_metainfodir}/%{app_id}.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
%{_datadir}/icons/hicolor/symbolic/apps/%{app_id}-symbolic.svg

%changelog
* Fri Dec 18 2026 Brent Holden - 0.7.1-1
- The tray is optional: closing the editor keeps Citeline running (drop-down,
  shortcuts, phone remote); launch it again for the editor, Quit (Ctrl+Q) from
  its main menu

* Fri Dec 18 2026 Brent Holden - 0.7.0-1
- Renamed from Teleprompter to Citeline (app ID io.github.brent_holden.Citeline,
  command citeline); settings, scripts and speech models move over on first start
- Editor main menu (Settings, Keyboard Shortcuts, About) and a Keyboard
  Shortcuts window (Ctrl+?)
- Phone remote: firewall check, with the command that opens the port to the
  local network only
- System-wide shortcuts are set up from Settings instead of at every start
- About window; Settings uses standard switch rows
- Interface ready for translation (gettext; po/citeline.pot)
- Countdown follows the clock; window casts at fractional scales show the
  whole window

* Fri Dec 18 2026 Brent Holden - 0.5.1-1
- Fix the missing tray icon in the Flatpak when another sandboxed app has one
- Starts in the tray, and at login (Settings → Start at login)
- The phone remote refuses deeply nested JSON instead of crashing

* Thu Dec 17 2026 Brent Holden - 0.5.0-1
- Three scroll modes: fixed speed, only while you talk, or follow your words
- Time left and speaking pace in the prompter
- Move the drop-down sideways under your camera; choose its monitor
- Voice follow in the in-window/fullscreen prompter too
- The script's rare words are boosted as recognition hotwords
- Markdown scripts: bold, italic, headings, bullets, [cue] chips, sections
  with PageUp/PageDown
- Open PowerPoint/Impress speaker notes, Word/Writer documents and PDFs
- System-wide shortcuts (GlobalShortcuts portal) and CLI control
- Phone remote / Director mode (off by default, token-protected, LAN)
- Editor autosave and recent scripts
- Microphone: system default by default; every input listed
- Fixes: fullscreen, CJK scroll speed, stray "[" hiding text, safer importers

* Thu Dec 17 2026 Brent Holden - 0.4.1-1
- Voice follow is one click: a Follow my voice toggle next to Start
- Automatic microphone (new default): skips S/PDIF/HDMI inputs, and while
  listening switches to whichever mic actually hears you
- Live mic meter in the drop-down; warnings when nothing is heard or the
  words don't match the script (wrong language)

* Thu Dec 17 2026 Brent Holden - 0.4.0-1
- Voice follow in 35 languages: choose the language and speech model in
  Settings (dedicated models for de/fr/es/ru/zh/ko/ja, mixed zh+en, and a
  multilingual model for the rest); download and remove models there
- Chinese, Japanese and Thai scripts are matched character by character

* Thu Dec 17 2026 Brent Holden - 0.3.0-1
- Voice follow (English only): the drop-down listens to the microphone,
  highlights words as they're said and scrolls to keep up; offline
  recognition with sherpa-onnx, model downloaded on first use
- Choose the microphone in Settings (system default or a specific input),
  with a live input-level test
- Speed slider in the editor, synced live with the prompter

* Thu Dec 17 2026 Brent Holden - 0.2.0-1
- Lives in the system tray: left-click shows/hides the prompter, scroll
  changes speed, right-click menu (Show/Hide, Play/Pause, Edit Script,
  Open Script, Settings, Quit)
- The prompter drops down from the top of the screen, centred under the
  top bar and above other windows, like Textream; Esc slides it away
- Settings: display mode (drop-down or in the window), drop-down size and
  font size

* Thu Dec 17 2026 Brent Holden - 0.1.0-1
- Initial package: adjustable-speed auto-scroll, editor, fullscreen,
  countdown, flip for mirror rigs, persistent settings
