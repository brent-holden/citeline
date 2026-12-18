#!/usr/bin/env bash
# Builds the source RPMs for the COPR project brent-holden/teleprompter.
#
#   packaging/build-copr-srpms.sh [OUTDIR] [PACKAGE...]
#
# PACKAGE is teleprompter and/or python3-sherpa-onnx (default: both).
# OUTDIR defaults to dist/srpm. COPR's "make srpm" method calls this through
# .copr/Makefile, once per package; you can also upload the results with
# `copr-cli build brent-holden/teleprompter OUTDIR/*.src.rpm` (docs/copr.md).
#
# Needs rpm-build (rpmbuild) and curl; the sherpa-onnx wheels are downloaded
# from PyPI and their sha256 checked by the spec's %prep.
set -euo pipefail
cd "$(dirname "$0")/.."

OUT=$(realpath -m "${1:-dist/srpm}")
shift || true
PACKAGES=("$@")
[ ${#PACKAGES[@]} -gt 0 ] || PACKAGES=(teleprompter python3-sherpa-onnx)

TOP=$(mktemp -d)
trap 'rm -rf "$TOP"' EXIT
mkdir -p "$TOP"/{SOURCES,SPECS,SRPMS} "$OUT"

srpm() {
    # dist is left empty: COPR rebuilds the SRPM per chroot and sets it there
    rpmbuild --define "_topdir $TOP" --define "dist %{nil}" -bs "$1"
}

for pkg in "${PACKAGES[@]}"; do
    case "$pkg" in
    teleprompter)
        version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
        echo "==> teleprompter $version"
        tar --exclude=./dist --exclude=./.git --exclude=./.pytest_cache \
            --exclude=./.claude --exclude=__pycache__ --exclude="*.pyc" \
            --exclude="*.egg-info" \
            --transform "s,^\.,teleprompter-$version," \
            -czf "$TOP/SOURCES/teleprompter-$version.tar.gz" .
        srpm packaging/teleprompter.spec
        ;;
    python3-sherpa-onnx)
        spec=packaging/copr/python3-sherpa-onnx.spec
        echo "==> python3-sherpa-onnx"
        # Fetch every SourceN URL in the spec (with macros expanded)
        rpmspec -P "$spec" | sed -n 's/^Source[0-9]*:[[:space:]]*\(http.*\)/\1/p' |
            while read -r url; do
                curl -fsSL --retry 3 -o "$TOP/SOURCES/${url##*/}" "$url"
            done
        srpm "$spec"
        ;;
    *)
        echo "unknown package: $pkg (teleprompter or python3-sherpa-onnx)" >&2
        exit 1
        ;;
    esac
done

cp "$TOP"/SRPMS/*.src.rpm "$OUT/"
ls -la "$OUT"/*.src.rpm
