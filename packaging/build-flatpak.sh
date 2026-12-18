#!/usr/bin/env bash
# Builds the Citeline Flatpak bundle (dist/citeline-<version>.flatpak).
#
# Needs: flatpak, flatpak-builder, and from Flathub (per-user):
#   org.gnome.Platform//51 org.gnome.Sdk//51
#
#   packaging/build-flatpak.sh            build bundle
#   packaging/build-flatpak.sh --install  build and install it for this user
set -euo pipefail
cd "$(dirname "$0")/.."

APP=io.github.brent_holden.Citeline
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
mkdir -p dist

flatpak remote-add --user --if-not-exists flathub \
    https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y --noninteractive \
    flathub org.gnome.Platform//51 org.gnome.Sdk//51

echo "==> flatpak-builder"
flatpak-builder --user --force-clean --install-deps-from=flathub \
    --state-dir=dist/.flatpak-builder --repo=dist/flatpak-repo \
    dist/flatpak-build packaging/flatpak/$APP.yml

echo "==> Bundle"
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo \
    dist/flatpak-repo "dist/citeline-$VERSION.flatpak" $APP
ls -la "dist/citeline-$VERSION.flatpak"

if [ "${1:-}" = "--install" ]; then
    flatpak install --user -y --reinstall "dist/citeline-$VERSION.flatpak"
fi
