"""
src/opensak/gui/dialogs/trip_stop_dialogs.py — small dialogs of the trip
planner's "My trip" tab: typing a coordinate as a stop, and choosing how to
travel, start and end before the stops are sorted (#1525).
"""

from __future__ import annotations

import html
from typing import Any, NamedTuple, Optional

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QVBoxLayout, QWidget,
)

from opensak import routing
from opensak.coords import format_coords, parse_coords
from opensak.db.trips import TripStop, point_stop
from opensak.gui.dialogs.widgets import clamp_dialog_height_to_screen
from opensak.gui.settings import get_settings
from opensak.gui.theme import hint_style
from opensak.lang import tr


class PointDialog(QDialog):
    """Name and coordinate of a stop that belongs to no cache."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(tr("trip_route_add_group"))
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._name = QLineEdit()
        self._name.setPlaceholderText(tr("trip_route_name_placeholder"))
        form.addRow(tr("settings_hp_name_label"), self._name)
        self._coord = QLineEdit()
        self._coord.setPlaceholderText(tr("coord_conv_placeholder"))
        self._coord.textChanged.connect(self._check)
        form.addRow(tr("trip_route_coord_label"), self._coord)
        layout.addLayout(form)
        self._hint = QLabel("")
        self._hint.setStyleSheet(hint_style())
        layout.addWidget(self._hint)
        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)
        clamp_dialog_height_to_screen(self, parent)
        self._check()

    def _parsed(self) -> Optional[tuple[float, float]]:
        text = self._coord.text().strip()
        try:
            return parse_coords(text) if text else None
        except Exception:
            return None

    def _check(self) -> None:
        coord = self._parsed()
        if coord is not None:
            self._hint.setText(f"✓  {format_coords(*coord, get_settings().coord_format)}")
        else:
            self._hint.setText(
                tr("settings_hp_coord_error") if self._coord.text().strip() else "")
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(coord is not None)

    def stop(self) -> Optional[TripStop]:
        coord = self._parsed()
        if coord is None:
            return None
        name = self._name.text().strip() or format_coords(*coord, get_settings().coord_format)
        return point_stop(name, *coord)


STRAIGHT = "straight"      # besides routing.MODES
_MODE_KEYS = {             # in the order of the list
    STRAIGHT: "trip_mode_straight",
    routing.CAR: "trip_mode_car",
    routing.BIKE: "trip_mode_bike",
    routing.FOOT: "trip_mode_foot",
}


def mode_text(mode: str) -> str:
    return tr(_MODE_KEYS[mode])


class SortChoice(NamedTuple):
    """Start and end: the index of a stop, or a point to add to the trip.
    *end* is None for a trip that may end anywhere, and for a round trip.
    *mode* is one of routing.MODES or STRAIGHT."""

    start: int | TripStop
    end: int | TripStop | None
    round_trip: bool
    mode: str


_ANYWHERE = "anywhere"
_START = "start"


class SortDialog(QDialog):
    """How to travel and where the trip starts and ends, for sorting its stops."""

    def __init__(self, stops: list[tuple[int, str]], points: list[TripStop],
                 start: int | TripStop, mode: str, parent: Optional[QWidget] = None):
        """*stops*: index and text of those that can be chosen; *points*: home
        points that aren't on the trip. *start*, one of these, is preselected,
        with the way back to it as the end."""
        super().__init__(parent)
        self.setWindowTitle(tr("trip_sort_title"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._mode = QComboBox()
        for value in _MODE_KEYS:
            self._mode.addItem(mode_text(value), value)
        self._mode.setCurrentIndex(max(0, self._mode.findData(mode)))
        self._mode.currentIndexChanged.connect(self._update_info)
        form.addRow(tr("trip_sort_mode"), self._mode)
        self._start = QComboBox()
        self._end = QComboBox()
        # By index: Qt compares Python objects in item data unreliably.
        self._start_values: list[Any] = []
        self._end_values: list[Any] = []
        self._add(self._end, self._end_values, tr("trip_sort_end_start"), _START)
        self._add(self._end, self._end_values, tr("trip_sort_end_anywhere"), _ANYWHERE)
        for combo, values in ((self._start, self._start_values), (self._end, self._end_values)):
            for point in points:
                self._add(combo, values, f"🏠 {point.name}", point)
            for index, text in stops:
                self._add(combo, values, text, index)
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(32)
        self._start.setCurrentIndex(self._start_values.index(start))
        form.addRow(tr("trip_sort_start"), self._start)
        form.addRow(tr("trip_sort_end"), self._end)
        layout.addLayout(form)
        self._info = QLabel()
        self._info.setWordWrap(True)
        self._info.setStyleSheet(hint_style())
        layout.addWidget(self._info)
        # The routing server's terms ask for both links.
        credit = (  # i18n: ignore — the credit as the licence words it
            '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>'
            ' (ODbL), FOSSGIS, OSRM · <a href="https://www.openstreetmap.org/fixthemap">'
            f'{html.escape(tr("trip_sort_fix_map"))}</a>')
        self._credit = QLabel(credit)
        self._credit.setOpenExternalLinks(True)
        layout.addWidget(self._credit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._update_info()
        clamp_dialog_height_to_screen(self, parent)

    @staticmethod
    def _add(combo: QComboBox, values: list[Any], text: str, value: Any) -> None:
        combo.addItem(text)
        values.append(value)

    def _update_info(self) -> None:
        road = self._mode.currentData() != STRAIGHT
        self._info.setText(
            tr("trip_sort_info_road", server=routing.server_name(), max=routing.MAX_PLACES)
            if road else tr("trip_sort_info"))
        self._credit.setVisible(road)

    def choice(self) -> SortChoice:
        mode = self._mode.currentData()
        start = self._start_values[self._start.currentIndex()]
        end = self._end_values[self._end.currentIndex()]
        if end == _START or end == start:
            return SortChoice(start, None, True, mode)
        return SortChoice(start, None if end == _ANYWHERE else end, False, mode)
