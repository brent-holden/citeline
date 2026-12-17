#!/usr/bin/env bash
# Builds the binary RPM for Fedora (dist/teleprompter-<version>-1.fcXX.noarch.rpm).
#
#   packaging/build-rpm.sh   build with rpmbuild on this machine
#
# Output lands in dist/.
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=teleprompter
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
TOP="$PWD/dist/rpmbuild"
OUT="$PWD/dist"
rm -rf "$TOP"
mkdir -p "$TOP"/{SOURCES,SPECS,RPMS,SRPMS,BUILD} "$OUT"

echo "==> Source tarball ($NAME-$VERSION)"
tar --exclude=./dist --exclude=./.git --exclude=./.pytest_cache \
    --exclude=__pycache__ --exclude="*.pyc" --exclude="*.egg-info" \
    --transform "s,^\.,$NAME-$VERSION," -czf "$TOP/SOURCES/$NAME-$VERSION.tar.gz" .

cp packaging/$NAME.spec "$TOP/SPECS/"

echo "==> RPM (rpmbuild; %check runs the test suite)"
rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/$NAME.spec"
cp "$TOP"/RPMS/*/*.rpm "$OUT/"
ls -la "$OUT"/*.rpm
