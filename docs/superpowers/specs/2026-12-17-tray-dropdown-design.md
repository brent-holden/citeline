# Teleprompter — Tray + Drop-down (v0.2) — Design

Date: 2026-12-17
Status: Requested by Brent ("lives in my system tray… drops down from the top
of the screen near the middle, just like Textream")

## Intent

Match Textream's main mode: the app sits in the tray (macOS: menu bar) and the
prompter appears as a panel hanging from the top-centre of the screen, above
whatever you're recording, instead of a normal window.

## Behaviour

- **Tray icon** (StatusNotifierItem): left-click toggles the drop-down (opens
  the editor if nothing is loaded yet); vertical scroll = ±10 wpm; right-click
  menu: Show/Hide Prompter, Play/Pause (labels track state), Edit Script…,
  Open Script…, Settings…, Quit. Closing the editor keeps the app in the tray.
- **Drop-down**: 720×220 (logical px, configurable) dark panel, rounded bottom
  corners, centred on the monitor under the pointer, top edge flush with the
  bottom of the top bar; slides down/up over 220 ms (ease-out cubic). Hover
  reveals controls; Space / Up / Down / Esc while focused. Hiding pauses.
- **Editor**: Start (or opening a file / CLI path) loads the script into the
  drop-down and starts it, with the countdown at the start of a script only.
- **Settings → Prompter**: display mode (drop-down | in the editor window — the
  v0.1 behaviour, kept for fullscreen recording), drop-down size and font size.

## Key constraint: GNOME on Wayland

Mutter doesn't let Wayland clients position windows or stay on top, and doesn't
implement wlr-layer-shell. Measured on Brent's machine (GNOME 51.2, 2× scale):

| Approach | Result |
|---|---|
| X11 (XWayland) window, `_NET_WM_WINDOW_TYPE_DOCK` | placed exactly where asked, incl. partly off-screen (enables the slide); stays above; takes keyboard focus |
| X11 window, `_NET_WM_WINDOW_TYPE_UTILITY` | pushed below the top bar, off-screen positions refused |

So in drop-down mode on a Wayland session `main()` sets `GDK_BACKEND=x11`
before GTK loads (an explicit `GDK_BACKEND` wins). libX11 is used through
ctypes: no new Python dependency. Units: GDK reports logical px, X11 wants
device px — `drop_position()` converts (verified live: a 720×220 panel on a
3072-logical-wide 2× monitor lands at (2352, 56)). GTK 4 can't query the
global pointer, so `XQueryPointer` picks the monitor.

Tray: GNOME needs the AppIndicator extension (recommended by the packages).
libappindicator is GTK 3-only, so the SNI + com.canonical.dbusmenu protocols
are implemented directly with Gio. Re-registers when the watcher restarts.

## Risks / later

- GTK marks its X11 backend deprecated (removal planned for GTK 5). If that
  lands, options are a GNOME Shell extension that positions the window, or
  layer-shell where supported (KDE, Sway, Hyprland, COSMIC).
- Global shortcuts (play/pause while another app is focused) via the
  GlobalShortcuts portal; voice tracking from the v0.1 roadmap.
