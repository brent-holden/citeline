"""SectionsButton: the prompter's menu of headings (display-gated)."""

import pytest

from tests.display_check import have_display  # noqa: E402

if not have_display():
    pytest.skip("no display", allow_module_level=True)

from teleprompter.sections_menu import INDENT_PX, SectionsButton  # noqa: E402


class Section:
    def __init__(self, title, level):
        self.title, self.level = title, level


def labels(button):
    out = []
    i = 0
    while (row := button.list_box.get_row_at_index(i)) is not None:
        out.append(row.get_child())
        i += 1
    return out


def test_hidden_until_there_are_sections():
    b = SectionsButton(lambda i: None)
    assert not b.get_visible() and b.titles == []
    b.set_sections([Section("Intro", 1)])
    assert b.get_visible() and b.titles == ["Intro"]
    b.set_sections([])
    assert not b.get_visible() and labels(b) == []


def test_rows_are_indented_by_level_relative_to_the_top():
    b = SectionsButton(lambda i: None)
    b.set_sections([Section("Part", 2), Section("Detail", 3), Section("Deeper", 4),
                    Section("Next part", 2)])
    rows = labels(b)
    assert [r.get_label() for r in rows] == ["Part", "Detail", "Deeper", "Next part"]
    assert [r.get_margin_start() for r in rows] == [6, 6 + INDENT_PX, 6 + 2 * INDENT_PX, 6]
    assert [r.has_css_class("heading") for r in rows] == [True, False, False, True]


def test_replacing_sections_rebuilds_the_rows():
    b = SectionsButton(lambda i: None)
    b.set_sections([Section("A", 1), Section("B", 1)])
    b.set_sections([Section("C", 1)])
    assert [r.get_label() for r in labels(b)] == ["C"]


def test_same_sections_are_a_no_op():
    b = SectionsButton(lambda i: None)
    b.set_sections([Section("A", 1), Section("B", 2)])
    first = labels(b)
    b.set_sections([Section("A", 1), Section("B", 2)])
    assert labels(b) == first                    # same widgets: nothing rebuilt
    b.set_sections([Section("A", 1), Section("B", 1)])   # level changed: rebuilt
    assert labels(b) != first


def test_activating_a_row_reports_its_index():
    chosen = []
    b = SectionsButton(chosen.append)
    b.set_sections([Section("A", 1), Section("B", 1), Section("C", 1)])
    b.list_box.emit("row-activated", b.list_box.get_row_at_index(2))
    b.choose(0)
    assert chosen == [2, 0]


def test_choose_without_a_callback_is_harmless():
    b = SectionsButton(None)
    b.set_sections([Section("A", 1)])
    b.choose(0)
