"""Interface translation (gettext, domain "citeline").

Modules do ``from citeline.i18n import _, ngettext, N_``. The functions look
the message up when called, so strings translated at display time follow
whatever init() (or a test) installed. Module-level constants must not call
_() at import time: mark them with N_() and translate them where they are
shown.
"""

import gettext
import locale
import os
import sys

DOMAIN = "citeline"

_translation: gettext.NullTranslations = gettext.NullTranslations()


def _candidate_dirs() -> list:
    """Where the compiled catalogs (<dir>/<lang>/LC_MESSAGES/citeline.mo) may be."""
    package = os.path.dirname(os.path.abspath(__file__))
    dirs = []
    env = os.environ.get("CITELINE_LOCALEDIR")
    if env:
        dirs.append(env)
    # <prefix>/lib/citeline/citeline (Flatpak) or
    # <prefix>/lib/python3.X/site-packages/citeline (RPM, deb, pip)
    for up in (3, 4):
        prefix = package
        for _level in range(up):
            prefix = os.path.dirname(prefix)
        dirs.append(os.path.join(prefix, "share", "locale"))
    dirs += ["/app/share/locale", os.path.join(sys.prefix, "share", "locale"), "/usr/share/locale"]
    seen, unique = set(), []
    for d in dirs:
        d = os.path.normpath(d)
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def find_localedir():
    """The first directory holding any citeline catalog, or None (a source checkout)."""
    for d in _candidate_dirs():
        try:
            langs = os.listdir(d)
        except OSError:
            continue
        for lang in langs:
            if os.path.isfile(os.path.join(d, lang, "LC_MESSAGES", DOMAIN + ".mo")):
                return d
    return None


def init(localedir=None) -> gettext.NullTranslations:
    """Load the user's language (LANGUAGE, LC_ALL, LC_MESSAGES, LANG); English if none."""
    localedir = localedir or find_localedir()
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass  # an unsupported locale: stay in C, still untranslated English
    if localedir is not None:
        # For C code that looks the domain up itself (harmless otherwise;
        # missing on some platforms).
        try:
            locale.bindtextdomain(DOMAIN, localedir)
        except (AttributeError, OSError, locale.Error):
            pass
    install(gettext.translation(DOMAIN, localedir=localedir, fallback=True))
    return _translation


def install(translation: gettext.NullTranslations) -> None:
    """Use translation for every _()/ngettext() from now on (tests install fakes)."""
    global _translation
    _translation = translation


def _(message: str) -> str:
    """The translation of message in the current language."""
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, n: int) -> str:
    """The translation of singular/plural for the count n."""
    return _translation.ngettext(singular, plural, n)


def N_(message: str) -> str:
    """Mark message for translation without translating it (translate where shown)."""
    return message
