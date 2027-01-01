"""
src/opensak/gui/dialogs/trip_tab.py — "My trip" tab of the trip planner (#1525).

Shows the current saved trip (db/trips.py): its caches and waypoints in the
order they are visited. The functions at the top are shared with the main
window, which adds to the trip from the cache list, the details and the menu.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from PySide6.QtCore import QItemSelectionModel, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu, QProgressDialog, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from opensak import routing
from opensak.db import trips
from opensak.db.trips import AddResult, Trip, TripBook, TripStop, point_stop
from opensak.geodesy import distance_km
from opensak.gui.dialogs.trip_stop_dialogs import (
    STRAIGHT, PointDialog, SortChoice, SortDialog, mode_text,
)
from opensak.gui.icon import OpenSAKMessageBox as QMessageBox
from opensak.gui.settings import get_settings, sort_home_points
from opensak.gui.theme import hint_style
from opensak.lang import tr
from opensak.settings_store import get_store

logger = logging.getLogger(__name__)

_AUTO_PARKING_KEY = "trip.add_parking"
_TRAVEL_MODE_KEY = "trip.travel_mode"
# Ask before adding more caches than this at once: more likely a forgotten
# filter than a trip.
CONFIRM_ABOVE = 100
# What the settings return as the centre point before one is set.
_UNSET_CENTRE = (55.6761, 12.5683)


# ── Shared with the main window ───────────────────────────────────────────────

def auto_parking() -> bool:
    """Whether a cache's parking area is added instead of the cache."""
    return bool(get_store().get(_AUTO_PARKING_KEY, True))


def set_auto_parking(on: bool) -> None:
    get_store().set(_AUTO_PARKING_KEY, on)


def travel_mode() -> str:
    """How the user travels: one of routing.MODES or STRAIGHT, which is the
    default because it sends nothing to a server."""
    mode = get_store().get(_TRAVEL_MODE_KEY, STRAIGHT)
    return mode if mode in routing.MODES else STRAIGHT


def result_text(trip: Trip, result: AddResult) -> str:
    """What was added to *trip*, for the status bar."""
    parts = [tr("trip_added_msg", caches=result.caches, waypoints=result.waypoints,
                trip=trip.name)]
    if result.already:
        parts.append(tr("trip_added_already", count=result.already))
    if result.over_limit:
        parts.append(tr("trip_added_limit", count=result.over_limit, max=trips.MAX_STOPS))
    return " ".join(parts)


def save_book(parent: Optional[QWidget], book: TripBook) -> bool:
    """Store *book*; tells the user when that failed."""
    if trips.save(book):
        return True
    QMessageBox.critical(parent, tr("error"), tr("trip_save_failed"))
    return False


def add_caches(parent: Optional[QWidget], gc_codes: Iterable[str]) -> Optional[str]:
    """Add caches to the current trip, making one if there is none.
    The text to show, or None if the user said no or nothing was saved."""
    codes = list(gc_codes)
    if len(codes) > CONFIRM_ABOVE:
        reply = QMessageBox.question(
            parent, tr("trip_dialog_title"), tr("trip_add_many_msg", count=len(codes)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return None
    book = trips.load()
    trip = book.current_or_new(tr("trip_default_name"))
    result = trip.add_caches(codes, auto_parking())
    return result_text(trip, result) if save_book(parent, book) else None


def add_waypoints(parent: Optional[QWidget], stops: Iterable[TripStop]) -> Optional[str]:
    """As add_caches(), for waypoint stops."""
    book = trips.load()
    trip = book.current_or_new(tr("trip_default_name"))
    result = trip.add_waypoints(stops)
    return result_text(trip, result) if save_book(parent, book) else None


# What to do once the distances are there: trip id, its stops now, the stops to
# sort, and the choice with start and end as indexes into these.
_Plan = tuple[str, list[TripStop], list[TripStop], SortChoice]


class _RoadWorker(QThread):
    """Fetches the distances between places."""

    fetched = Signal(object)    # routing.RoadDistances
    failed = Signal(object)     # routing.RoutingError

    # Until they are done: a request can't be interrupted, and the planner
    # may be closed before the answer comes.
    _running: set["_RoadWorker"] = set()

    def __init__(self, mode: str, places: list[tuple[float, float]]):
        super().__init__()
        self._mode = mode
        self._places = places

    def launch(self) -> None:
        self._running.add(self)
        self.finished.connect(self._done)
        self.start()

    def _done(self) -> None:
        self._running.discard(self)

    def run(self) -> None:
        try:
            distances = routing.fetch(self._mode, self._places, self.isInterruptionRequested)
        except routing.RoutingError as exc:
            self.failed.emit(exc)
        else:
            self.fetched.emit(distances)


def _centre_stop() -> Optional[TripStop]:
    """The current centre point, or None if it was never set."""
    s = get_settings()
    active = s.get_active_home()
    lat, lon = s.home_lat, s.home_lon
    if active is None and not s.active_home_name and (lat, lon) == _UNSET_CENTRE:
        return None
    if not lat or not lon:
        return None
    return point_stop(s.active_home_name or tr("trip_my_add_home"), lat, lon)


def _home_stops() -> list[TripStop]:
    """The saved home points as stops."""
    return [point_stop(p.name, p.lat, p.lon) for p in sort_home_points(get_settings().home_points)]


# ── Tab ───────────────────────────────────────────────────────────────────────

class TripStopsTab(QWidget):
    """The current trip's stops, with buttons to add, order and remove them."""

    changed = Signal()      # the trip, or which one is shown, changed
    user_sort_written = Signal()    # the caches' UserSort changed

    def __init__(self, list_caches: list, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._list_caches = list_caches     # the cache list's current view
        self._book = TripBook()
        self._caches: dict[str, Any] = {}   # by GC code, those in the database
        self._length_km = 0.0
        self._by_road = False       # the distances shown are not straight lines
        # While distances are fetched:
        self._progress: Optional[QProgressDialog] = None
        self._plan: Optional[_Plan] = None
        self._worker: Optional[_RoadWorker] = None
        # (trip id, stops before, stops after) of the last sort, to undo it.
        self._sorted: Optional[tuple[str, list[TripStop], list[TripStop]]] = None
        self._setup_ui()
        self.reload()

    # ── What the dialog exports and shows on the map ──────────────────────────

    def stops(self) -> list[TripStop]:
        trip = self._book.current
        return trip.stops if trip else []

    def caches(self) -> list:
        """The trip's caches in trip order, without missing ones."""
        trip = self._book.current
        codes = trip.cache_codes() if trip else []
        return [self._caches[code] for code in codes if code in self._caches]

    def positions(self) -> dict[str, int]:
        """The caches' stop numbers, for the export (Trip.cache_positions)."""
        trip = self._book.current
        return trip.cache_positions() if trip else {}

    def waypoints(self) -> list[TripStop]:
        """The stops that aren't caches: waypoints and points."""
        return [s for s in self.stops() if not s.is_cache]

    def route(self) -> list[dict]:
        """The stops for the map's numbers and line."""
        trip = self._book.current
        return trips.route_points(trip) if trip else []

    def summary(self) -> str:
        # Without the parking areas: they count as their cache.
        waypoints = sum(1 for s in self.stops() if not s.stands_for_cache)
        if self._by_road:
            return tr("trip_my_summary_road", caches=len(self.caches()),
                      waypoints=waypoints, mode=mode_text(travel_mode()),
                      distance=self._distance_text(self._length_km))
        return tr("trip_my_summary", caches=len(self.caches()), waypoints=waypoints,
                  distance=self._distance_text(self._length_km))

    @staticmethod
    def _distance_text(km: float) -> str:
        miles = get_settings().use_miles
        return f"{km * (0.621371 if miles else 1.0):.1f} {'mi' if miles else 'km'}"

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        trip_row = QHBoxLayout()
        trip_row.addWidget(QLabel(tr("trip_my_label")))
        self._combo = QComboBox()
        self._combo.setMinimumWidth(200)
        self._combo.activated.connect(self._on_trip_picked)
        trip_row.addWidget(self._combo)
        self._btn_new = self._button(trip_row, tr("trip_my_new"), self._new_trip)
        self._btn_rename = self._button(trip_row, tr("trip_my_rename"), self._rename_trip)
        self._btn_delete = self._button(trip_row, tr("custom_btn_delete"), self._delete_trip)
        trip_row.addStretch()
        layout.addLayout(trip_row)

        parking_row = QHBoxLayout()
        self._chk_parking = QCheckBox(tr("trip_auto_parking"))
        self._chk_parking.setToolTip(tr("trip_auto_parking_tooltip"))
        self._chk_parking.setChecked(auto_parking())
        self._chk_parking.toggled.connect(self._on_parking_toggled)
        parking_row.addWidget(self._chk_parking)
        parking_row.addStretch()
        self._btn_user_sort = self._button(
            parking_row, tr("trip_user_sort_btn"), self._write_user_sort,
            tr("trip_user_sort_tooltip", column=tr("col_user_sort")))
        layout.addLayout(parking_row)

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels([
            "#", tr("search_gc_label"), tr("col_name"), tr("col_type"), tr("trip_col_leg"),
        ])
        header = self._table.horizontalHeader()
        # Not ResizeToContents: it measures every row again for each cell that
        # is replaced, which takes a minute for a long trip. See _fill_table().
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(22)
        # Gives way to the texts below it, so the buttons stay in view.
        self._table.setMinimumHeight(150)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self._table, 1)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setStyleSheet(hint_style())
        layout.addWidget(self._note)

        row = QHBoxLayout()
        self._btn_add = QPushButton(tr("trip_my_add"))
        menu = QMenu(self._btn_add)
        self._act_add_list = menu.addAction(
            tr("trip_my_add_list", count=len(self._list_caches)))
        self._act_add_list.triggered.connect(lambda: self._add_from_list(False))
        flagged = sum(1 for c in self._list_caches if getattr(c, "user_flag", False))
        self._act_add_flagged = menu.addAction(tr("trip_my_add_flagged", count=flagged))
        self._act_add_flagged.triggered.connect(lambda: self._add_from_list(True))
        menu.addSeparator()
        self._menu_home = menu.addMenu(tr("trip_my_add_home"))
        self._menu_home.aboutToShow.connect(self._fill_home_menu)
        self._act_add_point = menu.addAction(tr("trip_my_add_coord"))
        self._act_add_point.triggered.connect(self._add_coordinate)
        menu.addSeparator()
        self._act_add_parking = menu.addAction(tr("trip_my_add_parking"))
        self._act_add_parking.triggered.connect(self._use_parking)
        self._act_add_list.setEnabled(bool(self._list_caches))
        self._act_add_flagged.setEnabled(flagged > 0)
        self._btn_add.setMenu(menu)
        row.addWidget(self._btn_add)
        self._btn_up = self._button(row, "▲", lambda: self._move(-1), tr("trip_route_btn_up"))
        self._btn_down = self._button(row, "▼", lambda: self._move(1), tr("trip_route_btn_down"))
        self._btn_up.setMaximumWidth(36)
        self._btn_down.setMaximumWidth(36)
        self._btn_remove = self._button(row, tr("trip_my_remove"), self._remove_selected)
        self._btn_clear = self._button(row, tr("trip_route_btn_clear"), self._clear)
        self._btn_sort = self._button(row, tr("trip_sort_btn"), self._sort)
        self._btn_undo = self._button(row, tr("macro_act_undo"), self._undo_sort)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setMinimumHeight(self._status.fontMetrics().height())
        row.addStretch()
        layout.addLayout(row)
        layout.addWidget(self._status)

    @staticmethod
    def _button(row: QHBoxLayout, text: str, slot, tooltip: str = "") -> QPushButton:
        button = QPushButton(text)
        button.setToolTip(tooltip)
        button.clicked.connect(lambda: slot())
        row.addWidget(button)
        return button

    # ── Display ───────────────────────────────────────────────────────────────

    def reload(self) -> None:
        """Read the trips again, e.g. after the main window added to one."""
        self._book = trips.load()
        current = self._book.current
        self._combo.clear()
        for trip in self._book.trips:
            self._combo.addItem(trip.name, trip.id)
        if current is not None:
            self._combo.setCurrentIndex(self._combo.findData(current.id))
        self._combo.setEnabled(current is not None)
        self._caches = trips.load_caches(current.cache_codes()) if current else {}
        self._fill_table()
        self._update_note()
        self._update_buttons()
        self.changed.emit()

    def _coords(self, stop: TripStop) -> Optional[tuple[float, float]]:
        if stop.is_cache:
            cache = self._caches.get(stop.gc_code)
            if cache is None:
                return None
            from opensak.gps.garmin import _effective_coords
            lat, lon = _effective_coords(cache)
        else:
            lat, lon = stop.lat, stop.lon   # type: ignore[assignment]
        return None if lat is None or lon is None else (lat, lon)

    def _legs(self, places: list[tuple[float, float]]) -> list[float]:
        """The distances from place to place: by road if all of them are
        known for the way to travel, else straight lines."""
        pairs = list(zip(places, places[1:]))
        mode = travel_mode()
        road = [routing.known_km(mode, a, b) for a, b in pairs]
        known = [km for km in road if km is not None]
        self._by_road = mode != STRAIGHT and bool(pairs) and len(known) == len(pairs)
        return known if self._by_road else [distance_km(*a, *b) for a, b in pairs]

    def _fill_table(self) -> None:
        stops = self.stops()
        coords = [self._coords(s) for s in stops]
        legs = self._legs([c for c in coords if c is not None])
        self._length_km = sum(legs)
        next_leg = iter(legs)
        started = False
        self._table.setRowCount(len(stops))
        for row, stop in enumerate(stops):
            leg = ""
            if coords[row] is not None:
                if started:
                    leg = self._distance_text(next(next_leg))
                started = True
            cache = self._caches.get(stop.gc_code) if stop.stands_for_cache else None
            missing = stop.stands_for_cache and cache is None
            label = f"[{stop.prefix}] {stop.name}" if stop.prefix else stop.name
            if stop.is_parking:
                name = f"{cache.name or ''} — {label}" if cache is not None else (
                    f"{label} {tr('trip_my_missing')}")
                kind = f"🅿️ {stop.wp_type}"
            elif cache is not None:
                name = cache.name or ""
                kind = (cache.cache_type or "").replace(" Cache", "").replace("Unknown", "Mystery")
            elif missing:
                name, kind = f"{stop.name} {tr('trip_my_missing')}".strip(), ""
            elif stop.is_point:
                name, kind = stop.name, tr("trip_type_point")
            else:
                name, kind = label, stop.wp_type
            code = "" if stop.is_point else stop.gc_code
            for col, text in enumerate((str(row + 1), code, name, kind, leg)):
                item = QTableWidgetItem(text)
                if col in (0, 4):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if missing:
                    item.setForeground(Qt.GlobalColor.gray)
                self._table.setItem(row, col, item)
        for col in (0, 1, 3, 4):
            self._table.resizeColumnToContents(col)

    def _update_note(self) -> None:
        stops = self.stops()
        if not stops:
            self._note.setText(tr("trip_my_empty"))
            self._note.show()
            return
        # The exports write caches, each with its child waypoints.
        on_trip = {s.gc_code for s in stops if s.stands_for_cache}
        alone = sum(1 for s in stops if s.is_waypoint and s.gc_code not in on_trip)
        self._note.setText(tr("trip_my_alone", count=alone) if alone else "")
        self._note.setVisible(alone > 0)

    def _update_buttons(self) -> None:
        rows = self._selected_rows()
        count = len(self.stops())
        has_trip = self._book.current is not None
        self._btn_rename.setEnabled(has_trip)
        self._btn_delete.setEnabled(has_trip)
        self._btn_user_sort.setEnabled(bool(self.caches()))
        self._btn_up.setEnabled(bool(rows) and rows[0] > 0)
        self._btn_down.setEnabled(bool(rows) and rows[-1] < count - 1)
        self._btn_remove.setEnabled(bool(rows))
        self._btn_clear.setEnabled(count > 0)
        self._act_add_parking.setEnabled(count > 0)
        self._btn_sort.setEnabled(count > 1)
        trip = self._book.current
        self._btn_undo.setEnabled(
            trip is not None and self._sorted is not None
            and self._sorted[0] == trip.id and self._sorted[2] == trip.stops)

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self._table.selectedIndexes()})

    def _select_rows(self, rows: Iterable[int]) -> None:
        model = self._table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        model.clearSelection()
        for row in rows:
            model.select(self._table.model().index(row, 0), flags)

    # ── Trips ─────────────────────────────────────────────────────────────────

    def _store(self) -> None:
        save_book(self, self._book)
        self._status.setText("")
        self.reload()

    def _on_trip_picked(self, index: int) -> None:
        self._book.current_id = self._combo.itemData(index)
        self._store()

    def _ask_name(self, title: str, name: str) -> str:
        text, ok = QInputDialog.getText(self, title, tr("trip_my_name_label"), text=name)
        return text.strip() if ok else ""

    def _new_trip(self) -> None:
        name = self._ask_name(tr("trip_my_new"), tr("trip_default_name"))
        if name:
            self._book.create(name)
            self._store()

    def _rename_trip(self) -> None:
        trip = self._book.current
        if trip is None:
            return
        name = self._ask_name(tr("trip_my_rename"), trip.name)
        if name:
            trip.name = name
            self._store()

    def _confirmed(self, text: str) -> bool:
        return QMessageBox.question(
            self, tr("trip_dialog_title"), text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def _delete_trip(self) -> None:
        trip = self._book.current
        if trip is not None and self._confirmed(tr("trip_my_delete_msg", trip=trip.name)):
            self._book.delete_current()
            self._store()

    def _write_user_sort(self) -> None:
        """Store the stop numbers in the caches' UserSort. Users keep other
        data in it (#1394), so ask before replacing any."""
        trip = self._book.current
        if trip is None:
            return
        try:
            replaced = trips.user_sort_overwrites(trip)
            if replaced and not self._confirmed(
                    tr("trip_user_sort_msg", count=replaced, trip=trip.name)):
                return
            count = trips.write_user_sort(trip)
        except SQLAlchemyError:
            logger.exception("trips: cannot write UserSort")
            QMessageBox.critical(self, tr("error"), tr("trip_user_sort_failed"))
            return
        self._status.setText(tr("trip_user_sort_done", count=count))
        self.user_sort_written.emit()

    # ── Stops ─────────────────────────────────────────────────────────────────

    def add_caches(self, gc_codes: Iterable[str]) -> None:
        """Add caches to the current trip and say what was added."""
        text = add_caches(self, gc_codes)
        if text is not None:
            self.reload()
            self._status.setText(text)

    def _add_from_list(self, flagged_only: bool) -> None:
        self.add_caches(c.gc_code for c in self._list_caches
                        if not flagged_only or getattr(c, "user_flag", False))

    def _on_parking_toggled(self, on: bool) -> None:
        """Remember the choice, and apply it to the trip that is shown."""
        set_auto_parking(on)
        trip = self._book.current
        if trip is None:
            return
        if on:
            self._use_parking()
            return
        count = trip.use_caches()
        self._store()
        self._status.setText(tr("trip_my_caches_used", count=count))

    def _use_parking(self) -> None:
        trip = self._book.current
        if trip is None:
            return
        count = trip.use_parking()
        self._store()
        self._status.setText(tr("trip_my_parking_used", count=count))

    def _fill_home_menu(self) -> None:
        self._menu_home.clear()
        for stop in _home_stops():
            action = self._menu_home.addAction(stop.name.replace("&", "&&"))
            action.triggered.connect(lambda _=False, s=stop: self._add_point(s))
        if self._menu_home.isEmpty():
            self._menu_home.addAction(tr("trip_route_no_home_points")).setEnabled(False)

    def _add_coordinate(self) -> None:
        dialog = PointDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            stop = dialog.stop()
            if stop is not None:
                self._add_point(stop)

    def _add_point(self, stop: TripStop) -> None:
        trip = self._book.current_or_new(tr("trip_default_name"))
        added = trip.add_point(stop)
        result = AddResult(waypoints=int(added), over_limit=int(not added))
        self._store()
        self._status.setText(result_text(trip, result))

    def _sort(self) -> None:
        """Ask how to travel, for start and end, then put the stops in a short
        order. Distances by road are fetched first, in the background."""
        trip = self._book.current
        if trip is None:
            return
        stops = trip.stops[:-1] if trip.is_round_trip else trip.stops
        places = trips.located(stops)
        choices = [
            (i, f"{i + 1}. " + ("" if s.is_point else f"{s.gc_code} ") + place[2])
            for i, (s, place) in enumerate(zip(stops, places)) if place is not None
        ]
        if not choices:
            return
        points = [p for p in (_centre_stop(), *_home_stops()) if p is not None]
        on_trip = {(s.lat, s.lon): i for i, s in enumerate(stops) if s.is_point}
        start: int | TripStop = choices[0][0]
        if _centre_stop() is not None:
            centre = points[0]
            start = on_trip.get((centre.lat, centre.lon), centre)
        offered = {(p.lat, p.lon): p for p in reversed(points)
                   if (p.lat, p.lon) not in on_trip}
        dialog = SortDialog(choices, list(reversed(offered.values())), start, travel_mode(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        choice = dialog.choice()
        get_store().set(_TRAVEL_MODE_KEY, choice.mode)

        before = list(trip.stops)
        new = list(stops)
        first, last = choice.start, choice.end
        if isinstance(last, TripStop):
            new.append(last)
            last = len(new) - 1
        if isinstance(first, TripStop):
            new.insert(0, first)
            first, last = 0, None if last is None else last + 1
        too_many = len(new) + choice.round_trip - trips.MAX_STOPS
        if too_many > 0:
            self._status.setText(tr("trip_added_limit", count=too_many, max=trips.MAX_STOPS))
            return
        plan = (trip.id, before, new, SortChoice(first, last, choice.round_trip, choice.mode))
        if choice.mode == STRAIGHT:
            self._apply_order(plan, None)
            return
        coords = [(p[0], p[1]) for p in trips.located(new) if p is not None]
        count = len(routing.distinct(coords))
        if count > routing.MAX_PLACES:
            QMessageBox.warning(self, tr("trip_sort_title"), tr(
                "trip_sort_too_many", count=count, max=routing.MAX_PLACES,
                straight=mode_text(STRAIGHT)))
            return
        self._fetch(plan, coords)

    def _fetch(self, plan: _Plan, coords: list[tuple[float, float]]) -> None:
        progress = QProgressDialog(
            tr("trip_sort_fetching", server=routing.server_name()), tr("cancel"), 0, 0, self)
        progress.setWindowTitle(tr("trip_sort_title"))
        progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        progress.setMinimumDuration(300)
        self._progress = progress
        self._plan = plan
        progress.canceled.connect(self._cancel_fetch)
        worker = _RoadWorker(plan[3].mode, coords)
        # Bound methods of this widget: run in its thread, and not at all
        # once it is gone.
        worker.fetched.connect(self._on_fetched)
        worker.failed.connect(self._on_fetch_failed)
        self._worker = worker
        worker.launch()

    def _cancel_fetch(self) -> None:
        if self._worker is not None:
            self._worker.requestInterruption()  # not sent yet: never send it
        self._stop_waiting()

    def _stop_waiting(self) -> Optional[_Plan]:
        """Close the progress box; the plan it was for, if still wanted."""
        plan, self._plan = self._plan, None
        progress, self._progress = self._progress, None
        if progress is not None:
            progress.canceled.disconnect(self._cancel_fetch)
            progress.close()
            progress.deleteLater()
        return plan

    def _on_fetched(self, distances: routing.RoadDistances) -> None:
        if self.sender() is self._worker:
            plan = self._stop_waiting()
            if plan is not None:
                self._apply_order(plan, distances)

    def _on_fetch_failed(self, error: routing.RoutingError) -> None:
        if self.sender() is not self._worker or self._stop_waiting() is None:
            return
        text = (tr("trip_sort_no_route", straight=mode_text(STRAIGHT))
                if isinstance(error, routing.NoRouteError) else
                tr("trip_sort_failed", server=routing.server_name(), straight=mode_text(STRAIGHT)))
        QMessageBox.warning(self, tr("trip_sort_title"), text)

    def _apply_order(self, plan: _Plan, distances: Optional[routing.RoadDistances]) -> None:
        trip_id, before, new, choice = plan
        trip = self._book.current
        if trip is None or trip.id != trip_id or trip.stops != before:
            return      # changed while the distances were fetched
        assert isinstance(choice.start, int) and not isinstance(choice.end, TripStop)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            trip.stops = new
            old_km, new_km = trips.sort_by_distance(
                trip, choice.start, choice.end, choice.round_trip, distances)
        finally:
            QApplication.restoreOverrideCursor()
        self._sorted = (trip.id, before, list(trip.stops))
        self._store()
        self._status.setText(
            tr("trip_sort_done", distance=self._distance_text(new_km),
               saved=self._distance_text(old_km - new_km))
            if old_km - new_km > 0.05 else tr("trip_sort_same"))

    def _undo_sort(self) -> None:
        trip = self._book.current
        if trip is not None and self._sorted is not None:
            trip.stops = self._sorted[1]
            self._sorted = None
            self._store()

    def _move(self, step: int) -> None:
        trip = self._book.current
        if trip is not None:
            rows = trip.move_rows(self._selected_rows(), step)
            self._store()
            self._select_rows(rows)

    def _remove_selected(self) -> None:
        trip = self._book.current
        if trip is not None:
            trip.remove_rows(self._selected_rows())
            self._store()

    def _clear(self) -> None:
        trip = self._book.current
        if trip is not None and self._confirmed(tr("trip_my_clear_msg", trip=trip.name)):
            trip.stops = []
            self._store()
