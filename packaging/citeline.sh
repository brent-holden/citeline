#!/bin/sh
# Launcher installed as /usr/bin/citeline by the RPM and deb packages.
exec python3 -m citeline.main "$@"
