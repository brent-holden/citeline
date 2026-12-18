# The drop-down after XWayland

The drop-down prompter needs two things a normal Wayland window can't get:
it has to be **placed** (top centre, partly off-screen while it slides) and
**kept above** other windows. On GNOME, Citeline gets both by running on
GTK's X11 backend through XWayland as a `_NET_WM_WINDOW_TYPE_DOCK` window
that it moves itself with libX11 (`citeline/overlay.py`,
`citeline/placement.py`).

That has a shelf life:

- GTK 4.18 deprecated the entire GdkX11 API. In GTK 4.24's
  `GdkX11-4.0.gir`, all 58 functions and methods are marked deprecated
  (verified). Citeline now uses only one of them,
  `GdkX11.X11Surface.get_xid`, which has no replacement. Its warning is
  silenced in `x11_xid()` and nowhere else. The work area (the space below
  the top bar) is read straight from the root window with libX11:
  `_GTK_WORKAREAS_D<desktop>` (one rectangle per monitor, published by
  Mutter and read by GTK's own `get_workarea`) or, if that's missing, EWMH
  `_NET_WORKAREA`. The result is clipped to the chosen monitor. On this
  machine (GNOME 51), Mutter publishes both properties (verified with
  `xprop -root`).
- GTK 5 is expected to drop the X11 backend (belief: this is GTK's stated
  direction, but GTK 5 has no release date). GTK 4 will keep working for
  years after that, so the realistic trigger is Citeline moving to GTK 5,
  or a distribution dropping XWayland or GTK 4's X11 backend.
- GNOME has removed its X11 *session*, but XWayland for X11 clients remains
  (belief, based on GNOME 50 release plans; I haven't checked whether Mutter
  still honours DOCK positioning in every future release).

## Options

### 1. Layer shell (`zwlr_layer_shell_v1`) through gtk4-layer-shell

The protocol built for panels and overlays: anchor to the top edge, choose
the `TOP` or `OVERLAY` layer, set a top margin. The compositor keeps the
window above normal windows. This is exactly the drop-down's behaviour.

- **Compositors.** The gtk4-layer-shell README lists wlroots-based
  compositors (Sway, Hyprland, river and others), Smithay-based ones
  (COSMIC), Mir-based ones and KDE Plasma on Wayland. It explicitly lists
  GNOME on Wayland as unsupported (verified in the README shipped with
  1.3.0). Mutter has no layer-shell implementation, and GNOME has
  repeatedly declined to add one (belief).
- **Fedora.** Packaged in the main `fedora` repository as
  `gtk4-layer-shell` 1.3.0-3.fc45 (verified with `dnf info`). It ships
  `Gtk4LayerShell-1.0.typelib` and `libgtk4-layer-shell.so.0` and depends
  only on glib, GTK 4 and libwayland-client. The unversioned `.so` is not
  in that package, so code must load `libgtk4-layer-shell.so.0`. The RPM
  could add it as a weak dependency (`Recommends:`), and the deb could
  recommend `gir1.2-gtk4layershell-1.0` (that Debian/Ubuntu package name is
  a belief, not checked).
- **Flatpak.** Not in the `org.gnome.Platform//51` runtime (verified on the
  locally installed runtime). It can be bundled as a small meson module in
  the manifest: `wayland-protocols`, its build dependency, is in
  `org.gnome.Sdk//51` (verified). I believe some Flathub apps already do
  this, but I haven't checked which.
- **Catch for Python.** The library works by shimming libwayland-client,
  so it must be loaded **before** libwayland. GObject introspection loads
  libwayland as soon as Gtk is imported. Its docs (`linking.md` and
  `examples/simple-example.py`, read upstream) say to call
  `ctypes.CDLL("libgtk4-layer-shell.so")` before any `gi` import, or to use
  `LD_PRELOAD`.
- **Animation.** No absolute coordinates. Slide by animating the top
  margin from `-height` to `0` (negative margins are allowed by the
  protocol; how each compositor clips them is untested). The sideways
  offset is covered in the sketch at the end.

### 2. A GNOME Shell extension

An extension runs inside Mutter and can do what apps can't: find
Citeline's window (by app ID or title), then `make_above()`, `stick()` and
`move_frame()` it. It could even animate it with Clutter. Citeline would
run as a native Wayland client and tell the extension where to put the
panel over D-Bus.

- **Pros.** Native Wayland on GNOME, the desktop Citeline targets, with
  the same behaviour as today.
- **Cons.** A second codebase in GJS. Extensions must declare every
  supported Shell version and tend to break on major GNOME releases, so it
  needs a release every six months. Users must install and enable it
  separately: a Flatpak can't install one. The RPM could ship it under
  `/usr/share/gnome-shell/extensions`, but enabling it is still a manual
  step, and extensions.gnome.org review takes time. Citeline already asks
  GNOME users to install the AppIndicator extension, so there's precedent.
- Verified: nothing; this is from knowledge of the Mutter/Shell API
  (`Meta.Window.make_above`, `move_frame`, `stick`).

### 3. The existing in-window mode (universal fallback)

*In the editor window* already runs natively on Wayland everywhere, with
no positioning. It stays the default whenever neither of the above is
available. Today, if the X11 path breaks, the drop-down degrades to an
ordinary unplaced window (`Placement.setup()` returns False and
`dropdown.py` just presents it). Switching to in-window mode in Settings
is the supported workaround. Users can pin
it with GNOME's own window menu (Alt+Space, then *Always on Top*), which
works for Wayland clients. That covers keep-above, not the drop-down's
placement or slide.

### Other things considered

- **xdg-toplevel-drag** (wayland-protocols staging). Lets the compositor
  move a toplevel along with a drag-and-drop (detachable tabs). It
  doesn't let a client place a window or keep it above, and GTK has no
  public API for it. Not useful here.
- **xdg-session-management / window position protocols.** Session
  management restores a window's previous placement. It isn't arbitrary
  positioning, and GTK support is not there yet (belief). Proposals for
  client-side positioning (e.g. "ext-zones") are not merged, and GNOME has
  been sceptical. Don't plan around them.
- **Other teleprompters.** Textream is macOS-only (its notch overlay uses
  AppKit). I'm not aware of a Linux build. Qt teleprompters such as QPrompt
  run as ordinary windows on Wayland, and Qt can do layer shell through
  layer-shell-qt on KDE. That's a belief, not checked. Nobody seems to have
  a GNOME-on-Wayland solution beyond XWayland or an extension.
- **Fullscreen transparent overlay** (a fullscreen window with an
  input-shaped hole). Fullscreen windows lose keep-above as soon as the
  user focuses another app, and they cover the top bar. Rejected.

## Recommendation (in order)

1. **Keep XWayland** as long as it works. It's the only thing that does the
   job on GNOME today, and the deprecated surface is now down to one call
   (`get_xid`). Watch for: GTK 5 porting, `DeprecationWarning`s other than
   `get_xid` in the test output, and the drop-down not moving on a new
   GNOME release.
2. **Add layer shell next**, on KDE Plasma, Sway, Hyprland and COSMIC. It
   needs the least new code, is packaged in Fedora, and can be bundled in
   the Flatpak. It also removes the XWayland dependency on those desktops
   now.
3. **Fall back to in-window mode** everywhere else, as today. This is
   already done; just keep it first-class.
4. **A GNOME Shell extension**, only when GNOME-on-Wayland users can no
   longer use XWayland. It's the only native route on GNOME, but it has the
   highest maintenance cost.

## Sketch: automatic layer-shell choice (not implemented)

Not implemented yet, because it isn't small:

1. **Decide before GTK loads** (`main.py`, next to `want_x11_backend`). On a
   Wayland session with display mode `dropdown`, check that
   `Gtk4LayerShell-1.0` is installed (`gi.require_version` raising
   `ValueError` means it isn't). Then probe whether the compositor
   advertises `zwlr_layer_shell_v1`. `Gtk4LayerShell.is_supported()` needs
   a live GDK display, but the X11/Wayland choice must already be made by
   then. So either probe the registry with a few lines of ctypes against
   libwayland-client, or guess from `XDG_CURRENT_DESKTOP` (`GNOME` means
   no), check `is_supported()` once Gtk is up, and fall back to in-window
   mode for that run.
2. If layer shell is chosen: `ctypes.CDLL("libgtk4-layer-shell.so.0")` must
   run before anything imports Gtk, and `GDK_BACKEND` stays unset.
3. A `LayerPlacement` with the same interface as `Placement`. `setup()`
   calls `init_for_window`, `set_layer(TOP)`, anchors only `TOP`,
   `set_keyboard_mode(ON_DEMAND)` and `set_monitor(chosen monitor)`. The
   slide animates `set_margin(TOP, ...)`. The sideways offset is the hard
   part: with only `TOP` anchored, compositors centre the surface
   horizontally, and the offset needs anchoring `LEFT` plus a left margin
   computed from the monitor width. The work area comes from the
   compositor's exclusive zones (margins are relative to the usable area by
   default), so there's no work-area code at all.
4. `dropdown.py` chooses the placement class. Tests need fakes for
   `Gtk4LayerShell`. The container image can't exercise a real layer-shell
   compositor without adding, for example, a headless Sway.

The detection and preload ordering are fiddly. The placement rewrite
touches the animation, multi-monitor and offset code. And it can't be
tested end to end here. That's why it's documented rather than shipped.
