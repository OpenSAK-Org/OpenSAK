# tests/unit-tests/test_trip_map_1525.py — trip mode on the map: clicking
# caches adds them to the trip, and the stops are numbered (#1525).
#
# The map page is JavaScript and unit tests run without QtWebEngine, so the
# page itself is only checked by its source here.

import re

import pytest

pytest.importorskip("pytestqt")

from opensak.db import db_settings, trips
from opensak.db.database import dispose_engine, get_session
from opensak.db.models import Cache, UserNote
from opensak.db.trips import KIND_CACHE, KIND_WAYPOINT, Trip, TripBook, TripStop
from opensak.gui import map_widget
from opensak.gui.dialogs.trip_dialog import TripPlannerDialog
from opensak.gui.map_widget import MapWidget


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
