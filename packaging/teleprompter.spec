%global app_id io.github.brent_holden.Teleprompter

Name:           teleprompter
Version:        0.1.0
Release:        1%{?dist}
Summary:        Scroll a script at your reading speed

License:        MIT
URL:            https://github.com/brent-holden/teleprompter
Source0:        %{name}-%{version}.tar.gz

BuildArch:       noarch

BuildRequires:  python3-devel
BuildRequires:  python3-gobject
BuildRequires:  gtk4
BuildRequires:  libadwaita
BuildRequires:  gobject-introspection
BuildRequires:  python3-pytest
BuildRequires:  desktop-file-utils
BuildRequires:  libappstream-glib

Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
# cairo-1.0.typelib, which the Gtk bindings import; only a weak dep otherwise
Requires:       gobject-introspection

%description
A teleprompter for recording videos and presenting, inspired by Textream
for macOS. Paste or open a script, then read it while it scrolls at a
steady words-per-minute rate you can adjust on the fly with the slider or
the arrow keys. Includes fullscreen mode, a 3-second countdown,
click-to-jump within the script, and horizontal/vertical flip for
beam-splitter mirror rigs.

%prep
%autosetup -n %{name}-%{version}

%build
# Pure Python; nothing to compile.

%install
install -d %{buildroot}%{python3_sitelib}
cp -a teleprompter %{buildroot}%{python3_sitelib}/
install -Dpm0755 packaging/teleprompter.sh %{buildroot}%{_bindir}/teleprompter
install -Dpm0644 data/%{app_id}.desktop %{buildroot}%{_datadir}/applications/%{app_id}.desktop
install -Dpm0644 data/%{app_id}.metainfo.xml %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
install -Dpm0644 data/%{app_id}.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg

%check
# Core logic runs headless; GTK-dependent tests skip without a display
# (CI runs them under Xvfb).
%{python3} -m pytest -v
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
appstream-util validate-relax --nonet %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml

%files
%license LICENSE
%doc README.md
%{_bindir}/teleprompter
%{python3_sitelib}/teleprompter/
%{_datadir}/applications/%{app_id}.desktop
%{_metainfodir}/%{app_id}.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg

%changelog
* Thu Dec 17 2026 Brent Holden - 0.1.0-1
- Initial package: adjustable-speed auto-scroll, editor, fullscreen,
  countdown, flip for mirror rigs, persistent settings
