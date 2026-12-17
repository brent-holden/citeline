#!/bin/sh
# Launcher installed as /usr/bin/teleprompter by the RPM and deb packages.
exec python3 -m teleprompter.main "$@"
