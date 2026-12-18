"""The About dialog, like Airway's: libadwaita's AboutDialog, whose Credits
and Legal pages slide in within one fixed-size window."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from citeline import __version__  # noqa: E402
from citeline.i18n import N_, _  # noqa: E402

APP_ID = "io.github.brent_holden.Citeline"
WEBSITE = "https://github.com/brent-holden/citeline"
COMMENTS = N_("Scroll a script at your reading speed, from a prompter that drops down from the "
            "top of the screen, near your camera. It can follow your voice, scroll only while "
            "you talk, and take orders from a phone.")


def build_about() -> Adw.AboutDialog:
    about = Adw.AboutDialog(
        application_name="Citeline",
        application_icon=APP_ID,
        version=__version__,
        comments=_(COMMENTS),
        website=WEBSITE,
        issue_url=f"{WEBSITE}/issues",
        license_type=Gtk.License.MIT_X11,
        copyright="© 2026 Brent Holden and Citeline contributors",
        developers=["Brent Holden", "Claude (Anthropic)"],
    )
    # Translators: your name(s), one per line, e.g. "Jane Doe <jane@example.com>"
    credits = _("translator-credits")
    if credits != "translator-credits":
        about.set_translator_credits(credits)
    about.add_credit_section(
        _("Speech recognition"),
        ["sherpa-onnx by the k2-fsa project (Apache-2.0) https://github.com/k2-fsa/sherpa-onnx"],
    )
    from citeline.speech.model import models_dir
    about.add_legal_section(
        _("Speech models"), None, Gtk.License.CUSTOM,
        _("Voice follow downloads a speech model for your language when you ask for it, from "
          "the sherpa-onnx project's releases. Each model keeps the license its authors gave it; "
          "see its folder in {folder}.").format(folder=models_dir()),
    )
    return about


def show_about(parent: Gtk.Widget | None = None) -> Adw.AboutDialog:
    """Over parent when given (a visible window), else in a window of its own."""
    about = build_about()
    about.present(parent)
    return about
