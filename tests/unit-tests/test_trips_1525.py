# tests/unit-tests/test_trips_1525.py — saved trips: storage, adding from the
# cache list, the details, the filter and the planner, and parking areas (#1525).

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QPoint, QUrl
from PySide6.QtWidgets import QHeaderView, QInputDialog, QScrollArea

from opensak.db import companion, db_settings, trips
from opensak.db.cache_delete import delete_caches
from opensak.db.database import dispose_engine, get_engine, get_session
from opensak.db.models import Cache, UserNote, Waypoint
from opensak.db.trips import KIND_CACHE, KIND_WAYPOINT, Trip, TripBook, TripStop, waypoint_stop
from opensak.gui.dialogs import trip_tab
from opensak.gui.dialogs.trip_dialog import TripPlannerDialog
from opensak.gui.dialogs.trip_tab import TripStopsTab
from opensak.lang import load_language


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

def test_a_cache_is_its_nearest_parking_or_itself(db):
    trip = Trip("T")
    result = trip.add_caches(["GCB", "GCA"], with_parking=True)
    assert _names(trip) == ["GCB", "Near"]
    assert (result.caches, result.waypoints) == (2, 0)
    # The cache is on the trip, though it has no stop of its own.
    assert trip.cache_codes() == ["GCB", "GCA"] and trip.has_cache("GCA")
    assert trip.add_caches(["GCA"], with_parking=False).already == 1


def test_nearest_parking_uses_the_corrected_coordinates(db):
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GCA").one()
        cache.user_note = UserNote(corrected_lat=47.06, corrected_lon=8.0, is_corrected=True)
    trip = Trip("T")
    trip.add_caches(["GCA"], with_parking=True)
    assert _names(trip) == ["Far"]


def test_caches_sharing_a_car_park_keep_a_stop_each(db):
    trip = Trip("T")
    trip.add_caches(["GCA", "GCC"], with_parking=True)
    assert _names(trip) == ["Near", "Same place"]
    assert trip.cache_codes() == ["GCA", "GCC"]


def test_only_parkings_with_coordinates_are_added(db):
    trip = Trip("T")
    trip.add_caches(["GCD"], with_parking=True)
    assert _names(trip) == ["GCD"]


def test_parking_areas_replace_the_caches(db):
    trip = Trip("T")
    trip.add_caches(["GCB", "GCA"], with_parking=False)
    assert _names(trip) == ["GCB", "GCA"]
    assert trip.use_parking() == 1
    assert _names(trip) == ["GCB", "Near"]
    assert trip.use_parking() == 0


def test_caches_replace_their_parking_areas(db):
    far = TripStop(KIND_WAYPOINT, "GCA", "Far", "PK", "Parking Area", 47.05, 8.0)
    gone = TripStop(KIND_WAYPOINT, "GCX", "Gone", "PK", "Parking Area", 47.3, 8.0)
    trip = Trip("T")
    trip.add_caches(["GCA", "GCB", "GCC"], with_parking=True)
    trip.stops += [far, gone]       # a second one of GCA, and one of a missing cache
    assert trip.use_caches() == 2
    assert _names(trip) == ["GCA", "GCB", "GCC", "Gone"]
    assert trip.stops[0].name == "Name GCA"
    assert trip.use_caches() == 0


def test_switching_keeps_parking_then_trailhead_then_cache(db):
    path = TripStop(KIND_WAYPOINT, "GCA", "Path", "TH", "Trailhead", 47.02, 8.0)
    trip = Trip("T")
    trip.add_caches(["GCB", "GCA", "GCD"], with_parking=True)
    trip.add_waypoints([path])
    assert _names(trip) == ["GCB", "Near", "Path", "GCD"]
    trip.use_caches()
    assert _names(trip) == ["GCB", "Path", "GCA", "GCD"]
    trip.use_parking()
    assert _names(trip) == ["GCB", "Near", "Path", "GCD"]


def test_a_trip_with_cache_and_parking_keeps_only_the_parking(db):
    far = TripStop(KIND_WAYPOINT, "GCA", "Far", "PK", "Parking Area", 47.05, 8.0)
    trip = Trip("T", stops=[TripStop(KIND_CACHE, "GCA"), far])
    assert trip.use_parking() == 1
    assert _names(trip) == ["Far"]


def test_adding_a_parking_area_replaces_its_cache(db):
    near = TripStop(KIND_WAYPOINT, "GCA", "Near", "PK", "Parking Area", 47.01, 8.0)
    far = TripStop(KIND_WAYPOINT, "GCA", "Far", "PK", "Parking Area", 47.05, 8.0)
    trip = Trip("T")
    trip.add_caches(["GCA", "GCB"], with_parking=False)
    assert trip.add_waypoints([near]).waypoints == 1
    assert _names(trip) == ["Near", "GCB"]
    trip.add_waypoints([far])
    assert _names(trip) == ["Far", "GCB"]
    path = TripStop(KIND_WAYPOINT, "GCA", "Path", "TH", "Trailhead", 47.02, 8.0)
    trip.add_waypoints([path])
    assert _names(trip) == ["Far", "Path", "GCB"]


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
    assert _names(trip) == ["GCB", "Near"]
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
    trip.add_waypoints([TripStop(KIND_WAYPOINT, "GCA", "Path", "TH", "Trailhead", 47.02, 8.0)])
    assert trip.remove_cache("GCA") == 2
    assert _names(trip) == ["GCB"]


# ── Storage ───────────────────────────────────────────────────────────────────

def _db_path():
    return Path(get_engine().url.database)


def _reopen():
    """Close and open the active database as a new start of OpenSAK would,
    with the companion's check and orphan cleanup."""
    from opensak.db.manager import get_db_manager
    dispose_engine()
    db_settings._reset_cache()
    companion.reset()
    get_db_manager().ensure_active_initialised()


def _companion_sql(sql, *args):
    conn = sqlite3.connect(companion.companion_path(_db_path()))
    try:
        with conn:
            return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _saved(*codes, name="T"):
    book = TripBook()
    book.create(name).add_caches(codes, with_parking=True)
    assert trips.save(book)
    return book


def test_trips_survive_reopening_the_database(db):
    book = _saved("GCA", name="First")
    book.create("Second")
    assert trips.save(book)
    _reopen()
    assert trips.load() == book
    assert trips.load().current.name == "Second"


def test_no_companion_before_the_first_trip(db):
    assert trips.load().trips == []
    assert trips.save(TripBook())
    assert not companion.exists(_db_path())


def test_stops_stay_when_their_cache_is_deleted(db):
    _saved("GCA", "GCB")
    with get_session() as s:
        delete_caches(s, ["GCA"])
    assert _names(trips.load().current) == ["Near", "GCB"]
    _reopen()   # removes orphans of cache-linked tables
    assert _names(trips.load().current) == ["Near", "GCB"]


def test_trips_go_with_a_copy_of_the_database(db, tmp_path):
    from opensak.db.manager import get_db_manager
    book = _saved("GCA")
    manager = get_db_manager()
    copy = manager.copy_database(manager.active, "Copy", tmp_path / "Copy.db")
    manager.switch_to(copy)
    db_settings._reset_cache()
    assert _db_path() == copy.path
    assert trips.load() == book


def test_deleting_a_trip_deletes_its_stops(db):
    book = _saved("GCA")
    book.create("Second").add_caches(["GCB"], with_parking=False)
    book.delete_current()
    assert trips.save(book)
    assert [t.name for t in trips.load().trips] == ["T"]
    book.delete_current()
    assert trips.save(book)
    assert trips.load().trips == []
    assert _companion_sql("SELECT count(*) FROM trip_stops") == [(0,)]


def test_saving_a_book_that_was_not_read_keeps_the_trips(db):
    _saved("GCA", name="Old")
    _saved("GCB", name="New")
    assert [t.name for t in trips.load().trips] == ["Old", "New"]


def test_only_changed_trips_are_written(db):
    book = _saved("GCA")
    _companion_sql("UPDATE trips SET created_at = 'c', updated_at = 'u'")
    book.create("Second")
    assert trips.save(book)
    times = "SELECT created_at, updated_at FROM trips WHERE name = 'T'"
    assert _companion_sql(times) == [("c", "u")]
    book.trips[0].remove_cache("GCA")
    assert trips.save(book)
    (created, updated), = _companion_sql(times)
    assert created == "c" and updated != "u"


def test_save_reports_failure_without_a_database(qapp):
    book = TripBook()
    book.create("T")
    assert trips.save(book) is False


def test_save_reports_failure_when_the_companion_is_unusable(db):
    book = _saved("GCA")
    companion.set_main_uuid(_db_path(), "another database")
    companion.reset()
    assert trips.load().trips == []
    assert trips.save(book) is False


def test_a_macros_table_of_the_same_name_is_left_alone(db):
    path = companion.create(_db_path())
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("CREATE TABLE trips (mine TEXT)")
        companion.register(conn, "trips", "my.lua", "my.lua", companion.KIND_FREE, schema="main")
    conn.close()
    book = trips.load()
    assert book.trips == []
    book.create("T")
    assert trips.save(book) is False
    assert _companion_sql("SELECT name FROM pragma_table_info('trips')") == [("mine",)]


def test_stops_of_a_newer_version_are_left_out_but_kept(db):
    book = _saved("GCA")
    _companion_sql("INSERT INTO trip_stops (trip_id, position, kind, name, lat, lon) "
                   "VALUES (?, 9, 'point', 'Hotel', 47, 8)", book.trips[0].id)
    book = trips.load()
    assert _names(book.current) == ["Near"]
    book.create("Second")
    assert trips.save(book)
    assert _companion_sql("SELECT name FROM trip_stops WHERE kind = 'point'") == [("Hotel",)]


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
    assert _names(trips.load().current) == ["Near"]
    assert tab._table.item(0, 2).text() == "Name GCA — [PK] Near"
    assert [c.gc_code for c in tab.caches()] == ["GCA"]     # exported
    tab._act_add_list.trigger()
    assert set(trips.load().current.cache_codes()) == {"GCA", "GCB", "GCC", "GCD"}
    assert tab._table.rowCount() == 4


def test_tab_parking_option_is_remembered(tab, qtbot, list_caches):
    assert tab._chk_parking.isChecked()     # on by default
    tab._chk_parking.setChecked(False)
    tab._act_add_flagged.trigger()
    assert _names(trips.load().current) == ["GCA"]
    other = TripStopsTab(list_caches)
    qtbot.addWidget(other)
    assert not other._chk_parking.isChecked()


def test_tab_parking_option_changes_the_trip_and_its_distance(tab):
    load_language("en")
    tab.add_caches(["GCB", "GCA"])
    assert _names(trips.load().current) == ["GCB", "Near"]
    with_parking = tab._length_km
    tab._chk_parking.setChecked(False)
    assert _names(trips.load().current) == ["GCB", "GCA"]
    assert tab._length_km == pytest.approx(with_parking + 1.11, abs=0.01)
    assert tab._status.text() == "Parking areas replaced by their cache: 1."
    tab._chk_parking.setChecked(True)
    assert _names(trips.load().current) == ["GCB", "Near"]
    assert tab._length_km == pytest.approx(with_parking)


def test_tab_columns_fit_without_measuring_for_each_cell(tab):
    """ResizeToContents froze the planner for a minute when a trip of 868
    stops was shown again: each new cell measured all rows."""
    tab.add_caches(["GCA", "GCB"])
    header = tab._table.horizontalHeader()
    for col in (0, 1, 3, 4):
        assert header.sectionResizeMode(col) != QHeaderView.ResizeMode.ResizeToContents
        assert tab._table.columnWidth(col) >= tab._table.sizeHintForColumn(col)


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

def test_planner_opens_with_the_buttons_of_the_trip_in_view(qtbot, tab):
    tab.add_caches(["GCA", "GCB"])
    dlg = TripPlannerDialog(caches=[])      # opens on the trip
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(100)
    view = dlg.findChild(QScrollArea).viewport()
    button = dlg._btn_export_gps
    assert (button.mapTo(dlg, QPoint(0, button.height())).y()
            <= view.mapTo(dlg, QPoint(0, view.height())).y())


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
