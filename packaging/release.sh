#!/usr/bin/env bash
# Makes a Citeline release from this machine (GitHub Actions is off):
# builds the RPM (mock), deb (Ubuntu container) and Flatpak, tags the
# version, creates the GitHub release with the packages and SHA256SUMS, and
# publishes the signed Flatpak repository on GitHub Pages.
#
#   packaging/release.sh NOTES.md     release the version in pyproject.toml,
#                                     with NOTES.md as the release notes
#
# Before running it: bump the version everywhere (see "Releases" in the
# README), update the README itself, and commit and push main.
# Builds run at the lowest CPU and I/O priority so the desktop stays usable.
set -euo pipefail
cd "$(dirname "$0")/.."

NOTES=${1:?usage: packaging/release.sh NOTES.md}
[ -f "$NOTES" ] || { echo "no notes file $NOTES" >&2; exit 1; }
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
TAG=v$VERSION

[ "$(git branch --show-current)" = main ] || { echo "release from main" >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "commit your changes first" >&2; exit 1; }
git fetch --quiet origin main
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "push main first" >&2; exit 1; }
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    echo "$TAG already exists" >&2; exit 1
fi
grep -q "Version:        $VERSION" packaging/citeline.spec || { echo "spec isn't at $VERSION" >&2; exit 1; }
grep -q "<release version=\"$VERSION\"" data/io.github.brent_holden.Citeline.metainfo.xml \
    || { echo "metainfo has no $VERSION release" >&2; exit 1; }
grep -q "$VERSION" README.md || { echo "README doesn't mention $VERSION" >&2; exit 1; }

LOW=(nice -n 19 ionice -c 3)
rm -f dist/*.rpm dist/*.deb dist/*.flatpak dist/*.tar.gz dist/SHA256SUMS
"${LOW[@]}" packaging/build-rpm.sh
"${LOW[@]}" packaging/build-deb.sh
"${LOW[@]}" packaging/build-flatpak.sh

ASSETS=(dist/citeline-"$VERSION".tar.gz dist/citeline-"$VERSION"-*.rpm
        dist/citeline_"$VERSION"-*.deb dist/citeline-"$VERSION".flatpak)
(cd dist && sha256sum "${ASSETS[@]#dist/}" > SHA256SUMS)
cat dist/SHA256SUMS

echo "==> Tag $TAG"
git tag -a "$TAG" -m "Citeline $VERSION"
git push --quiet origin "$TAG"

echo "==> GitHub release"
gh release create "$TAG" --title "Citeline $VERSION" --notes-file "$NOTES" \
    "${ASSETS[@]}" dist/SHA256SUMS

echo "==> Flatpak repository"
packaging/publish-flatpak-repo.sh --push
echo "Released Citeline $VERSION"
