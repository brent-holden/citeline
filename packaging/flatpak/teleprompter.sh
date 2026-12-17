#!/bin/sh
# Flatpak launcher: the package lives outside the runtime's site-packages.
export PYTHONPATH="/app/lib/teleprompter${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m teleprompter.main "$@"
