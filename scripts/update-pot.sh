#!/bin/sh
# Regenerates po/citeline.pot (the translation template) from the sources
# listed in po/POTFILES.in, and merges the new strings into every
# po/<lang>.po, so translators see what changed.
#   scripts/update-pot.sh
#
# Needs xgettext and msgmerge (Fedora: sudo dnf install gettext).
# The .desktop file and AppStream metainfo aren't translated yet (they'd need
# a build step that merges translations back into them).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
cd "$repo"

version=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)
files=$(mktemp)
trap 'rm -f "$files"' EXIT
grep -v '^[[:space:]]*\(#\|$\)' po/POTFILES.in > "$files"
# gettext >= 1.0 dates the POT from git, and warns about every file in a checkout
nogit=""
if xgettext --help | grep -q -- --no-git; then nogit=--no-git; fi
# shellcheck disable=SC2086
xgettext $nogit --language=Python --from-code=UTF-8 \
    --keyword=_ --keyword=N_ --keyword=ngettext:1,2 \
    --add-comments=Translators \
    --package-name=Citeline --package-version="$version" \
    --msgid-bugs-address=https://github.com/brent-holden/citeline/issues \
    --copyright-holder="Brent Holden and Citeline contributors" \
    --files-from="$files" --output=po/citeline.pot
echo "Wrote po/citeline.pot ($(grep -c '^msgid ' po/citeline.pot) strings, header included)"

for po in po/*.po; do
    [ -e "$po" ] || continue
    msgmerge --quiet --update --backup=none "$po" po/citeline.pot
    echo "Merged $po"
done
