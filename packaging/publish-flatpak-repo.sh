#!/usr/bin/env bash
# Turns a flatpak-builder repo (from packaging/build-flatpak.sh) into a
# signed Flatpak repository website and, with --push, publishes it on
# GitHub Pages (https://brent-holden.github.io/citeline/):
#
#   dist/pages/repo/                                        signed OSTree repo
#   dist/pages/citeline.flatpakrepo                         adds the repo as a remote
#   dist/pages/io.github.brent_holden.Citeline.flatpakref   one-step install
#   dist/pages/index.html                                   install instructions
#
#   packaging/build-flatpak.sh                  first (fills dist/flatpak-repo)
#   packaging/publish-flatpak-repo.sh --push    sign, then force-push gh-pages
#
# Releases are made locally (GitHub Actions is off). Pages serves the
# gh-pages branch, which is a single orphan commit replaced on every push so
# old builds don't pile up in git.
#
# Env: GNUPGHOME   keyring holding the repo's secret signing key (default:
#                  ~/.local/share/citeline-release/gnupg, a dedicated
#                  passphrase-less key)
#      BASE_URL    where the site is served (default: the GitHub Pages URL)
#      SRC_REPO    flatpak-builder repo (default: dist/flatpak-repo)
#      OUT         output directory (default: dist/pages)
#
# The repo is regenerated from scratch on every run and holds one commit per
# ref. Updating still works — clients only check that the new commit is
# signed and newer, and objects are content-addressed, so `flatpak update`
# downloads only changed files (there are just no static deltas from older
# versions).
#
# The signing key must match the committed public key
# (packaging/flatpak/citeline-repo.gpg): that is what users' remotes trust.
set -euo pipefail
cd "$(dirname "$0")/.."

APP=io.github.brent_holden.Citeline
BRANCH=stable          # the branch users install (the build itself is "master")
BASE_URL=${BASE_URL:-https://brent-holden.github.io/citeline}
SRC_REPO=${SRC_REPO:-dist/flatpak-repo}
OUT=${OUT:-dist/pages}
PUBKEY=packaging/flatpak/citeline-repo.gpg
HOMEPAGE=https://github.com/brent-holden/citeline
SUMMARY="Scroll a script at your reading speed"
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)

PUSH=0
[ "${1:-}" = "--push" ] && PUSH=1
export GNUPGHOME=${GNUPGHOME:-$HOME/.local/share/citeline-release/gnupg}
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
        --subject="Citeline $VERSION" "$OUT/repo" "$dest"
done
flatpak build-update-repo "${SIGN[@]}" --generate-static-deltas --prune \
    --title="Citeline" --comment="$SUMMARY" --homepage="$HOMEPAGE" \
    --default-branch="$BRANCH" "$OUT/repo"

echo "==> Remote and install files"
KEYDATA=$(base64 -w0 "$PUBKEY")
cp "$PUBKEY" "$OUT/citeline-repo.gpg"
cat > "$OUT/citeline.flatpakrepo" <<EOF
[Flatpak Repo]
Title=Citeline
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
Title=Citeline
Url=$BASE_URL/repo/
SuggestRemoteName=citeline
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
<title>Citeline Flatpak repository</title>
<style>body{font:16px/1.5 sans-serif;max-width:46em;margin:2em auto;padding:0 1em}
pre{background:#eee;padding:.6em;overflow-x:auto}</style>
<h1>Citeline Flatpak repository</h1>
<p>$SUMMARY. Install Citeline $VERSION (x86_64 and its runtime from
Flathub) and get updates with <code>flatpak update</code> or GNOME Software:</p>
<pre>flatpak install --user $BASE_URL/$APP.flatpakref</pre>
<p>Or add the repository, then install from it:</p>
<pre>flatpak remote-add --user --if-not-exists citeline $BASE_URL/citeline.flatpakrepo
flatpak install --user citeline $APP</pre>
<p>Run it from your app grid or with <code>flatpak run $APP</code>.
The repository is signed with <a href="citeline-repo.gpg">this key</a>
(fingerprint <code>$KEY</code>).</p>
<p>See the <a href="$HOMEPAGE">README</a> for features and usage.</p>
</html>
EOF
touch "$OUT/.nojekyll"   # serve files as they are (Jekyll would hide some)
du -sh "$OUT"
if [ "$PUSH" = 0 ]; then
    echo "Built $OUT; run with --push to publish it at $BASE_URL/"
    exit 0
fi

echo "==> Pushing gh-pages"
ORIGIN=$(git remote get-url origin)
git -C "$OUT" init --quiet -b gh-pages
# The same identity as this checkout's commits (git config, else the last
# commit's author: git may be using its built-in default)
git -C "$OUT" config user.name "$(git config user.name || git log -1 --format=%an)"
git -C "$OUT" config user.email "$(git config user.email || git log -1 --format=%ae)"
git -C "$OUT" add -A
git -C "$OUT" commit --quiet -m "Flatpak repository: Citeline $VERSION"
git -C "$OUT" push --quiet --force "$ORIGIN" gh-pages
rm -rf "$OUT/.git"
echo "Published Citeline $VERSION at $BASE_URL/"
