#!/usr/bin/env bash
# Builds the Ubuntu package (dist/citeline_<version>-1_all.deb)
# inside a clean Ubuntu container, so it links against Ubuntu's libraries.
#
#   packaging/build-deb.sh                build for Ubuntu 26.04 LTS
#   UBUNTU=26.10 packaging/build-deb.sh   build for another release
#
# Needs podman or docker. The build runs the full test suite on Ubuntu.
set -euo pipefail
cd "$(dirname "$0")/.."

UBUNTU="${UBUNTU:-26.04}"
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
DEBVER="$VERSION-1"
mkdir -p dist

# Only what the build needs: the committed tree (no dist/, .git or local files).
SRC=$(mktemp -d)
trap 'rm -rf "$SRC"' EXIT
git archive --format=tar HEAD | tar -C "$SRC" -xf -   # what git tracks, at HEAD

RUNNER=$(command -v podman || command -v docker)
[ -n "$RUNNER" ] || { echo "need podman or docker" >&2; exit 1; }

echo "==> Building $DEBVER in ubuntu:$UBUNTU"
$RUNNER run --rm \
    -v "$SRC":/src:ro,Z \
    -v "$PWD/dist":/out:Z \
    -e DEBVER="$DEBVER" \
    "docker.io/library/ubuntu:$UBUNTU" bash -euo pipefail -c '
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
    python3-pytest xvfb xauth fonts-dejavu-core dbus-daemon dpkg-dev ca-certificates gettext >/dev/null

cp -a /src /build && cd /build
echo "==> Unit tests (GTK tests under Xvfb, against Ubuntu GTK and libadwaita)"
dbus-run-session -- xvfb-run -a python3 -m pytest -v  # session bus, like CI (app and CLI tests)

echo "==> Package tree"
APP=io.github.brent_holden.Citeline
P=/pkg
mkdir -p "$P"
mkdir -p "$P"/usr/lib/python3/dist-packages
cp -a citeline "$P"/usr/lib/python3/dist-packages/
find "$P" -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
install -Dm755 packaging/citeline.sh "$P"/usr/bin/citeline
install -Dm644 "data/$APP.desktop" "$P"/usr/share/applications/"$APP.desktop"
install -Dm644 "data/$APP.metainfo.xml" "$P"/usr/share/metainfo/"$APP.metainfo.xml"
install -Dm644 "data/$APP.svg" "$P"/usr/share/icons/hicolor/scalable/apps/"$APP.svg"
install -Dm644 "data/icons/hicolor/symbolic/apps/$APP-symbolic.svg" "$P"/usr/share/icons/hicolor/symbolic/apps/"$APP-symbolic.svg"
# Interface translations: po/<lang>.po -> <lang>/LC_MESSAGES/citeline.mo (none yet)
for po in po/*.po; do
    [ -e "$po" ] || continue
    lang=$(basename "$po" .po)
    install -d "$P"/usr/share/locale/"$lang"/LC_MESSAGES
    msgfmt --check -o "$P"/usr/share/locale/"$lang"/LC_MESSAGES/citeline.mo "$po"
done

mkdir -p "$P"/DEBIAN
SIZE=$(du -sk "$P" | cut -f1)
sed -e "s/@VERSION@/$DEBVER/" -e "s/@SIZE@/$SIZE/" \
    packaging/deb/control.in > "$P"/DEBIAN/control
find "$P" -type f ! -path "*/DEBIAN/*" -exec chmod 0644 {} +
chmod 0755 "$P"/usr/bin/citeline

echo "==> dpkg-deb"
mkdir -p /out
dpkg-deb --build --root-owner-group "$P" "/out/citeline_${DEBVER}_all.deb"
'
ls -la "dist/citeline_${DEBVER}_all.deb"
