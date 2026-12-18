#!/bin/sh
# Re-renders the screenshots in data/screenshots/ (README, AppStream
# metainfo) inside the test container, so nothing opens on your desktop and
# the result doesn't depend on your theme or fonts. Uses the image
# scripts/test.sh builds.
#   scripts/screenshots.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
tag=$(sha256sum "$here/Containerfile.test" | cut -c1-12)
image="localhost/citeline-tests:$tag"
if ! podman image exists "$image"; then
    echo "Building the test image $image (once)..." >&2
    nice -n 19 podman build -q -t "$image" -f "$here/Containerfile.test" "$here" >/dev/null
fi
exec nice -n 19 ionice -c 3 podman run --rm \
    --network=none \
    --security-opt label=disable \
    --tmpfs /tmp:rw,size=1g \
    -v "$repo:/src:ro" \
    -v "$repo/data/screenshots:/out" \
    -e GDK_BACKEND=x11 -e LANG=en_US.UTF-8 \
    -e XDG_DATA_DIRS=/src/data:/usr/local/share:/usr/share \
    "$image" \
    dbus-run-session -- xvfb-run -a -s "-screen 0 2400x2000x24" \
    python3 scripts/screenshots.py /out
