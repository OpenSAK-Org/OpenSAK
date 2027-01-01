# tests/unit-tests/test_trip_map_1525.py — trip mode on the map: clicking
# caches adds them to the trip, and the stops are numbered (#1525).
#
# The map page is JavaScript and unit tests run without QtWebEngine, so the
# page itself is only checked by its source here.

import re

import pytest

pytest.importorskip("pytestqt")

from sqlalchemy.exc import OperationalError

from opensak.db import db_settings, trips
from opensak.db.database import dispose_engine, get_session
from opensak.db.models import Cache, UserNote
from opensak.db.trips import KIND_CACHE, KIND_WAYPOINT, Trip, TripBook, TripStop
from opensak.gui import map_widget
from opensak.gui.dialogs import trip_tab
from opensak.gui.dialogs.trip_dialog import TripPlannerDialog
from opensak.gui.map_widget import MapWidget
from opensak.lang import load_language


@pytest.fixture
def db(qapp):
    from opensak.db.manager import get_db_manager
    get_db_manager().ensure_active_initialised()
    db_settings._reset_cache()
    with get_session() as s:
        s.add_all([
            Cache(gc_code="GCA", name="A", cache_type="Traditional Cache",
                  latitude=47.0, longitude=8.0),
            Cache(gc_code="GCB", name="B", cache_type="Unknown Cache",
                  latitude=47.1, longitude=8.0,
                  user_note=UserNote(corrected_lat=47.2, corrected_lon=8.2, is_corrected=True)),
        ])
    yield
    dispose_engine()
    db_settings._reset_cache()


@pytest.fixture
def trip():
    return Trip("T", stops=[
        TripStop(KIND_WAYPOINT, "GCA", "Lot", "PK", "Parking Area", 47.01, 8.0),
        TripStop(KIND_CACHE, "GCA"),
        TripStop(KIND_CACHE, "GONE", "Deleted"),
        TripStop(KIND_CACHE, "GCB"),
    ])


def test_route_points_keep_the_planners_numbers(db, trip):
    points = trips.route_points(trip)
    # The missing cache leaves a gap; GCB is at its corrected coordinates.
    assert [(p["number"], p["name"], p["lat"], p["is_cache"]) for p in points] == [
        (1, "Lot", 47.01, False), (2, "A", 47.0, True), (4, "B", 47.2, True)]


# ── Write order to UserSort ───────────────────────────────────────────────────

def _user_sort():
    with get_session() as s:
        return dict(s.query(Cache.gc_code, Cache.user_sort).all())


def _set_user_sort(**values):
    with get_session() as s:
        for code, value in values.items():
            s.query(Cache).filter_by(gc_code=code).one().user_sort = value


@pytest.fixture
def answers(monkeypatch):
    """The questions asked; each is answered with answers.reply."""
    class Asked(list):
        reply = trip_tab.QMessageBox.StandardButton.Yes
    asked = Asked()

    def question(_parent, _title, text, *_buttons):
        asked.append(text)
        return asked.reply
    monkeypatch.setattr(trip_tab.QMessageBox, "question", question)
    return asked


@pytest.fixture
def sort_tab(qtbot, db, trip):
    """The My trip tab on *trip*, with a cache that isn't on it."""
    load_language("en")
    with get_session() as s:
        s.add(Cache(gc_code="GCX", name="X", cache_type="Traditional Cache",
                    latitude=47.3, longitude=8.0, user_sort=9))
    assert trips.save(TripBook([trip], trip.id))
    tab = trip_tab.TripStopsTab([])
    qtbot.addWidget(tab)
    return tab


def test_user_sort_gets_the_stop_numbers_without_a_question(qtbot, sort_tab, answers):
    with qtbot.waitSignal(sort_tab.user_sort_written):
        sort_tab._btn_user_sort.click()
    # GCA is on the trip as its parking area, stop 1; GONE, stop 3, is missing.
    assert _user_sort() == {"GCA": 1, "GCB": 4, "GCX": 9}
    assert "2" in sort_tab._status.text()
    # The same numbers again replace nothing.
    sort_tab._btn_user_sort.click()
    assert answers == []


def test_user_sort_asks_before_replacing_values(qtbot, sort_tab, answers):
    _set_user_sort(GCA=1, GCB=77)
    answers.reply = trip_tab.QMessageBox.StandardButton.No
    with qtbot.assertNotEmitted(sort_tab.user_sort_written):
        sort_tab._btn_user_sort.click()
    assert _user_sort() == {"GCA": 1, "GCB": 77, "GCX": 9}
    answers.reply = trip_tab.QMessageBox.StandardButton.Yes
    sort_tab._btn_user_sort.click()
    assert _user_sort() == {"GCA": 1, "GCB": 4, "GCX": 9}
    assert len(answers) == 2
    assert "1" in answers[0]        # only GCB has another value


def test_user_sort_of_zero_is_a_value_too(sort_tab, trip):
    _set_user_sort(GCA=0)
    assert trips.user_sort_overwrites(trip) == 1


def test_changing_the_trip_does_not_write_user_sort(sort_tab, answers):
    sort_tab._select_rows([0])
    sort_tab._move(1)
    assert _user_sort() == {"GCA": None, "GCB": None, "GCX": 9}


def test_user_sort_reports_a_failed_write(qtbot, sort_tab, monkeypatch):
    def fail(_trip):
        raise OperationalError("UPDATE", {}, Exception("readonly"))
    shown = []
    monkeypatch.setattr(trips, "write_user_sort", fail)
    monkeypatch.setattr(trip_tab.QMessageBox, "critical", lambda *a: shown.append(a[-1]))
    with qtbot.assertNotEmitted(sort_tab.user_sort_written):
        sort_tab._btn_user_sort.click()
    assert len(shown) == 1


def test_user_sort_needs_a_cache_in_the_database(qtbot, db):
    gone = Trip("T", stops=[TripStop(KIND_CACHE, "GONE", "Deleted")])
    assert trips.save(TripBook([gone], gone.id))
    tab = trip_tab.TripStopsTab([])
    qtbot.addWidget(tab)
    assert not tab._btn_user_sort.isEnabled()


def test_planner_passes_user_sort_written_on(qtbot, sort_tab):
    dlg = TripPlannerDialog(caches=[])
    qtbot.addWidget(dlg)
    with qtbot.waitSignal(dlg.user_sort_written):
        dlg._trip_tab._btn_user_sort.click()


# ── Map widget ────────────────────────────────────────────────────────────────

def test_button_only_where_asked_for(qtbot):
    on = MapWidget._render_map_html(47.0, 8.0, trip_button=True, trip_mode=True)
    off = MapWidget._render_map_html(47.0, 8.0)
    assert "if (true) {\n    new L.Control.TripMode()" in on
    assert "var tripMode = true;" in on
    assert "if (false) {\n    new L.Control.TripMode()" in off
    assert "var tripMode = false;" in off
    assert not re.search(r"MAP_(TRIP|TIP)_\w+", on)     # every token replaced


def test_mode_and_route_survive_a_map_reload(qtbot, monkeypatch):
    w = MapWidget(trip_button=True)
    qtbot.addWidget(w)
    w._bridge.on_trip_mode_toggled(True)
    assert w.trip_mode and w._html_options()["trip_mode"] is True
    point = {"number": 1, "lat": 47.0, "lon": 8.0, "gc_code": "GCA", "name": "A",
             "is_cache": True}
    w.set_trip_route([point])           # the page isn't ready yet
    sent = []
    monkeypatch.setattr(w, "_run_js", sent.append)
    w._on_leaflet_ready(True)
    assert any(js.startswith("setTripRoute(") and "GCA" in js for js in sent)


def test_cache_pins_share_one_click_handler():
    # Both places that make a pin must respect trip mode.
    html = map_widget.MAP_HTML
    assert html.count("marker.on('click', function() { onCacheMarkerClick(c.gc_code); });") == 2
    assert html.count("bridge.on_cache_clicked(") == 1
    body = html[html.index("function setTripRoute("):html.index("separation circles ──")]
    assert "escapeHtml(p.number)" in body


# ── Planner's map preview ─────────────────────────────────────────────────────

def test_preview_numbers_only_the_trip(qtbot, db, trip):
    book = TripBook([trip], trip.id)
    trips.save(book)
    dlg = TripPlannerDialog(caches=list(trips.load_caches(["GCA", "GCB"]).values()))
    qtbot.addWidget(dlg)
    assert [p["number"] for p in dlg._selected_route] == [1, 2, 4]
    dlg._tabs.setCurrentIndex(0)
    assert dlg._selected_route == []
