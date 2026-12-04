"""tests/unit-tests/test_macro_browse_updated_1437.py — Updated column in Browse OpenSAK-Macros (#1437).

The browser showed each macro's version but not when it was last published,
so new and updated macros were hard to find. It now has a sortable Updated
column (the index's ``updated``, else the newest version's ``published``).
"""

import copy
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Qt

import opensak.gui.dialogs.macro_repository as mr
from opensak.macro import repository as repo

from tests.macro_index_data import _index_data


@pytest.fixture(autouse=True)
def _english():
    from opensak.lang import load_language
    load_language("en")


def _data() -> dict:
    """Three macros: updated in November, in December, and one without
    ``updated`` whose newest version was published in October."""
    data = _index_data()
    first = data["macros"][0]
    first["updated"] = "2026-11-20T08:00:00Z"
    newest = copy.deepcopy(first)
    newest.update(id="newest", folder="macros/newest", name="Newest",
                  updated="2026-12-02T17:30:00Z")
    oldest = copy.deepcopy(first)
    del oldest["updated"]
    oldest.update(id="oldest", folder="macros/oldest", name="Oldest")
    oldest["versions"][0]["published"] = "2026-10-05T12:00:00Z"
    data["macros"] += [newest, oldest]
    return data


@pytest.fixture
def browse(qtbot):
    d = mr.MacroBrowseDialog(repo.parse_index(_data()), 5, installed=dict,
                             install=MagicMock(return_value=False), update=MagicMock())
    qtbot.addWidget(d)
    return d


def _column(tree, col: int) -> list[str]:
    items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    return [item.text(col) for item in items if item is not None]


def test_updated_column_has_a_header(browse):
    header = browse._tree.headerItem()
    assert header is not None
    assert header.text(mr.B_UPDATED) == "Updated"


def test_updated_column_shows_the_date(browse):
    tree = browse._tree
    dates = dict(zip(_column(tree, mr.B_NAME), _column(tree, mr.B_UPDATED)))
    assert dates == {"Roadsheet": "2026-11-20", "Newest": "2026-12-02",
                     "Oldest": "2026-10-05"}


def test_tooltip_has_the_full_timestamp(browse):
    tree = browse._tree
    item = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).text(mr.B_NAME) == "Newest")
    assert item.toolTip(mr.B_UPDATED) == "2026-12-02T17:30:00Z"


def test_sorting_by_updated_puts_the_newest_first(browse):
    tree = browse._tree
    tree.sortByColumn(mr.B_UPDATED, Qt.SortOrder.DescendingOrder)
    assert _column(tree, mr.B_NAME) == ["Newest", "Roadsheet", "Oldest"]
    tree.sortByColumn(mr.B_UPDATED, Qt.SortOrder.AscendingOrder)
    assert _column(tree, mr.B_NAME) == ["Oldest", "Roadsheet", "Newest"]


def test_unknown_date_is_empty():
    assert mr.updated_at(repo.IndexMacro(id="x", name="X")) == ""
