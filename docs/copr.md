# COPR repository

The COPR project `brent-holden/teleprompter` ships two packages so that

```bash
sudo dnf copr enable brent-holden/teleprompter
sudo dnf install teleprompter
```

gives working voice follow without pip:

| Package               | Spec                                     | Arch      | What it is |
|-----------------------|------------------------------------------|-----------|------------|
| `teleprompter`        | `packaging/teleprompter.spec`            | noarch    | The app; `Recommends: python3-sherpa-onnx` |
| `python3-sherpa-onnx` | `packaging/copr/python3-sherpa-onnx.spec`| x86_64    | The official PyPI wheels `sherpa-onnx` + `sherpa-onnx-core` 2.0.4 (ONNX Runtime bundled), unpacked into the system `site-packages` |

`python3-sherpa-onnx` carries the cp314 wheel (Fedora 43/44, Python 3.14)
and the cp315 wheel (Fedora 45, Python 3.15); `%install` picks the one that
matches the chroot's Python, and fails clearly on any other Python version.
It is x86_64 only (the only manylinux wheel published); on other
architectures `teleprompter` still installs, just without voice follow
(the Recommends doesn't resolve).

Both SRPMs are built from a git checkout by `.copr/Makefile` (COPR's
*make srpm* method), which calls `packaging/build-copr-srpms.sh`. You can
run the same thing locally:

```bash
packaging/build-copr-srpms.sh            # both, into dist/srpm/
make -f .copr/Makefile srpm outdir=/tmp/srpm spec=packaging/teleprompter.spec
```

## One-time setup (project owner)

1. **API token**: log in at <https://copr.fedorainfracloud.org/api/> (FAS
   account) and copy the config block it shows into `~/.config/copr`
   (`chmod 600`). Tokens expire after 180 days; renew there.

2. **copr-cli**: `sudo dnf install copr-cli`, then check with `copr-cli whoami`.

3. **Create the project**:

   ```bash
   copr-cli create teleprompter \
     --chroot fedora-43-x86_64 --chroot fedora-44-x86_64 --chroot fedora-45-x86_64 \
     --description "Teleprompter: scroll a script at your reading speed, or follow your voice. Includes python3-sherpa-onnx (offline speech recognition) for voice follow." \
     --instructions "sudo dnf copr enable brent-holden/teleprompter && sudo dnf install teleprompter"
   ```

   Add `fedora-rawhide-x86_64` too if you like; it builds as long as rawhide's
   Python is 3.14 or 3.15 (add the matching wheel to the spec otherwise).

4. **Register the two packages** (SCM source, make srpm method):

   ```bash
   for spec in packaging/copr/python3-sherpa-onnx.spec packaging/teleprompter.spec; do
     copr-cli add-package-scm teleprompter \
       --name "$(basename "$spec" .spec)" \
       --clone-url https://github.com/brent-holden/teleprompter.git \
       --commit main --method make_srpm --spec "$spec"
   done
   ```

5. **First builds** (sherpa-onnx first so the Recommends resolves right away):

   ```bash
   copr-cli build-package teleprompter --name python3-sherpa-onnx
   copr-cli build-package teleprompter --name teleprompter
   ```

   Alternatively, build from local SRPMs without the SCM packages:

   ```bash
   packaging/build-copr-srpms.sh
   copr-cli build teleprompter dist/srpm/python3-sherpa-onnx-*.src.rpm
   copr-cli build teleprompter dist/srpm/teleprompter-*.src.rpm
   ```

6. **Automatic builds on release tags**: add the repository secret
   `COPR_CONFIG` (GitHub → Settings → Secrets and variables → Actions) with
   the full contents of `~/.config/copr`. `.github/workflows/copr.yml` then
   runs on every `v*` tag: it builds `teleprompter` from the tag and
   rebuilds `python3-sherpa-onnx` when `packaging/copr/` changed since the
   previous tag (or when run manually with *Also rebuild python3-sherpa-onnx*).
   Without the secret the workflow skips with a notice. Remember to update
   the secret when the token is renewed.

   (COPR's own GitHub webhook, *Settings → Integrations*, plus
   `--webhook-rebuild on` on the packages would instead rebuild on every
   push to `main`; the tag workflow keeps the repository on released
   versions.)

## Updating sherpa-onnx

1. Get the wheel URLs and sha256 from
   `https://pypi.org/pypi/sherpa-onnx/<version>/json` (cp314 and cp315
   `manylinux2014_x86_64`) and `https://pypi.org/pypi/sherpa-onnx-core/<version>/json`
   (`py3-none-manylinux2014_x86_64`).
2. Update `pypi_version`, the three `sha_*` macros, the `Source0`–`Source2`
   paths and the `bundled(onnxruntime)` version
   (`strings sherpa_onnx/lib/libonnxruntime.so | grep '^libonnxruntime.so.1'`)
   in `packaging/copr/python3-sherpa-onnx.spec`, plus a changelog entry.
3. Build and test locally in a container, e.g.

   ```bash
   packaging/build-copr-srpms.sh dist/srpm python3-sherpa-onnx
   podman run --rm -v "$PWD/dist/srpm:/srpm:Z" registry.fedoraproject.org/fedora:45 bash -c \
     'dnf -y install rpm-build dnf-plugins-core && dnf -y builddep /srpm/python3-sherpa-onnx-*.src.rpm &&
      rpmbuild --rebuild /srpm/python3-sherpa-onnx-*.src.rpm'
   ```

   The spec's `%check` imports `sherpa_onnx` from the build root.
