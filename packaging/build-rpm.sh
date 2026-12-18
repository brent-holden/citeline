#!/usr/bin/env bash
# Builds the source and binary RPMs for Fedora
# (dist/citeline-<version>-1.fcXX.{src,noarch}.rpm) from the committed tree.
#
#   packaging/build-rpm.sh            SRPM + RPM via mock (clean chroot, checks
#                                     BuildRequires, keeps %check off your desktop)
#   packaging/build-rpm.sh --local    SRPM + RPM via rpmbuild on this machine
#
# Output lands in dist/.
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=citeline
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
TOP="$PWD/dist/rpmbuild"
OUT="$PWD/dist"
CHROOT="${MOCK_CHROOT:-fedora-$(rpm -E %fedora)-$(uname -m)}"
rm -rf "$TOP" "$OUT/mock"
mkdir -p "$TOP"/{SOURCES,SPECS,SRPMS,RPMS} "$OUT"

echo "==> Source tarball ($NAME-$VERSION)"
# Only what git tracks (at HEAD): never .git, build output or local files
git archive --format=tar.gz --prefix="$NAME-$VERSION/" -o "$TOP/SOURCES/$NAME-$VERSION.tar.gz" HEAD
cp "$TOP/SOURCES/$NAME-$VERSION.tar.gz" "$OUT/"

cp packaging/$NAME.spec "$TOP/SPECS/"
echo "==> SRPM"
rpmbuild --define "_topdir $TOP" -bs "$TOP/SPECS/$NAME.spec"
SRPM=$(ls "$TOP"/SRPMS/$NAME-$VERSION-*.src.rpm)

if [ "${1:-}" = "--local" ]; then
    echo "==> RPM (local rpmbuild; %check runs the test suite)"
    rpmbuild --define "_topdir $TOP" --rebuild "$SRPM"
    cp "$SRPM" "$TOP"/RPMS/*/*.rpm "$OUT/"
else
    echo "==> RPM (mock: $CHROOT; %check runs the test suite)"
    if id -nG | grep -qw mock; then
        mock -r "$CHROOT" --rebuild "$SRPM" --resultdir "$OUT/mock"
    else
        sg mock -c "mock -r '$CHROOT' --rebuild '$SRPM' --resultdir '$OUT/mock'"
    fi
    cp "$OUT"/mock/*.rpm "$OUT/"
fi
echo
ls -1 "$OUT"/*.rpm
