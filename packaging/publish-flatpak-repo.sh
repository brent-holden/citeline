#!/usr/bin/env bash
# Turns a flatpak-builder repo (from packaging/build-flatpak.sh) into a
# signed Flatpak repository website, ready for GitHub Pages:
#
#   dist/pages/repo/                                     signed OSTree repo
#   dist/pages/teleprompter.flatpakrepo                  adds the repo as a remote
#   dist/pages/io.github.brent_holden.Teleprompter.flatpakref   one-step install
#   dist/pages/index.html                                install instructions
#
# The Flatpak repo workflow (.github/workflows/flatpak-repo.yml) runs this on
# each v* tag and deploys dist/pages. Locally:
#
#   packaging/build-flatpak.sh
#   GNUPGHOME=/path/to/gnupg packaging/publish-flatpak-repo.sh
#
# Env: GNUPGHOME   keyring holding the repo's secret signing key (required)
#      BASE_URL    where the site is served (default: the GitHub Pages URL)
#      SRC_REPO    flatpak-builder repo (default: dist/flatpak-repo)
#      OUT         output directory (default: dist/pages)
#
# The repo is regenerated from scratch on every run and holds one commit per
# ref: GitHub Pages deploys replace the whole site, and keeping history would
# mean mirroring the live repo first. Updating still works — clients only
# check that the new commit is signed and newer, and objects are
# content-addressed, so `flatpak update` downloads only changed files (there
# are just no static deltas from older versions).
#
# The signing key must match the committed public key
# (packaging/flatpak/teleprompter-repo.gpg): that is what users' remotes trust.
set -euo pipefail
cd "$(dirname "$0")/.."

APP=io.github.brent_holden.Teleprompter
BRANCH=stable          # the branch users install (the build itself is "master")
BASE_URL=${BASE_URL:-https://brent-holden.github.io/teleprompter}
SRC_REPO=${SRC_REPO:-dist/flatpak-repo}
OUT=${OUT:-dist/pages}
PUBKEY=packaging/flatpak/teleprompter-repo.gpg
HOMEPAGE=https://github.com/brent-holden/teleprompter
SUMMARY="Scroll a script at your reading speed"
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)

: "${GNUPGHOME:?set GNUPGHOME to the keyring with the repo signing key}"
KEY=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')
[ -n "$KEY" ] || { echo "no secret key in $GNUPGHOME" >&2; exit 1; }
if ! gpg --show-keys --with-colons "$PUBKEY" | grep -q "^fpr:.*:$KEY:"; then
    echo "signing key $KEY is not the one in $PUBKEY" >&2
    exit 1
fi
SIGN=(--gpg-sign="$KEY" --gpg-homedir="$GNUPGHOME")

echo "==> OSTree repo ($OUT/repo, branch $BRANCH)"
rm -rf "$OUT"
mkdir -p "$OUT"
ostree init --mode=archive-z2 --repo="$OUT/repo"
# The app and its Locale extension if any (debug info stays out)
refs=$(ostree refs --repo="$SRC_REPO" | grep -E "^(app|runtime)/$APP(\.Locale)?/[^/]+/master$")
[ -n "$refs" ] || { echo "no $APP refs in $SRC_REPO" >&2; exit 1; }
for ref in $refs; do
    dest=${ref%/master}/$BRANCH
    echo "    $ref -> $dest"
    flatpak build-commit-from "${SIGN[@]}" --no-update-summary \
        --src-repo="$SRC_REPO" --src-ref="$ref" \
        --subject="Teleprompter $VERSION" "$OUT/repo" "$dest"
done
flatpak build-update-repo "${SIGN[@]}" --generate-static-deltas --prune \
    --title="Teleprompter" --comment="$SUMMARY" --homepage="$HOMEPAGE" \
    --default-branch="$BRANCH" "$OUT/repo"

echo "==> Remote and install files"
KEYDATA=$(base64 -w0 "$PUBKEY")
cp "$PUBKEY" "$OUT/teleprompter-repo.gpg"
cat > "$OUT/teleprompter.flatpakrepo" <<EOF
[Flatpak Repo]
Title=Teleprompter
Url=$BASE_URL/repo/
Homepage=$HOMEPAGE
Comment=$SUMMARY
DefaultBranch=$BRANCH
GPGKey=$KEYDATA
EOF
cat > "$OUT/$APP.flatpakref" <<EOF
[Flatpak Ref]
Name=$APP
Branch=$BRANCH
Title=Teleprompter
Url=$BASE_URL/repo/
SuggestRemoteName=teleprompter
Homepage=$HOMEPAGE
Comment=$SUMMARY
RuntimeRepo=https://dl.flathub.org/repo/flathub.flatpakrepo
IsRuntime=false
GPGKey=$KEYDATA
EOF
cat > "$OUT/index.html" <<EOF
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Teleprompter Flatpak repository</title>
<style>body{font:16px/1.5 sans-serif;max-width:46em;margin:2em auto;padding:0 1em}
pre{background:#eee;padding:.6em;overflow-x:auto}</style>
<h1>Teleprompter Flatpak repository</h1>
<p>$SUMMARY. Install Teleprompter $VERSION (x86_64 and its runtime from
Flathub) and get updates with <code>flatpak update</code> or GNOME Software:</p>
<pre>flatpak install --user $BASE_URL/$APP.flatpakref</pre>
<p>Or add the repository, then install from it:</p>
<pre>flatpak remote-add --user --if-not-exists teleprompter $BASE_URL/teleprompter.flatpakrepo
flatpak install --user teleprompter $APP</pre>
<p>Run it from your app grid or with <code>flatpak run $APP</code>.
The repository is signed with <a href="teleprompter-repo.gpg">this key</a>
(fingerprint <code>$KEY</code>).</p>
<p>See the <a href="$HOMEPAGE">README</a> for features and usage.</p>
</html>
EOF
du -sh "$OUT"
echo "Ready to publish at $BASE_URL/"
