#!/bin/sh
# Run the test suite on a virtual display with a private D-Bus session, so no
# windows, tray icons, notifications or portal requests reach your desktop.
#   scripts/test.sh [pytest args...]
#
# The private bus can't activate services (see test-session-bus.conf), and
# XDG_RUNTIME_DIR is a fresh directory, so nothing started during the tests
# can mount, unmount or talk to anything in the desktop's /run/user/<uid>.
here=$(dirname "$0")
runtime=$(mktemp -d "${TMPDIR:-/tmp}/teleprompter-tests.XXXXXX")
trap 'rm -rf "$runtime"' EXIT
chmod 700 "$runtime"
env -u WAYLAND_DISPLAY -u DISPLAY XDG_RUNTIME_DIR="$runtime" \
    dbus-run-session --config-file="$here/test-session-bus.conf" -- \
    xvfb-run -a python3 -m pytest -p no:cacheprovider "$@"
