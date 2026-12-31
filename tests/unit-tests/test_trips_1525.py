# tests/unit-tests/test_trips_1525.py — saved trips: storage, adding from the
# cache list, the details, the filter and the planner, and parking areas (#1525).

from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QInputDialog

from opensak.db import db_settings, trips
from opensak.db.database import dispose_engine, get_session
from opensak.db.models import Cache, UserNote, Waypoint
from opensak.db.trips import KIND_WAYPOINT, Trip, TripBook, TripStop, waypoint_stop
from opensak.gui.dialogs import trip_tab
from opensak.gui.dialogs.trip_dialog import TripPlannerDialog
from opensak.gui.dialogs.trip_tab import TripStopsTab


def _parking(lat, lon, name="Parking", wp_type="Parking Area", prefix="PK"):
    return Waypoint(prefix=prefix, wp_type=wp_type, name=name, latitude=lat, longitude=lon)


def _cache(code, lat, lon, *waypoints, **kwargs):
    return Cache(gc_code=code, name=f"Name {code}", cache_type="Traditional Cache",
                 latitude=lat, longitude=lon, waypoints=list(waypoints), **kwargs)


@pytest.fixture
def db(qapp):
    """The active database with:
    GCA — two parkings, "Near" is the closer one;  GCB — none;
    GCC — a parking at the same place as GCA's near one;
    GCD — only a trailhead and a parking without coordinates."""
    from opensak.db.manager import get_db_manager
    get_db_manager().ensure_active_initialised()
    db_settings._reset_cache()
    with get_session() as s:
        s.add_all([
            _cache("GCA", 47.0, 8.0, _parking(47.05, 8.0, "Far"), _parking(47.01, 8.0, "Near"),
                   user_flag=True),
            _cache("GCB", 47.1, 8.0, found=True),
            _cache("GCC", 47.012, 8.0, _parking(47.0101, 8.0, "Same place")),
            _cache("GCD", 47.2, 8.0, _parking(47.21, 8.0, "Path", "Trailhead", "TH"),
                   _parking(0.0, 0.0, "Hidden")),
        ])
    yield
    dispose_engine()
    db_settings._reset_cache()


def _names(trip):
    return [s.gc_code if s.is_cache else s.name for s in trip.stops]


# ── Adding ────────────────────────────────────────────────────────────────────

def test_nearest_parking_goes_before_its_cache(db):
    trip = Trip("T")
    result = trip.add_caches(["GCB", "GCA"], with_parking=True)
    assert _names(trip) == ["GCB", "Near", "GCA"]
    assert (result.caches, result.waypoints) == (2, 1)


def test_nearest_parking_uses_the_corrected_coordinates(db):
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GCA").one()
        cache.user_note = UserNote(corrected_lat=47.06, corrected_lon=8.0, is_corrected=True)
    trip = Trip("T")
    trip.add_caches(["GCA"], with_parking=True)
    assert _names(trip) == ["Far", "GCA"]


def test_shared_car_park_is_added_once(db):
    trip = Trip("T")
    trip.add_caches(["GCA", "GCC"], with_parking=True)
    assert _names(trip) == ["Near", "GCA", "GCC"]


def test_only_parkings_with_coordinates_are_added(db):
    trip = Trip("T")
    trip.add_caches(["GCD"], with_parking=True)
    assert _names(trip) == ["GCD"]


def test_without_parking_then_add_the_missing_ones(db):
    trip = Trip("T")
    trip.add_caches(["GCB", "GCA"], with_parking=False)
    assert _names(trip) == ["GCB", "GCA"]
    assert trip.add_missing_parking().waypoints == 1
    assert _names(trip) == ["GCB", "Near", "GCA"]
    assert trip.add_missing_parking().added == 0


def test_a_cache_is_added_once(db):
    trip = Trip("T")
    trip.add_caches(["GCB"], with_parking=True)
    result = trip.add_caches(["GCB", "GCD", "GCD"], with_parking=True)
    assert _names(trip) == ["GCB", "GCD"]
    assert (result.caches, result.already) == (1, 1)


def test_waypoint_goes_before_its_cache_and_a_cache_after_its_waypoint(db):
    path = TripStop(KIND_WAYPOINT, "GCD", "Path", "TH", "Trailhead", 47.21, 8.0)
    trip = Trip("T")
    trip.add_caches(["GCD", "GCB"], with_parking=False)
    trip.add_waypoints([path])
    assert _names(trip) == ["Path", "GCD", "GCB"]
    assert trip.add_waypoints([path]).already == 1

    trip = Trip("T")
    trip.add_waypoints([path])
    trip.add_caches(["GCB", "GCD"], with_parking=False)
    assert _names(trip) == ["Path", "GCD", "GCB"]


def test_limit(db, monkeypatch):
    monkeypatch.setattr(trips, "MAX_STOPS", 2)
    trip = Trip("T")
    result = trip.add_caches(["GCB", "GCA", "GCD"], with_parking=True)
    # GCA needs two places (with its parking); GCD still fits.
    assert _names(trip) == ["GCB", "GCD"]
    assert result.over_limit == 1


def test_waypoint_without_coordinates_is_no_stop():
    assert waypoint_stop("GC1", _parking(None, None)) is None
    assert waypoint_stop("GC1", _parking(0.0, 0.0)) is None


# ── Ordering and removing ─────────────────────────────────────────────────────

def test_move_rows(db):
    trip = Trip("T")
    trip.add_caches(["GCA", "GCB", "GCC", "GCD"], with_parking=False)
    assert trip.move_rows([1, 2], -1) == [0, 1]
    assert _names(trip) == ["GCB", "GCC", "GCA", "GCD"]
    assert trip.move_rows([0, 1], -1) == [0, 1]     # at the edge: nothing moves
    assert trip.move_rows([0, 1], 1) == [1, 2]
    assert _names(trip) == ["GCA", "GCB", "GCC", "GCD"]


def test_remove_cache_takes_its_waypoints_along(db):
    trip = Trip("T")
    trip.add_caches(["GCA", "GCB"], with_parking=True)
    assert trip.remove_cache("GCA") == 2
    assert _names(trip) == ["GCB"]


# ── Storage ───────────────────────────────────────────────────────────────────

def test_trips_survive_reopening_the_database(db):
    from opensak.db.manager import get_db_manager
    book = TripBook()
    book.create("First").add_caches(["GCA"], with_parking=True)
    book.create("Second")
    assert trips.save(book)

    dispose_engine()
    db_settings._reset_cache()
    get_db_manager().ensure_active_initialised()
    assert trips.load() == book
    assert trips.load().current.name == "Second"


def test_save_reports_failure_without_a_database(qapp):
    book = TripBook()
    book.create("T")
    assert trips.save(book) is False


def test_unreadable_entries_are_left_out(db):
    db_settings.set_value(trips.SETTINGS_KEY, None, {"current": "x", "trips": [
        "junk", {"name": "no id"},
        {"id": "x", "name": "T", "stops": [
            {"kind": "cache", "gc": "GCA"}, {"kind": "waypoint", "gc": "GCA"},
            {"kind": "future", "gc": "GCA"}, None]},
    ]})
    book = trips.load()
    assert [_names(t) for t in book.trips] == [["GCA"]]


# ── My trip tab ───────────────────────────────────────────────────────────────

@pytest.fixture
def yes(monkeypatch):
    monkeypatch.setattr(trip_tab.QMessageBox, "question",
                        lambda *a, **k: trip_tab.QMessageBox.StandardButton.Yes)


@pytest.fixture
def list_caches(db):
    return list(trips.load_caches(["GCA", "GCB", "GCC", "GCD"]).values())


@pytest.fixture
def tab(qtbot, list_caches):
    t = TripStopsTab(list_caches)
    qtbot.addWidget(t)
    return t


def test_tab_add_from_the_list_and_flagged(tab):
    tab._act_add_flagged.trigger()
    assert _names(trips.load().current) == ["Near", "GCA"]
    tab._act_add_list.trigger()
    assert set(trips.load().current.cache_codes()) == {"GCA", "GCB", "GCC", "GCD"}
    assert tab._table.rowCount() == 5


def test_tab_parking_option_is_remembered(tab, qtbot, list_caches):
    assert tab._chk_parking.isChecked()     # on by default
    tab._chk_parking.setChecked(False)
    tab._act_add_flagged.trigger()
    assert _names(trips.load().current) == ["GCA"]
    other = TripStopsTab(list_caches)
    qtbot.addWidget(other)
    assert not other._chk_parking.isChecked()


def test_tab_manage_trips(tab, monkeypatch, yes):
    names = iter(["One", "Two", "Renamed"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (next(names), True))
    tab._new_trip()
    tab._new_trip()
    tab._rename_trip()
    assert [t.name for t in trips.load().trips] == ["One", "Renamed"]
    tab._combo.setCurrentIndex(0)
    tab._on_trip_picked(0)
    assert trips.load().current.name == "One"
    tab._delete_trip()
    assert [t.name for t in trips.load().trips] == ["Renamed"]


def test_tab_move_remove_clear(tab, yes):
    tab.add_caches(["GCB", "GCD"])
    tab._table.selectRow(1)
    tab._move(-1)
    assert _names(trips.load().current) == ["GCD", "GCB"]
    assert tab._selected_rows() == [0]      # follows, so ▲ can be pressed again
    tab._remove_selected()
    assert _names(trips.load().current) == ["GCB"]
    tab._clear()
    assert trips.load().current.stops == []


def test_deleted_cache_is_shown_as_missing_and_not_exported(tab):
    tab.add_caches(["GCB", "GCD"])
    with get_session() as s:
        s.delete(s.query(Cache).filter_by(gc_code="GCB").one())
    tab.reload()
    assert tab._table.rowCount() == 2
    assert "Name GCB" in tab._table.item(0, 2).text()
    assert [c.gc_code for c in tab.caches()] == ["GCD"]


def test_many_caches_need_a_yes(db, monkeypatch):
    monkeypatch.setattr(trip_tab, "CONFIRM_ABOVE", 1)
    monkeypatch.setattr(trip_tab.QMessageBox, "question",
                        lambda *a, **k: trip_tab.QMessageBox.StandardButton.No)
    assert trip_tab.add_caches(None, ["GCA", "GCB"]) is None
    assert trips.load().trips == []


# ── Planner ───────────────────────────────────────────────────────────────────

def test_planner_adds_results_and_exports_the_trip_in_order(qtbot, list_caches):
    dlg = TripPlannerDialog(caches=list_caches)
    qtbot.addWidget(dlg)
    assert dlg._tabs.currentIndex() == 0            # no trip yet
    results = [c.gc_code for c in dlg._selected_caches]
    dlg._btn_add_trip.click()
    assert dlg._tabs.currentIndex() == dlg.TAB_TRIP
    assert trips.load().current.cache_codes() == results
    assert [c.gc_code for c in dlg._selected_caches] == results
    assert [w.name for w in dlg._selected_waypoints] == [
        s.name for s in trips.load().current.stops if not s.is_cache]

    # A trip in progress: the planner opens on it.
    again = TripPlannerDialog(caches=list_caches)
    qtbot.addWidget(again)
    assert again._tabs.currentIndex() == again.TAB_TRIP
    again._tabs.setCurrentIndex(0)
    assert again._selected_waypoints == []


# ── Details view ──────────────────────────────────────────────────────────────

def test_details_waypoint_links(qtbot, monkeypatch):
    from opensak.gui import cache_detail
    opened = []
    monkeypatch.setattr(cache_detail.webbrowser, "open", opened.append)
    panel = cache_detail.CacheDetailPanel()
    qtbot.addWidget(panel)
    wps = [_parking(47.0, 8.0, "Lot"), _parking(None, None, "Unknown", prefix="AA")]
    panel._render_waypoints(SimpleNamespace(gc_code="GC1", waypoints=wps))
    assert panel._wp_browser.toHtml().count("opensak-trip:") == 1

    asked = []
    panel.waypoint_trip_requested.connect(asked.append)
    for link in ("opensak-trip:0", "opensak-trip:7", "opensak-trip:x", "file:///c:/x",
                 "https://example.com/"):
        panel._wp_browser.anchorClicked.emit(QUrl(link))
    assert [(s.gc_code, s.name) for s in asked] == [("GC1", "Lot")]
    assert opened == ["https://example.com/"]


# ── Cache list ────────────────────────────────────────────────────────────────

def test_context_menu_adds_or_removes(qtbot, list_caches, monkeypatch):
    from PySide6.QtCore import QPoint
    from opensak.gui import cache_table as ct
    from opensak.lang import tr

    menus = []

    class _Menu(ct.QMenu):
        def exec(self, *a, **k):
            menus.append(self)

    monkeypatch.setattr(ct, "QMenu", _Menu)
    view = ct.CacheTableView()
    qtbot.addWidget(view)
    view.load_caches(list_caches[:1])
    asked = []
    view.trip_add_requested.connect(lambda c: asked.append(("add", c)))
    view.trip_remove_requested.connect(lambda c: asked.append(("remove", c)))

    def _trigger(key, trip):
        view._show_context_menu(QPoint(5, 5))
        next(a for a in menus[-1].actions() if a.text() == tr(key, trip=trip)).trigger()

    _trigger("ctx_trip_add", tr("trip_default_name"))
    book = TripBook()
    book.create("Up & down").add_caches(["GCA"], with_parking=False)
    trips.save(book)
    _trigger("ctx_trip_remove", "Up && down")
    assert asked == [("add", "GCA"), ("remove", "GCA")]
