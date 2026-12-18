"""SectionsButton: a menu of the script's headings for jumping between sections."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gtk, Pango  # noqa: E402

from citeline.i18n import _  # noqa: E402

INDENT_PX = 14  # per heading level below the top one


class SectionsButton(Gtk.MenuButton):
    """Menu button listing sections; hidden when the script has no headings.

    on_chosen(index) is called when the user picks one.
    """

    def __init__(self, on_chosen) -> None:
        super().__init__(icon_name="view-list-symbolic", tooltip_text=_("Sections (PgUp/PgDn)"))
        self.on_chosen = on_chosen
        self._titles: list = []
        self.list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.list_box.add_css_class("navigation-sidebar")
        self.list_box.connect("row-activated", self._on_row_activated)
        scrolled = Gtk.ScrolledWindow(child=self.list_box, propagate_natural_height=True,
                                      propagate_natural_width=True, max_content_height=420,
                                      hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.popover = Gtk.Popover(child=scrolled)
        self.set_popover(self.popover)
        self.set_visible(False)

    def set_sections(self, sections) -> None:
        """Show these markup.Section entries (no-op if unchanged)."""
        titles = [(s.title, s.level) for s in sections]
        if titles == self._titles:
            return
        self._titles = titles
        while (row := self.list_box.get_row_at_index(0)) is not None:
            self.list_box.remove(row)
        top = min((level for _t, level in titles), default=1)
        for title, level in titles:
            label = Gtk.Label(label=title, xalign=0.0, max_width_chars=40,
                              ellipsize=Pango.EllipsizeMode.END)
            label.set_margin_start(6 + INDENT_PX * (level - top))
            label.set_margin_end(6)
            if level == top:
                label.add_css_class("heading")
            self.list_box.append(label)
        self.set_visible(bool(titles))

    @property
    def titles(self) -> list:
        return [t for t, _level in self._titles]

    def choose(self, index: int) -> None:
        """Pick section index, as a click on its row would."""
        self.popover.popdown()
        if self.on_chosen:
            self.on_chosen(index)

    def _on_row_activated(self, _list_box, row) -> None:
        self.choose(row.get_index())
