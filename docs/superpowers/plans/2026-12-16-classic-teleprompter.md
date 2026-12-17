# Classic Teleprompter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A GTK4/Adwaita teleprompter app for Fedora that auto-scrolls a script at an adjustable words-per-minute rate, with fullscreen, flip-for-mirror-rig, countdown, and persistent settings.

**Architecture:** Pure-Python core (`Script`, `ScrollController`, `Countdown`, `SettingsStore`) that is fully unit-testable headless; a thin GTK layer (`PromptView` custom widget, `MainWindow`, `Application`) that adapts the core to the screen. Scrolling is a pixel offset driven by the GTK frame clock; flip is a snapshot transform.

**Tech Stack:** Python 3.9+, PyGObject, GTK 4.10+, libadwaita 1.4+, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-linux-teleprompter-classic-design.md`

## Global Constraints

- Runtime deps are only PyGObject, GTK4, libadwaita — no pip-only GUI toolkits.
- Runs on Fedora (`python3-gobject`, `gtk4`, `libadwaita` packages) and on macOS for dev (`brew install pygobject gtk4 libadwaita`).
- Tests that need a display auto-skip when `Gtk.init_check()` is False; all core-logic tests run headless.
- Speed is expressed in words/minute, clamped to the range 20–400 wpm.
- Dark background, large readable text; Adwaita styling via `Adw.Application`/`Adw.ApplicationWindow`.
- Commit after every green task; messages end with `Co-Authored-By: Claude Code <noreply@anthropic.com>`.

## Review Focus

Likely failure modes the task tests don't all exercise — each has a pinning test in the owning task:

1. **Empty/whitespace-only script** must not divide by zero in the px/sec mapping — `test_empty_script_speed` (Task 2).
2. **Non-UTF-8 or unreadable file** must raise a clear error, not crash the app — `test_from_file_invalid_utf8` (Task 1).
3. **Speed change mid-scroll keeps position** (position preserved as fraction, no jump) — `test_set_total_height_preserves_fraction` and `test_set_speed_keeps_position` (Task 2).
4. **Click-to-jump while paused, then resume** continues from the new position — `test_jump_then_tick` (Task 2).
5. **Corrupt/partial settings file** falls back to defaults instead of crashing — `test_corrupt_file_uses_defaults` (Task 4).

---

### Task 1: Project scaffold + `Script` loader

**Files:**
- Create: `pyproject.toml`, `teleprompter/__init__.py`, `teleprompter/main.py`, `teleprompter/script.py`
- Create: `tests/__init__.py` (empty), `tests/test_script.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `Script(text: str, name: str = "Untitled")` with `.text`, `.name`, `.word_count: int` (whitespace-separated tokens), and `Script.from_file(path: str) -> Script` (UTF-8; raises `ScriptError` with the path and reason on unreadable/non-UTF-8 files); console entry point `teleprompter = "teleprompter.main:main"` in pyproject.

- [ ] **Step 1: Write the failing tests in `tests/test_script.py`**

```python
import pytest
from teleprompter.script import Script, ScriptError

def test_word_count():
    assert Script("hello world  again").word_count == 3

def test_empty_script_has_zero_words():
    assert Script("").word_count == 0
    assert Script("   \n\t ").word_count == 0

def test_from_file_reads_utf8(tmp_path):
    f = tmp_path / "script.md"
    f.write_text("# Title\nSome words here", encoding="utf-8")
    s = Script.from_file(str(f))
    assert s.name == "script.md"
    assert s.text == "# Title\nSome words here"

def test_from_file_missing_raises(tmp_path):
    with pytest.raises(ScriptError) as e:
        Script.from_file(str(tmp_path / "nope.txt"))
    assert "nope.txt" in str(e.value)

def test_from_file_invalid_utf8(tmp_path):
    f = tmp_path / "bad.txt"
    f.write_bytes(b"\xff\xfe\x00d")
    with pytest.raises(ScriptError):
        Script.from_file(str(f))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_script.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'teleprompter'`

- [ ] **Step 3: Implement**

`pyproject.toml`: setuptools backend, project name `teleprompter`, `[project.scripts] teleprompter = "teleprompter.main:main"`, pytest in dev deps. `teleprompter/main.py`: `def main() -> int: return 0  # Application wired in Task 6` so the entry point imports cleanly. `teleprompter/script.py`: implement `Script`/`ScriptError` per Interfaces; catch `OSError` and `UnicodeDecodeError` in `from_file` and re-raise as `ScriptError(f"{path}: {reason}")`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_script.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml teleprompter tests
git commit -m "feat: project scaffold and Script loader"
```

### Task 2: `ScrollController` — speed mapping and scroll state machine

**Files:**
- Create: `teleprompter/scroll_controller.py`
- Test: `tests/test_scroll_controller.py`

**Interfaces:**
- Consumes: nothing (word_count comes from `Script`).
- Produces:

```python
class ScrollController:
    def __init__(self, total_height_px: float = 0.0, word_count: int = 0, wpm: float = 140.0) -> None
    pixels_per_second: float          # read-only property
    position_px: float                # read-only; pixels scrolled from top
    progress_fraction: float          # 0.0..1.0 of total_height_px
    is_playing: bool
    def set_speed(self, wpm: float) -> None          # clamps to 20..400
    def set_total_height(self, px: float) -> None     # keeps progress_fraction stable
    def set_word_count(self, n: int) -> None
    def tick(self, dt_seconds: float) -> None         # advances only when playing; clamps at end
    def play(self) -> None / def pause(self) -> None / def toggle(self) -> None
    def jump_to_fraction(self, fraction: float) -> None  # clamps 0..1
```

- [ ] **Step 1: Write the failing tests in `tests/test_scroll_controller.py`**

```python
import pytest
from teleprompter.scroll_controller import ScrollController

def test_speed_mapping():
    # 120 words, 6000 px tall, 120 wpm -> 1 hour... no: 120 wpm = 2 words/s,
    # 120 words / 2 = 60 s duration -> 6000/60 = 100 px/s
    c = ScrollController(total_height_px=6000, word_count=120, wpm=120)
    assert c.pixels_per_second == pytest.approx(100.0)

def test_empty_script_speed():
    c = ScrollController(total_height_px=6000, word_count=0, wpm=120)
    assert c.pixels_per_second == 0.0
    c.tick(5.0)  # must not raise
    assert c.position_px == 0.0

def test_tick_advances_only_when_playing():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.tick(1.0)
    assert c.position_px == 0.0
    c.play(); c.tick(2.0)
    assert c.position_px == pytest.approx(2.0 * c.pixels_per_second)

def test_tick_clamps_at_end():
    c = ScrollController(total_height_px=100, word_count=10, wpm=1000)
    c.play(); c.tick(999.0)
    assert c.position_px == 100.0
    assert c.progress_fraction == 1.0

def test_speed_clamped():
    c = ScrollController(wpm=99999)
    assert c.wpm == 400          # clamped in __init__
    c.set_speed(5)
    assert c.wpm == 20           # clamped in set_speed
```
Also add:

```python
def test_set_speed_keeps_position():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.play(); c.tick(1.0); c.pause()
    before = c.position_px
    c.set_speed(300)
    assert c.position_px == before

def test_set_total_height_preserves_fraction():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.jump_to_fraction(0.5)
    c.set_total_height(4000)
    assert c.progress_fraction == pytest.approx(0.5)

def test_jump_then_tick():
    c = ScrollController(total_height_px=1000, word_count=100, wpm=100)
    c.jump_to_fraction(0.9); c.pause()
    c.play(); c.tick(1.0)
    assert c.position_px > 900.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_scroll_controller.py -v`
Expected: FAIL — module not found

- [ ] **Step 3: Implement `teleprompter/scroll_controller.py`**

Speed formula: `pixels_per_second = total_height_px * wpm / (60 * word_count)` (0.0 when `word_count` or `total_height_px` is 0). `tick` advances `position_px += pixels_per_second * dt` clamped to `[0, total_height_px]`. `set_total_height` re-maps `position_px = fraction * new_total`. `jump_to_fraction` clamps input to `[0, 1]`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_scroll_controller.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add teleprompter/scroll_controller.py tests/test_scroll_controller.py
git commit -m "feat: ScrollController speed mapping and scroll state"
```

### Task 3: `Countdown` timer

**Files:**
- Create: `teleprompter/countdown.py`
- Test: `tests/test_countdown.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `Countdown(seconds: float = 3.0)` with `start() -> None`, `tick(dt: float) -> float | None` (returns remaining seconds, `None` once finished; ticking before `start()` returns the full duration), `is_active: bool`.

- [ ] **Step 1: Write the failing tests**

```python
from teleprompter.countdown import Countdown

def test_counts_down():
    c = Countdown(3.0); c.start()
    assert c.tick(1.0) == pytest.approx(2.0)
    assert c.tick(2.0) is None
    assert not c.is_active

def test_not_started_returns_full():
    c = Countdown(3.0)
    assert c.tick(0.5) == pytest.approx(3.0)

def test_finished_stays_finished():
    c = Countdown(1.0); c.start(); c.tick(5.0)
    assert c.tick(1.0) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_countdown.py -v`
Expected: FAIL — module not found

- [ ] **Step 3: Implement** — remaining starts at `seconds`; each `tick` while active subtracts `dt` and returns `max(0, remaining)` or `None` when it crosses zero (then marks inactive).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_countdown.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add teleprompter/countdown.py tests/test_countdown.py
git commit -m "feat: countdown timer"
```

### Task 4: `SettingsStore` — persistent settings

**Files:**
- Create: `teleprompter/settings.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Consumes: nothing (uses `GLib.KeyFile`).
- Produces: `SettingsStore(path: str | None = None)` (default path: `$XDG_CONFIG_HOME/teleprompter/settings.ini`, falling back to `~/.config/teleprompter/settings.ini`; create parent dirs on save). Keys and defaults:

```python
DEFAULTS = {
    "font_family": "Sans",
    "font_size": 48,
    "line_spacing": 1.4,
    "text_color": "#ffffff",
    "flip_horizontal": False,
    "flip_vertical": False,
    "countdown_enabled": True,
    "default_wpm": 140,
}
```
Methods: `get(key) -> value` (returns default when missing/corrupt), `set(key, value)`, `save() -> None`.

- [ ] **Step 1: Write the failing tests**

```python
from teleprompter.settings import SettingsStore

def test_defaults(tmp_path):
    s = SettingsStore(path=str(tmp_path / "s.ini"))
    assert s.get("font_size") == 48
    assert s.get("flip_horizontal") is False

def test_roundtrip(tmp_path):
    p = str(tmp_path / "s.ini")
    s = SettingsStore(path=p)
    s.set("font_size", 72); s.set("flip_vertical", True); s.save()
    s2 = SettingsStore(path=p)
    assert s2.get("font_size") == 72
    assert s2.get("flip_vertical") is True

def test_corrupt_file_uses_defaults(tmp_path):
    p = tmp_path / "s.ini"
    p.write_text("!!!not ini at all[\n\x00garbage", encoding="utf-8")
    s = SettingsStore(path=p)
    assert s.get("default_wpm") == 140
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_settings.py -v`
Expected: FAIL — module not found

- [ ] **Step 3: Implement** — `GLib.KeyFile` with `load_from_file(..., KEEP_COMMENTS)` wrapped in try/except `GLib.Error`; booleans via `get_boolean`/`set_boolean`, ints via `get_integer`, everything else strings; unknown keys raise `KeyError`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_settings.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add teleprompter/settings.py tests/test_settings.py
git commit -m "feat: settings persistence"
```

### Task 5: `PromptView` custom widget

**Files:**
- Create: `teleprompter/prompt_view.py`
- Test: `tests/test_prompt_view.py` (display-gated)

**Interfaces:**
- Consumes: `Script`, `ScrollController` (position_px, jump_to_fraction, progress_fraction).
- Produces: `PromptView(Gtk.Widget)` with constructor `PromptView(script: Script, controller: ScrollController, font_family: str, font_size: int, line_spacing: float, flip_horizontal: bool, flip_vertical: bool)`; public attributes `flip_horizontal: bool`, `flip_vertical: bool` (kept in sync by `apply_flip`); method `apply_typography(font_family, font_size, line_spacing) -> None` (re-layouts, updates `controller.set_total_height`), `apply_flip(flip_horizontal, flip_vertical) -> None`; helper `fraction_from_y(y: float) -> float`; signal `"jump-requested"(fraction: float)` emitted on click; draws the script offset by `-controller.position_px`, vertically centered padding of 25% viewport height at top and bottom.

- [ ] **Step 1: Write the display-gated smoke tests in `tests/test_prompt_view.py`**

```python
import pytest
gi = pytest.importorskip("gi")
from gi.repository import Gtk
if not Gtk.init_check()[0]:
    pytest.skip("no display", allow_module_level=True)

from teleprompter.script import Script
from teleprompter.scroll_controller import ScrollController
from teleprompter.prompt_view import PromptView

def make_view():
    ctrl = ScrollController(total_height_px=0, word_count=4, wpm=100)
    return PromptView(Script("one two three four"), ctrl,
                      "Sans", 48, 1.4, False, False), ctrl

def test_measures_nonzero():
    view, _ = make_view()
    view.measure(Gtk.Orientation.VERTICAL, 800)
    assert view.get_height() > 0

def test_apply_typography_updates_controller():
    view, ctrl = make_view()
    view.measure(Gtk.Orientation.VERTICAL, 800)
    h1 = ctrl.pixels_per_second  # total_height set via controller
    view.apply_typography("Sans", 96, 1.4)
    view.measure(Gtk.Orientation.VERTICAL, 800)
    assert view.get_height() > 0

def test_click_emits_jump():
    view, ctrl = make_view()
    seen = []
    view.connect("jump-requested", lambda v, f: seen.append(f))
    # simulate via the widget's fraction-from-y helper, verified next step
    assert view.fraction_from_y(0.0) == pytest.approx(0.0)
```
(Pin `fraction_from_y(y: float) -> float` as a public helper that maps a widget-local y to a script fraction; the click controller uses it. Add an assert that `fraction_from_y` at the widget's own height returns a value ≥ 0.99.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_prompt_view.py -v`
Expected: FAIL — module not found; if instead everything SKIPs, verify GTK is installed (`brew list gtk4 libadwaita pygobject`) before continuing.

- [ ] **Step 3: Implement `teleprompter/prompt_view.py`**

`do_measure`: build a `Pango.Layout` (width = allocated width, `line_spacing` as `line-spacing` property), report its height plus 2×25%-viewport padding. `do_snapshot`: `snapshot.translate(...)`, apply `snapshot.scale(-1, 1)` / `scale(1, -1)` when flips are on (with corresponding translate so text stays in view), then `snapshot.append_layout(layout, color)` offset by `-position_px`. `do_unroot`/`do_measure` keep the layout cached; rebuild on `apply_typography`. Click gesture: `Gtk.GestureClick`, handler emits `"jump-requested"` with `fraction_from_y(y)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_prompt_view.py -v`
Expected: PASS (or SKIP on headless machines)

- [ ] **Step 5: Commit**

```bash
git add teleprompter/prompt_view.py tests/test_prompt_view.py
git commit -m "feat: PromptView rendering widget"
```

### Task 6: `Application` + `MainWindow` with controls

**Files:**
- Create: `teleprompter/application.py`, `teleprompter/window.py`
- Modify: `teleprompter/main.py`
- Test: `tests/test_window.py` (display-gated)

**Interfaces:**
- Consumes: `Script`, `ScrollController`, `Countdown`, `SettingsStore`, `PromptView`.
- Produces: `Application(Adw.Application)` with `main()` creating it and running `application.run()`;
  `MainWindow(application: Adw.Application | None = None, script: Script | None = None)` with public attributes `controller: ScrollController`, `prompt_view: PromptView`, `settings: SettingsStore`, and methods `set_script(script: Script) -> None`, `set_script_from_text(text: str, name: str = "Untitled") -> None`, `toggle_play() -> None`.

- [ ] **Step 1: Write the display-gated smoke tests in `tests/test_window.py`**

```python
import pytest
gi = pytest.importorskip("gi")
from gi.repository import Gtk
if not Gtk.init_check()[0]:
    pytest.skip("no display", allow_module_level=True)

from teleprompter.application import Application

def test_app_opens_with_sample_text():
    app = Application()
    import threading
    def quit_soon():
        import time; time.sleep(1.0)
        app.quit()
    threading.Timer(0.5, quit_soon).start()
    assert app.run([]) == 0
```
Also assert (same file, after constructing `MainWindow` directly with a `Script`): header bar title is the script name, the speed slider maps its `Gtk.Adjustment` value to `controller.set_speed`, `window.set_script_from_text("one two three")` updates `window.controller`'s word count, and the play/pause button icon toggles between `media-playback-start`/`media-playback-pause` when `window.toggle_play()` is called.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_window.py -v`
Expected: FAIL — module not found

- [ ] **Step 3: Implement**

`MainWindow`: `Adw.ApplicationWindow` with header bar (Open… button via `Gtk.FileDialog`, app title = script name, fullscreen toggle button). **Empty state:** with no script, the body shows a `Gtk.ScrolledWindow` + `Gtk.TextView` ("Paste your script here…") with a Start button; Start (or Ctrl+Enter) calls `set_script_from_text` with the buffer contents and swaps to the prompter view. Body with a script: `Gtk.Overlay` with `PromptView` and a bottom `Gtk.Revealer` control bar containing: play/pause `Gtk.Button`, a `Gtk.Scale` (20–400 wpm, `value-changed` → `controller.set_speed`), and a wpm `Gtk.Label`. Frame-clock loop: `add_tick_callback` computing dt from `Gdk.FrameClock` timings → `controller.tick(dt)` → `prompt_view.queue_draw()`. Keyboard shortcuts on the window's `Gtk.ShortcutController`: Space = `controller.toggle`, Up/Down = ±10 wpm (update slider), F = fullscreen toggle, Esc = leave fullscreen. Click on the view (jump-requested signal) → `controller.jump_to_fraction`. On open/paste: `set_script` rebuilds `prompt_view`, `controller.set_word_count`. `main.py` calls `Application().run()`; CLI accepts an optional script path argument, `TELEPROMPTER_DEMO=1` opens built-in sample text when no path is given.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_window.py -v`
Expected: PASS

- [ ] **Step 5: Manual smoke run**

Run: `python -c "from teleprompter.main import main; main()"` with `TELEPROMPTER_DEMO=1` making the window open with built-in sample text if no file is given.
Expected: window opens, scrolls at slider speed, Space pauses, Up/Down change speed live, click jumps, F/Esc fullscreen.

- [ ] **Step 6: Commit**

```bash
git add teleprompter/application.py teleprompter/window.py teleprompter/main.py tests/test_window.py
git commit -m "feat: application window with scroll controls"
```

### Task 7: Countdown, fullscreen polish, flip controls

**Files:**
- Modify: `teleprompter/window.py`
- Test: `tests/test_window_countdown.py` (display-gated)

**Interfaces:**
- Consumes: `Countdown`, `SettingsStore` keys `countdown_enabled`, `default_wpm`, `flip_horizontal`, `flip_vertical`.
- Produces: `MainWindow.start_playback()` — runs the 3 s countdown overlay (large centered label counting 3-2-1) before `controller.play()`; flip toggles in the control bar (two `Gtk.ToggleButton`s with icons `object-flip-horizontal`/`object-flip-vertical`) calling `prompt_view.apply_flip`; control bar auto-hides 3 s after play starts, reappears on mouse move or pause.

- [ ] **Step 1: Write the display-gated tests in `tests/test_window_countdown.py`**

```python
import pytest
gi = pytest.importorskip("gi")
from gi.repository import Gtk
if not Gtk.init_check()[0]:
    pytest.skip("no display", allow_module_level=True)

from teleprompter.window import MainWindow
from teleprompter.script import Script

def test_countdown_label_visible_then_hidden():
    w = MainWindow(script=Script("hello world"))
    w.settings.set("countdown_enabled", True)
    w.start_playback()
    assert w.countdown_label.get_visible() is True
    while w.countdown_active:
        pass  # drive via GLib main loop iterations
    assert w.controller.is_playing

def test_countdown_disabled_starts_immediately():
    w = MainWindow(script=Script("hello world"))
    w.settings.set("countdown_enabled", False)
    w.start_playback()
    assert w.controller.is_playing

def test_flip_buttons_apply():
    w = MainWindow(script=Script("hello world"))
    w.flip_h_button.set_active(True)
    assert w.prompt_view.flip_horizontal is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_window_countdown.py -v`
Expected: FAIL

- [ ] **Step 3: Implement** — countdown overlay is a `Gtk.Label` in the `Gtk.Overlay` styled large/bold, driven by a `GLib.Timeout` at 100 ms feeding `Countdown.tick(0.1)`; expose `countdown_label`, `countdown_active`, `flip_h_button`, `flip_v_button` as attributes (tests use them). Auto-hide: `GLib.Timeout` 3 s after `play()` sets `revealer.set_reveal_child(False)`; `Gtk.EventControllerMotion` and pause re-reveal.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_window_countdown.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add teleprompter/window.py tests/test_window_countdown.py
git commit -m "feat: countdown, flip controls, auto-hiding control bar"
```

### Task 8: Settings dialog + wiring

**Files:**
- Create: `teleprompter/settings_dialog.py`
- Modify: `teleprompter/window.py` (add settings gear button)
- Test: `tests/test_settings_dialog.py` (display-gated)

**Interfaces:**
- Consumes: `SettingsStore`, `PromptView.apply_typography`.
- Produces: `SettingsDialog(Adw.PreferencesDialog)` with groups: Typography (font family `Gtk.DropDown` of available families via `Pango.FontMap`, font size `Gtk.SpinButton` 16–200, line spacing `Gtk.SpinButton` 0.8–3.0 step 0.1, text color `Gtk.ColorDialogButton`) and Behavior (countdown `Gtk.Switch`, default wpm `Gtk.SpinButton` 20–400). Changes write through to `SettingsStore` and call `apply_typography` immediately.

- [ ] **Step 1: Write the display-gated tests**

```python
import pytest
gi = pytest.importorskip("gi")
from gi.repository import Gtk
if not Gtk.init_check()[0]:
    pytest.skip("no display", allow_module_level=True)

from teleprompter.settings_dialog import SettingsDialog
from teleprompter.settings import SettingsStore

def test_dialog_writes_settings(tmp_path):
    store = SettingsStore(path=str(tmp_path / "s.ini"))
    d = SettingsDialog(store)
    d.font_size_spin.set_value(96)
    assert store.get("font_size") == 96
```
Add: changing `d.line_spacing_spin` updates the store; toggling `d.countdown_switch` updates the store.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_settings_dialog.py -v`
Expected: FAIL

- [ ] **Step 3: Implement** — every control's `notify::` / value-changed handler does `store.set(...)` + `store.save()`; `MainWindow` passes its store and re-applies typography to the live `PromptView` via a `settings-changed` callback.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_settings_dialog.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add teleprompter/settings_dialog.py teleprompter/window.py tests/test_settings_dialog.py
git commit -m "feat: Adwaita settings dialog"
```

### Task 9: README + full-suite verification

**Files:**
- Create: `README.md`
- Modify: none

**Interfaces:**
- Consumes: everything.
- Produces: install/run instructions for Fedora (`sudo dnf install python3-gobject gtk4 libadwaita python3-pip`; `pip install --user .`; `teleprompter script.txt`) and macOS dev (`brew install pygobject gtk4 libadwaita`; same pip steps); shortcut reference table; screenshot placeholder note.

- [ ] **Step 1: Write README** — what it is (one paragraph, credits Textream as inspiration with link), install for both platforms, keyboard shortcuts (Space/Up/Down/F/Esc/click), settings list, roadmap pointing to the spec's non-goals.

- [ ] **Step 2: Run the full test suite**

Run: `python -m pytest -v`
Expected: all headless tests PASS, display-gated tests PASS or SKIP per environment.

- [ ] **Step 3: Manual verification checklist** (run the app, confirm each): scroll speed slider works live; Up/Down adjust ±10 wpm mid-read; Space toggles; click-to-jump works while paused and playing; F/Esc fullscreen; flip H/V renders mirrored; countdown 3-2-1 then scroll; settings survive restart (font size, wpm, flips, countdown toggle).

- [ ] **Step 4: Commit**

```bash
git add README.md
git commit -m "docs: README with install and shortcut reference"
```
