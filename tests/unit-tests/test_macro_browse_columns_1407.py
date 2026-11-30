"""tests/unit-tests/test_macro_browse_columns_1407.py — Browse OpenSAK-Macros columns (#1407).

A macro with a long network list made the Permissions column as wide as its
text, so the stretched Name column shrank to a few characters, and no column
could be dragged wider (all were ResizeToContents).
"""

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QHeaderView

import opensak.gui.dialogs.macro_repository as mr
from opensak.macro import repository as repo

from tests.macro_index_data import _index_data

LONG_NAME = "Find parking spots near the cache and along the route back home"
HOSTS = ["overpass-api.de", "maps.mail.ru", "overpass.private.coffee",
         "api.opentopodata.org", "api.open-meteo.com", "nominatim.openstreetmap.org",
         "tile.openstreetmap.org", "router.project-osrm.org"]


@pytest.fixture(autouse=True)
def _english():
    from opensak.lang import load_language
    load_language("en")


@pytest.fixture
def browse(qtbot):
    data = _index_data()
    data["macros"][0].update(name=LONG_NAME, permissions=["write", "open"], network=HOSTS)
    d = mr.MacroBrowseDialog(repo.parse_index(data), 5, installed=dict,
                             install=MagicMock(return_value=False), update=MagicMock())
    qtbot.addWidget(d)
    d.show()
    qtbot.waitExposed(d)
    return d


def test_name_column_shows_the_whole_name(browse):
    tree = browse._tree
    needed = tree.fontMetrics().horizontalAdvance(LONG_NAME)
    assert tree.columnWidth(mr.B_NAME) >= needed


def test_long_permissions_are_capped_and_in_the_tooltip(browse):
    tree = browse._tree
    assert tree.columnWidth(mr.B_PERMISSIONS) <= mr._MAX_PERMISSIONS_WIDTH
    item = tree.topLevelItem(0)
    assert item is not None
    assert all(host in item.toolTip(mr.B_PERMISSIONS) for host in HOSTS)


def test_user_can_resize_columns_and_reload_keeps_the_width(browse):
    tree = browse._tree
    header = tree.header()
    for col in range(tree.columnCount()):
        assert header.sectionResizeMode(col) == QHeaderView.ResizeMode.Interactive
    tree.setColumnWidth(mr.B_NAME, 400)
    browse.reload()
    assert tree.columnWidth(mr.B_NAME) == 400

