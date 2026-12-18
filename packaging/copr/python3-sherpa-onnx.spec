# Repackages the official sherpa-onnx wheels from PyPI so Teleprompter's
# voice follow works from dnf without pip. Built in the COPR project
# brent-holden/teleprompter; see docs/copr.md.
#
# Two wheels make up the Python package:
#   sherpa-onnx       the extension module (one wheel per CPython version)
#   sherpa-onnx-core  libonnxruntime.so + libsherpa-onnx-{c,cxx}-api.so
#                     (pure-Python tag, so pip would put it in lib/ while
#                     the extension goes to lib64/)
# Both are unpacked into %%{python3_sitearch} so the extension's
# $ORIGIN-relative RPATH finds the bundled libraries; no RPATH rewriting
# or LD_LIBRARY_PATH needed.
#
# Fedora 43/44 ship Python 3.14 and Fedora 45 ships Python 3.15, so the
# SRPM carries both cp314 and cp315 wheels and %%install picks the one
# matching the build root's python3.

%global pypi_version 2.0.4
%global wheel_base https://files.pythonhosted.org/packages

%global sha_cp315 2db83d51ffa329c96d5d8bfafcb75b8a09ad6867dc106f33c43198b2a9460d0b
%global sha_core  085a997fd0d12f1b0dcc98c72dfeed8127be31d88399fb28122c524cb4585698
%global sha_cp314 2995513aec4686ff2f47b50550a08455120543bf7093abdf69c0dc2aa13da901

# Prebuilt upstream binaries: nothing to compile, no debuginfo to extract,
# and stripping/build-id links would only touch someone else's build.
%global debug_package %{nil}
%global __strip /bin/true
%global _build_id_links none

# Don't advertise or depend on the private copies of onnxruntime, the
# sherpa-onnx C APIs and the auditwheel-mangled libasound; they're only
# reachable through the package's own RPATH.
%global __provides_exclude_from ^%{python3_sitearch}/sherpa_onnx(\\.libs)?/.*\\.so.*$
%global __requires_exclude ^(libonnxruntime\\.so|libsherpa-onnx-cx?x?-api\\.so|libasound-[0-9a-f]+\\.so).*$

Name:           python3-sherpa-onnx
Version:        %{pypi_version}
Release:        1%{?dist}
Summary:        Offline speech recognition with Next-gen Kaldi and ONNX Runtime

# sherpa-onnx: Apache-2.0; bundled onnxruntime: MIT;
# bundled alsa-lib (libasound, from the manylinux wheel): LGPL-2.1-or-later
License:        Apache-2.0 AND MIT AND LGPL-2.1-or-later
URL:            https://github.com/k2-fsa/sherpa-onnx
Source0:        %{wheel_base}/bd/ff/b7ad27526c2172b0a062fa463443c6e9f756de45ac2f10486863a223e44c/sherpa_onnx-%{pypi_version}-cp315-cp315-manylinux2014_x86_64.manylinux_2_17_x86_64.whl
Source1:        %{wheel_base}/eb/49/72fc824414b42d3f0729f9b6ed7f43c1c506b085b0f927f6217ebcbe6c02/sherpa_onnx_core-%{pypi_version}-py3-none-manylinux2014_x86_64.whl
Source2:        %{wheel_base}/d1/44/58b27ae47779c51bc4a4b530f8cfa4971dced655ebd5457fb15d9ec00df7/sherpa_onnx-%{pypi_version}-cp314-cp314-manylinux2014_x86_64.manylinux_2_17_x86_64.whl

# The wheels are x86_64 manylinux builds
ExclusiveArch:  x86_64

BuildRequires:  python3-devel
BuildRequires:  unzip
BuildRequires:  libstdc++

Provides:       python3-sherpa-onnx-core = %{version}-%{release}
Provides:       bundled(onnxruntime) = 1.28.2
Provides:       bundled(alsa-lib) = 1.2.12

%description
sherpa-onnx runs streaming and non-streaming speech recognition, text to
speech, speaker identification and more, entirely offline, using
Next-gen Kaldi models with ONNX Runtime. This package repackages the
official PyPI wheels (sherpa-onnx and sherpa-onnx-core) for the system
Python, with ONNX Runtime bundled.

%prep
sha256sum -c - <<EOF
%{sha_cp315}  %{SOURCE0}
%{sha_core}  %{SOURCE1}
%{sha_cp314}  %{SOURCE2}
EOF
%setup -q -c -T
unzip -q -j -o %{SOURCE0} 'sherpa_onnx-%{version}.dist-info/licenses/LICENSE'

%build
# Prebuilt wheels; nothing to build.

%install
case "%{python3_version_nodots}" in
  315) wheel=%{SOURCE0} ;;
  314) wheel=%{SOURCE2} ;;
  *) echo "No sherpa-onnx wheel bundled for Python %{python3_version}" >&2; exit 1 ;;
esac
install -d %{buildroot}%{python3_sitearch}
unzip -q -o "$wheel" -d %{buildroot}%{python3_sitearch}
unzip -q -o %{SOURCE1} -d %{buildroot}%{python3_sitearch}
cd %{buildroot}%{python3_sitearch}
# Installed by rpm, not pip: drop pip's uninstall manifest and say so
for d in sherpa_onnx-%{version}.dist-info sherpa_onnx_core-%{version}.dist-info; do
  rm -f "$d/RECORD"
  echo rpm > "$d/INSTALLER"
done
# The sherpa-onnx-cli entry point needs click etc.; not shipped
rm -f sherpa_onnx-%{version}.dist-info/entry_points.txt
chmod 0755 sherpa_onnx/lib/*.so sherpa_onnx.libs/*.so*
find . -type d -exec chmod 0755 {} +
find . -type f -name '*.py' -exec chmod 0644 {} +

%check
cd /
PYTHONPATH=%{buildroot}%{python3_sitearch} %{python3} -c \
  "import sherpa_onnx; print(sherpa_onnx.OnlineRecognizer, sherpa_onnx.__file__)"

%files
%license LICENSE
%{python3_sitearch}/sherpa_onnx/
%{python3_sitearch}/sherpa_onnx.libs/
%{python3_sitearch}/sherpa_onnx-%{version}.dist-info/
%{python3_sitearch}/sherpa_onnx_core-%{version}.dist-info/

%changelog
* Thu Dec 17 2026 Brent Holden - 2.0.4-1
- Initial package: official PyPI wheels (cp314 for Fedora 43/44, cp315 for
  Fedora 45), installed into the system site-packages
