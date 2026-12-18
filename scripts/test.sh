#!/bin/sh
# Run the test suite in a container, so it never touches your desktop: no
# windows, no session bus, no portals, microphone, notifications or files of
# yours — and at low CPU/IO priority, so the computer stays usable meanwhile.
#   scripts/test.sh [pytest args...]
#
# Uses podman (rootless). The image (scripts/Containerfile.test, same
# packages as CI) is built on first use and rebuilt when that file changes.
# Inside: a private D-Bus session and Xvfb, no network, the checkout mounted
# read-only. Speech test models in ~/.cache/teleprompter/test-models (or
# $TELEPROMPTER_TEST_MODELS) are mounted read-only if present.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")

if ! command -v podman >/dev/null; then
    echo "scripts/test.sh needs podman (sudo dnf install podman)" >&2
    exit 1
fi

tag=$(sha256sum "$here/Containerfile.test" | cut -c1-12)
image="localhost/teleprompter-tests:$tag"
if ! podman image exists "$image"; then
    echo "Building the test image $image (once)..." >&2
    nice -n 19 podman build -q -t "$image" -f "$here/Containerfile.test" "$here" >/dev/null
fi

models=${TELEPROMPTER_TEST_MODELS:-$HOME/.cache/teleprompter/test-models}
model_args=""
if [ -d "$models" ]; then
    model_args="-v $models:/models:ro -e TELEPROMPTER_TEST_MODELS=/models"
fi
tty_args=""
[ -t 1 ] && tty_args="-t"

# shellcheck disable=SC2086
exec nice -n 19 ionice -c 3 podman run --rm $tty_args \
    --network=none \
    --security-opt label=disable \
    --cpus="$(( $(nproc) / 2 > 0 ? $(nproc) / 2 : 1 ))" \
    --tmpfs /tmp:rw,size=2g \
    -v "$repo:/src:ro" \
    $model_args \
    "$image" \
    dbus-run-session -- xvfb-run -a python3 -m pytest -p no:cacheprovider "$@"
