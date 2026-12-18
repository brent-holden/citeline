#!/bin/sh
# Flatpak launcher: the package lives outside the runtime's site-packages.
export PYTHONPATH="/app/lib/citeline${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m citeline.main "$@"
