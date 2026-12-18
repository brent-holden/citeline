# Submitting Citeline to Flathub

Citeline already ships from its own Flatpak repository on GitHub Pages
(see the README and `.github/workflows/flatpak-repo.yml`). This is how to get
it onto Flathub as well. The submission manifest is
[`packaging/flathub/io.github.brent_holden.Citeline.yml`](../packaging/flathub/io.github.brent_holden.Citeline.yml).

## Before submitting

> **Flathub's submission rules (read first).** The PR template asks the
> submitter to confirm that no AI tools or agents generated or automated the
> submission PR or its review interactions, to disclose AI-generated material
> in the app or its packaging, to show a meaningful development history and
> real-world use, and to attach a video of the Flatpak running. So the
> submission has to be made by the maintainer personally, once the project
> has some history. Until then, the self-hosted repository on GitHub Pages is
> how the Flatpak is published.


> **Status (0.7.0):** steps 1–3 are done — the repository is public,
> v0.7.0 is tagged and released, and the manifest is pinned to it (a local
> `flatpak-builder` run of it from the tag succeeds). Next is step 4, then
> the submission itself, which the maintainer makes personally.

1. **Make the GitHub repository public.** Flathub fetches the source over
   https, and both the linter and the store check that the homepage and the
   screenshot URLs in the metainfo resolve (they point at
   `raw.githubusercontent.com/brent-holden/citeline/main/data/screenshots/`,
   so the screenshots must also be on `main`).
2. **Tag a release** that contains the current metainfo (screenshots,
   `<developer>`, release notes):

   ```bash
   packaging/release.sh notes.md   # tags, releases and publishes (see the README)
   ```

3. **Pin the manifest to it.** In the Flathub manifest set `tag:` to the tag
   and `commit:` to the commit it points to:

   ```bash
   git rev-parse 'v0.7.0^{commit}'
   ```

   Do this for every later release too (on Flathub that becomes a PR to
   `flathub/io.github.brent_holden.Citeline` changing the same two
   lines). If the sherpa-onnx wheels or other modules changed in
   `packaging/flatpak/…yml`, copy those changes over — the two manifests are
   identical apart from the app's `sources`.
4. **Build and lint it locally** (`org.flatpak.Builder` from Flathub has the
   same linter Flathub's CI runs):

   ```bash
   flatpak install --user -y flathub org.flatpak.Builder
   M=packaging/flathub/io.github.brent_holden.Citeline.yml
   flatpak run --command=flatpak-builder-lint org.flatpak.Builder manifest $M
   flatpak run org.flatpak.Builder --user --force-clean --install-deps-from=flathub \
       --repo=/tmp/fh-repo /tmp/fh-build $M
   flatpak run --command=flatpak-builder-lint org.flatpak.Builder repo /tmp/fh-repo
   ```

   Locally the repo check also reports `appstream-screenshots-not-mirrored-in-ostree`:
   that's expected — Flathub's builders mirror the screenshots
   (`--mirror-screenshots-url`), local builds don't.

## Opening the submission PR

1. Fork <https://github.com/flathub/flathub> on GitHub, **unticking "Copy the
   `master` branch only"** (submissions are made against the `new-pr`
   branch).
2. Clone the fork's `new-pr` branch and make a branch for the submission:

   ```bash
   git clone --branch=new-pr git@github.com:brent-holden/flathub.git
   cd flathub
   git checkout -b io.github.brent_holden.Citeline
   ```

3. Add the manifest at the top level of the repository, under its app-ID
   name (nothing else is needed — the launcher script and data files come
   from the tagged source):

   ```bash
   cp ../citeline/packaging/flathub/io.github.brent_holden.Citeline.yml .
   # Optional: drop the "Flathub submission manifest … Keep the two in sync"
   # header comment, which only makes sense in this repository.
   git add io.github.brent_holden.Citeline.yml
   git commit -m "Add io.github.brent_holden.Citeline"
   git push -u origin io.github.brent_holden.Citeline
   ```

4. Open a pull request against **`flathub/flathub`, base branch `new-pr`**,
   titled:

   > Add io.github.brent_holden.Citeline

   Fill in the PR template's checklist, and explain the permissions (below)
   in the description. A comment of `bot, build` starts a test build.
5. After approval Flathub creates `flathub/io.github.brent_holden.Citeline`
   and invites you to it (2FA required). Log in to flathub.org with the
   `brent-holden` GitHub account to verify the `io.github.brent_holden` app ID.

## Permissions and linter exceptions to explain

The linter passes apart from URL reachability (only while the repository
is private) and one warning. Reviewers will still ask about these, so put
the reasons in the PR description:

| Permission / finding | Why |
|---|---|
| `--socket=x11` alongside `--socket=wayland` (linter warning `finish-args-contains-both-x11-and-wayland`) | The drop-down prompter must place itself at the top centre of the screen and stay above other windows. GNOME's Wayland doesn't allow either, so on GNOME the app deliberately runs through XWayland (it sets `GDK_BACKEND=x11` itself when the drop-down is in use). `--socket=fallback-x11` wouldn't help: it hides X11 exactly when Wayland is available. The in-window mode runs natively on Wayland. |
| `--talk-name=org.kde.StatusNotifierWatcher`, `--own-name=org.kde.*` | Tray icon via the StatusNotifierItem protocol: the item owns `org.kde.StatusNotifierItem-<pid>-1` (pid varies, hence the wildcard) and registers with the watcher. If reviewers want no wildcard, the tray code could register by object path with its unique bus name instead (`citeline/tray.py`). |
| `--socket=pulseaudio` | Voice follow listens to the microphone; there is no microphone portal. |
| `--share=network` | Voice follow downloads the speech model for the chosen language on request (from the sherpa-onnx GitHub releases). Models are 20–480 MB and under different licences, so they are not bundled. |
| `--device=dri` | GPU rendering of the 60 fps scroll. |
| Prebuilt `sherpa-onnx` / `sherpa-onnx-core` wheels from PyPI | sherpa-onnx is a C++ project that bundles onnxruntime; building both from source is a large build. The wheels are pinned by sha256 and installed offline (`pip --no-index`). Reviewers may ask for a source build — that's the most likely change request. |

## Remaining caveats

- **x86_64 only for voice follow**: the sherpa-onnx module is
  `only-arches: [x86_64]`. Flathub also builds aarch64, where the app works
  but voice follow reports the recogniser as missing. Adding the
  `manylinux2014_aarch64` wheels (with their sha256) would fix that.
- **Screenshots** are referenced from `main`; Flathub mirrors them at build
  time, so changing them later needs a new release build to show up.
- The self-hosted repository (GitHub Pages, branch `stable`) and Flathub are
  separate remotes; users who installed from the former keep updating from
  it unless they reinstall from Flathub.
