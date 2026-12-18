#!/bin/sh
# Run the test suite on a virtual display with a private D-Bus session, so no
# windows, tray icons, notifications or portal requests reach your desktop.
#   scripts/test.sh [pytest args...]
exec env -u WAYLAND_DISPLAY -u DISPLAY \
    dbus-run-session -- xvfb-run -a python3 -m pytest -p no:cacheprovider "$@"
