"""Main-loop helpers for tests that wait on GLib events.

They block in the loop (waking every 10 ms to re-check) instead of spinning
ctx.iteration(False): a busy loop burns a core, and on Python 3.15 PyGObject
emits a DeprecationWarning per iteration — hundreds of thousands in a slow CI
container.
"""

from gi.repository import GLib

WAKE_MS = 10


def pump_until(predicate, timeout_ms: int = 3000) -> bool:
    """Run the default main context until predicate() or timeout; returns predicate()."""
    ctx = GLib.MainContext.default()
    deadline = GLib.get_monotonic_time() + timeout_ms * 1000
    wake = GLib.timeout_add(WAKE_MS, lambda: GLib.SOURCE_CONTINUE)
    try:
        while not predicate() and GLib.get_monotonic_time() < deadline:
            ctx.iteration(True)
    finally:
        GLib.source_remove(wake)
    return predicate()


def pump_for(ms: int) -> None:
    """Run the default main context for ms milliseconds."""
    pump_until(lambda: False, ms)
