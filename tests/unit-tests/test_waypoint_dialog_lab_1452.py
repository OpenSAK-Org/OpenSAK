# tests/unit-tests/test_waypoint_dialog_lab_1452.py
"""Issue #1452: Edit cache on an Adventure Lab cache.

The dialog chose "Custom Waypoint" mode for every code not starting with
"GC". A Lab Cache ("LC…") therefore showed "Parking Area" as its type, and
Save wrote that type back, cleared container/D/T and reset found.
"""

from types import SimpleNamespace

import pytest
from unittest.mock import MagicMock

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QComboBox, QDialog

from opensak.gui.dialogs import waypoint_dialog as wpd
from opensak.gui.dialogs.waypoint_dialog import (
    WaypointDialog, _select_or_add, is_custom_waypoint,
)
from opensak.utils.types import CoordFormat


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    m = MagicMock()
    m.coord_format = CoordFormat.DMM
    monkeypatch.setattr(wpd, "get_settings", lambda: m)
    return m


@pytest.fixture
def warn(monkeypatch):
    mock = MagicMock()
    monkeypatch.setattr(wpd.QMessageBox, "warning", mock)
    return mock


def _lab(gc_code="LCQTPS01", cache_type="Lab Cache", container="Virtual"):
    return SimpleNamespace(
        gc_code=gc_code, name="Geocaching in Oberursel : S1 Funde / Finds",
        cache_type=cache_type, container=container, parent_gc_code=None,
        difficulty=1.0, terrain=1.0, latitude=50.2026, longitude=8.57765,
        placed_by="igda", country="Germany", state="Hessen",
        short_description=None, long_description=None, encoded_hints=None,
        available=True, archived=False, premium_only=False, locked=False,
        found=True, dnf=False, first_to_find=False,
    )


class TestIsCustomWaypoint:
    @pytest.mark.parametrize("code, cache_type, expected", [
        ("LCQTPS01", "Lab Cache",         False),
        ("OC1234",   "Traditional Cache", False),
        ("GC12345",  "Traditional Cache", False),
        ("GC12345",  "Waypoint",          False),
        ("CW001",    "Parking Area",      True),
        ("CW002",    "Hotel/POI",         True),
    ])
    def test_decided_by_type(self, code, cache_type, expected):
        cache = SimpleNamespace(gc_code=code, cache_type=cache_type)
        assert is_custom_waypoint(cache) is expected  # type: ignore[arg-type]


class TestEditLabCache:
    def test_opens_as_geocache_with_lab_type(self, qtbot):
        dlg = WaypointDialog(cache=_lab())
        qtbot.addWidget(dlg)
        assert dlg._is_custom is False
        assert dlg._radio_geocache.isChecked()
        assert dlg._gc_code.text() == "LCQTPS01"
        assert dlg._cache_type_gc.currentText() == "Lab Cache"
        assert dlg._container.currentText() == "Virtual"

    def test_save_unchanged_keeps_cache_data(self, qtbot, warn):
        dlg = WaypointDialog(cache=_lab())
        qtbot.addWidget(dlg)
        dlg._validate_and_accept()
        warn.assert_not_called()
        assert dlg.result() == QDialog.DialogCode.Accepted

        data = dlg.get_data()
        assert data["gc_code"] == "LCQTPS01"
        assert data["cache_type"] == "Lab Cache"
        assert data["container"] == "Virtual"
        assert data["difficulty"] == 1.0
        assert data["terrain"] == 1.0
        assert data["found"] is True
        assert data["parent_gc_code"] is None

    def test_mixed_case_code_kept_as_stored(self, qtbot):
        # Upper-casing "LChCet01" made the caller's lookup miss the row.
        dlg = WaypointDialog(cache=_lab(gc_code="LChCet01"))
        qtbot.addWidget(dlg)
        assert dlg.get_data()["gc_code"] == "LChCet01"

    def test_unknown_type_is_kept(self, qtbot):
        dlg = WaypointDialog(cache=_lab(gc_code="GC12345", cache_type="Groundspeak Lost and Found Celebration"))
        qtbot.addWidget(dlg)
        assert dlg.get_data()["cache_type"] == "Groundspeak Lost and Found Celebration"

    def test_new_cache_still_needs_gc_code(self, qtbot, warn):
        dlg = WaypointDialog()
        qtbot.addWidget(dlg)
        dlg._name.setText("New")
        dlg._gc_code.setText("LCQTPS01")
        dlg._validate_and_accept()
        warn.assert_called_once()


class TestEditCustomWaypoint:
    def test_still_opens_as_custom(self, qtbot):
        cache = _lab(gc_code="CW001", cache_type="Parking Area", container=None)
        dlg = WaypointDialog(cache=cache)
        qtbot.addWidget(dlg)
        assert dlg._is_custom is True
        assert dlg._cache_type_cw.currentText() == "Parking Area"
        assert dlg.get_data()["cache_type"] == "Parking Area"


class TestSelectOrAdd:
    def test_existing_value_selected_without_adding(self, qtbot):
        combo = QComboBox()
        qtbot.addWidget(combo)
        combo.addItems(["A", "B"])
        _select_or_add(combo, "B")
        assert combo.currentText() == "B"
        assert combo.count() == 2

    def test_missing_value_added(self, qtbot):
        combo = QComboBox()
        qtbot.addWidget(combo)
        combo.addItems(["A", "B"])
        _select_or_add(combo, "C")
        assert combo.currentText() == "C"

    def test_empty_value_leaves_selection(self, qtbot):
        combo = QComboBox()
        qtbot.addWidget(combo)
        combo.addItems(["A", "B"])
        _select_or_add(combo, None)
        assert combo.currentText() == "A"
