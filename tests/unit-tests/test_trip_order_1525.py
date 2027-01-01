# tests/unit-tests/test_trip_order_1525.py — sorting a trip into a short order,
# by road or straight line, with a start and an end, and points as stops (#1525).

import io
import itertools
import json
import random
import threading
import time
from email.message import Message
from urllib.error import HTTPError, URLError

import numpy as np
import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog, QDialogButtonBox

from opensak import routing
from opensak.db import db_settings, trips
from opensak.db.database import dispose_engine, get_session
from opensak.db.models import Cache
from opensak.db.trips import KIND_CACHE, KIND_WAYPOINT, Trip, TripBook, TripStop, point_stop
from opensak.geodesy import distance_km
from opensak.gui.dialogs import trip_tab
from opensak.gui.dialogs.trip_stop_dialogs import STRAIGHT, PointDialog, SortChoice, SortDialog
from opensak.gui.dialogs.trip_tab import TripStopsTab
from opensak.gui.settings import HomePoint, get_settings
from opensak.lang import load_language
from opensak.route_order import distances_km, short_order
from opensak.settings_store import get_store


# ── The order itself ──────────────────────────────────────────────────────────

def _length(order, entries, exits, back=False):
    legs = list(zip(order, order[1:])) + ([(order[-1], order[0])] if back else [])
    return sum(distance_km(*exits[a], *entries[b]) for a, b in legs)


@pytest.mark.parametrize("fixed_end, back", [(False, False), (True, False), (False, True)])
@pytest.mark.parametrize("groups", [False, True])
def test_short_order_is_close_to_the_shortest(fixed_end, back, groups):
    rng = random.Random(1525)
    for _ in range(5):
        entries = [(47 + rng.random(), 8 + rng.random()) for _ in range(7)]
        exits = [(lat + rng.random() / 10, lon) for lat, lon in entries] if groups else entries
        order = short_order(distances_km(exits, entries), fixed_end, back)
        assert sorted(order) == list(range(7))
        assert order[0] == 0 and (not fixed_end or order[-1] == 6)
        free = range(1, 6) if fixed_end else range(1, 7)
        best = min(_length([0, *p, *([6] if fixed_end else [])], entries, exits, back)
                   for p in itertools.permutations(free))
        assert _length(order, entries, exits, back) <= best * 1.05


def test_short_order_never_gets_longer():
    rng = random.Random(7)
    places = [(47 + rng.random(), 8 + rng.random()) for _ in range(60)]
    first = short_order(distances_km(places, places))
    places = [places[i] for i in first]
    again = short_order(distances_km(places, places))
    assert _length(again, places, places) <= _length(range(60), places, places) + 1e-6


@pytest.mark.parametrize("count", [1, 2])
def test_short_order_of_very_few(count):
    places = [(47.0, 8.0), (47.1, 8.0)][:count]
    assert short_order(distances_km(places, places), round_trip=True) == list(range(count))


def test_short_order_with_one_way_streets():
    # 0→1→2→3 is short, the other way round is long.
    cost = np.full((4, 4), 9.0)
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
        cost[a, b] = 1.0
    assert short_order(cost[np.ix_([0, 2, 1, 3], [0, 2, 1, 3])], round_trip=True) == [0, 2, 1, 3]


def test_short_order_of_one_place_visited_many_times():
    places = [(47.0, 8.0)] * 5
    assert sorted(short_order(distances_km(places, places))) == list(range(5))


# ── Trips ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def db(qapp):
    """GC0 … GC4 in a line going north, 0.1° apart."""
    from opensak.db.manager import get_db_manager
    get_db_manager().ensure_active_initialised()
    db_settings._reset_cache()
    with get_session() as s:
        s.add_all([Cache(gc_code=f"GC{i}", name=f"N{i}", cache_type="Traditional Cache",
                         latitude=47 + i / 10, longitude=8.0) for i in range(5)])
    yield
    dispose_engine()
    db_settings._reset_cache()


def _cache(code):
    return TripStop(KIND_CACHE, code)


def _trip(*codes):
    return Trip("T", stops=[_cache(c) for c in codes])


def _names(trip):
    return [s.gc_code if s.is_cache else s.name for s in trip.stops]


HOTEL = point_stop("Hotel", 46.9, 8.0)


def test_sort_from_the_start_to_anywhere(db):
    trip = _trip("GC0", "GC3", "GC1", "GC4", "GC2")
    old, new = trips.sort_by_distance(trip, 0)
    assert _names(trip) == ["GC0", "GC1", "GC2", "GC3", "GC4"]
    assert new == pytest.approx(distance_km(47.0, 8.0, 47.4, 8.0)) and old > new


def test_sort_with_a_fixed_end(db):
    trip = _trip("GC1", "GC4", "GC0", "GC3", "GC2")
    trips.sort_by_distance(trip, 0, end=4)
    assert (_names(trip)[0], _names(trip)[-1]) == ("GC1", "GC2")
    assert sorted(_names(trip)) == ["GC0", "GC1", "GC2", "GC3", "GC4"]


def test_round_trip_adds_the_way_back_once(db):
    trip = _trip("GC3", "GC1", "GC2")
    trip.stops.insert(0, HOTEL)
    trips.sort_by_distance(trip, 0, round_trip=True)
    assert _names(trip)[0] == _names(trip)[-1] == "Hotel"
    assert trip.is_round_trip
    trips.sort_by_distance(trip, 0, round_trip=True)
    assert _names(trip).count("Hotel") == 2
    trip.add_caches(["GC4"], with_parking=False)
    assert _names(trip)[-2:] == ["GC4", "Hotel"]    # still ends at the hotel
    trips.sort_by_distance(trip, 0)
    assert _names(trip) == ["Hotel", "GC1", "GC2", "GC3", "GC4"]


def test_the_way_back_to_a_cache_is_not_the_cache_again(db):
    trip = _trip("GC0", "GC2", "GC1")
    trips.sort_by_distance(trip, 0, round_trip=True)
    assert trip.is_round_trip and trip.stops[-1].is_point
    assert sorted(trip.cache_codes()) == ["GC0", "GC1", "GC2"]
    trip.remove_cache("GC0")
    assert not trip.is_round_trip and len(trip.stops) == 2


def test_a_round_trip_survives_a_parking_area_as_its_start(db):
    trip = _trip("GC0", "GC2", "GC1")
    trips.sort_by_distance(trip, 0, round_trip=True)
    trip.add_waypoints([TripStop(KIND_WAYPOINT, "GC0", "Lot", "PK", "Parking Area", 47.01, 8.0)])
    assert _names(trip)[0] == "Lot" and trip.is_round_trip
    trips.sort_by_distance(trip, 0, round_trip=True)
    assert len(trip.stops) == 4


def test_the_way_back_follows_when_parking_areas_are_switched(db):
    lot = TripStop(KIND_WAYPOINT, "GC0", "Lot", "PK", "Parking Area", 47.01, 8.0)
    trip = _trip("GC1", "GC2")
    trip.stops.insert(0, lot)
    trips.sort_by_distance(trip, 0, round_trip=True)
    assert trip.stops[-1].lat == 47.01
    trip.use_caches()
    assert trip.is_round_trip
    places = trips.located(trip.stops)
    assert places[0] == places[-1]


def test_the_same_start_and_end_is_a_round_trip(db):
    trip = _trip("GC0", "GC2", "GC1")
    trips.sort_by_distance(trip, 0, end=0)
    assert trip.is_round_trip


def _path(code, lat):
    return TripStop(KIND_WAYPOINT, code, f"P{code}", "TH", "Trailhead", lat, 8.0)


def test_a_trailhead_stays_before_its_cache(db):
    trip = _trip("GC0", "GC4", "GC2")
    # Beyond the cache: on its own it would be visited after it.
    trip.stops.insert(2, _path("GC2", 47.25))
    trips.sort_by_distance(trip, 0)
    assert _names(trip) == ["GC0", "PGC2", "GC2", "GC4"]


def test_a_start_or_end_inside_a_group_splits_it(db):
    trip = Trip("T", stops=[_path("GC2", 47.25), _cache("GC2"), _cache("GC0"), _cache("GC4")])
    trips.sort_by_distance(trip, 1, end=0)
    assert _names(trip)[0] == "GC2" and _names(trip)[-1] == "PGC2" and len(trip.stops) == 4
    trip = Trip("T", stops=[_path("GC2", 47.25), _cache("GC2"), _cache("GC0"), _cache("GC4")])
    trips.sort_by_distance(trip, 0, end=1)
    assert _names(trip)[0] == "PGC2" and _names(trip)[-1] == "GC2" and len(trip.stops) == 4


def test_missing_caches_are_kept_near_the_end(db):
    trip = _trip("GC0", "GONE", "GC2", "GC1")
    trips.sort_by_distance(trip, 0, end=3)
    assert _names(trip) == ["GC0", "GC2", "GONE", "GC1"]
    with pytest.raises(ValueError):
        trips.sort_by_distance(trip, 2)


def test_points_are_stored_and_drawn(db):
    book = TripBook()
    trip = book.create("T")
    assert trip.add_point(HOTEL)
    trip.add_caches(["GC1"], with_parking=False)
    assert trips.save(book)
    assert trips.load() == book
    assert [(p["number"], p["name"], p["is_cache"]) for p in trips.route_points(trip)] == [
        (1, "Hotel", False), (2, "N1", True)]


def test_a_full_trip_takes_no_point(monkeypatch):
    monkeypatch.setattr(trips, "MAX_STOPS", 1)
    trip = _trip("GC0")
    assert not trip.add_point(HOTEL) and len(trip.stops) == 1


# ── Dialogs ───────────────────────────────────────────────────────────────────

def test_point_dialog(qtbot):
    dlg = PointDialog()
    qtbot.addWidget(dlg)
    ok = dlg._buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isEnabled()
    dlg._coord.setText("nonsense")
    assert not ok.isEnabled() and dlg._hint.text() and dlg.stop() is None
    dlg._coord.setText("N47 30.000 E008 15.000")
    assert ok.isEnabled()
    assert dlg.stop().name      # the coordinate, without a name
    dlg._name.setText("Station")
    stop = dlg.stop()
    assert (stop.name, stop.lat, stop.lon) == ("Station", pytest.approx(47.5), pytest.approx(8.25))


def test_sort_dialog_choices(qtbot):
    dlg = SortDialog([(0, "A"), (2, "C")], [HOTEL], HOTEL, routing.CAR)
    qtbot.addWidget(dlg)
    assert dlg.choice() == SortChoice(HOTEL, None, True, routing.CAR)
    dlg._end.setCurrentIndex(1)
    assert dlg.choice() == SortChoice(HOTEL, None, False, routing.CAR)
    dlg._end.setCurrentIndex(4)
    dlg._start.setCurrentIndex(1)
    assert dlg.choice() == SortChoice(0, 2, False, routing.CAR)
    dlg._start.setCurrentIndex(2)       # the same as the end
    assert dlg.choice() == SortChoice(2, None, True, routing.CAR)


def test_sort_dialog_says_where_the_coordinates_go(qtbot):
    load_language("en")
    dlg = SortDialog([(0, "A")], [], 0, routing.BIKE)
    qtbot.addWidget(dlg)
    assert "routing.openstreetmap.de" in dlg._info.text()
    assert not dlg._credit.isHidden()
    dlg._mode.setCurrentIndex(0)        # the first one in the list
    assert dlg.choice().mode == STRAIGHT
    assert "routing.openstreetmap.de" not in dlg._info.text()
    assert dlg._credit.isHidden()


# ── Distances by road ─────────────────────────────────────────────────────────

class _Server:
    """Answers like OSRM: twice the straight line, in metres."""

    def __init__(self):
        self.urls = []
        self.answer = None      # an exception, or data to send instead

    def __call__(self, request, timeout, context):
        self.urls.append(request.full_url)
        assert request.get_header("User-agent").startswith("OpenSAK/")
        if isinstance(self.answer, Exception):
            raise self.answer
        data = self.answer
        if data is None:
            pairs = request.full_url.split("/driving/")[1].split("?")[0].split(";")
            places = [(float(lat), float(lon)) for lon, lat in (p.split(",") for p in pairs)]
            data = {"code": "Ok", "distances": (distances_km(places, places) * 2000).tolist()}
        return io.BytesIO(json.dumps(data).encode())


@pytest.fixture(autouse=True)
def server(monkeypatch):
    """No test asks the real one."""
    fake = _Server()
    monkeypatch.setattr(routing.urllib.request, "urlopen", fake)
    monkeypatch.setattr(routing, "_known", {})
    monkeypatch.setattr(routing, "_last_request", None)
    monkeypatch.setattr(routing, "MIN_INTERVAL", 0.0)
    return fake


A, B, C = (47.0, 8.0), (47.1, 8.0), (47.2, 8.1)


def test_fetch_asks_once_for_each_place(server):
    distances = routing.fetch(routing.FOOT, [A, B, A, C])
    assert server.urls == [
        "https://routing.openstreetmap.de/routed-foot/table/v1/driving/"
        "8.00000,47.00000;8.00000,47.10000;8.10000,47.20000"
        "?annotations=distance&generate_hints=false&skip_waypoints=true"]
    assert distances.km(A, B) == pytest.approx(2 * distance_km(*A, *B), rel=1e-3)
    assert distances.matrix([A, B], [C]).shape == (2, 1)
    routing.fetch(routing.FOOT, [C, B])
    assert len(server.urls) == 1            # known
    routing.fetch(routing.CAR, [C, B])
    assert len(server.urls) == 2            # another way to travel


def test_fetch_from_another_server(server):
    get_store().set(routing.SERVER_KEY, "https://osrm.example.org/")
    routing.fetch(routing.CAR, [A, B])
    assert server.urls[0].startswith("https://osrm.example.org/routed-car/table/")


@pytest.mark.parametrize("answer, error", [
    (URLError("no network"), routing.RoutingError),
    (TimeoutError(), routing.RoutingError),
    (HTTPError("u", 429, "Too many", Message(), io.BytesIO(b"")), routing.RoutingError),
    (HTTPError("u", 400, "Bad", Message(), io.BytesIO(b'{"code":"NoSegment"}')), routing.NoRouteError),
    ({"code": "Ok", "distances": [[0, None], [1, 0]]}, routing.NoRouteError),
    ({"code": "Ok", "distances": [[0]]}, routing.RoutingError),
    ([], routing.RoutingError),
])
def test_fetch_failures(server, answer, error):
    server.answer = answer
    with pytest.raises(routing.RoutingError) as caught:
        routing.fetch(routing.CAR, [A, B])
    assert type(caught.value) is error
    assert routing.known_km(routing.CAR, A, B) is None


def test_fetch_refuses_too_many_places(server):
    with pytest.raises(routing.RoutingError):
        routing.fetch(routing.CAR, [(47 + i / 1000, 8.0) for i in range(101)])
    assert server.urls == []


def test_requests_keep_their_distance(server, monkeypatch):
    monkeypatch.setattr(routing, "MIN_INTERVAL", 0.4)
    started = time.monotonic()
    routing.fetch(routing.CAR, [A, B])
    server.answer = URLError("no network")
    with pytest.raises(routing.RoutingError):
        routing.fetch(routing.BIKE, [A, B])
    assert time.monotonic() - started >= 0.4
    server.answer = None
    routing.fetch(routing.BIKE, [A, B])         # a failed one counts too
    assert time.monotonic() - started >= 0.8
    routing.fetch(routing.CAR, [A, B])          # known: no request, no wait
    assert len(server.urls) == 3


def test_a_request_cancelled_while_waiting_is_never_sent(server, monkeypatch):
    routing.fetch(routing.CAR, [A, B])
    monkeypatch.setattr(routing, "MIN_INTERVAL", 60.0)
    with pytest.raises(routing.CancelledError):
        routing.fetch(routing.BIKE, [A, B], cancelled=lambda: True)
    assert len(server.urls) == 1


def test_only_one_request_at_a_time(server, monkeypatch):
    running, most = [], []
    real = routing._request_table

    def _slow(mode, places):
        running.append(mode)
        most.append(len(running))
        time.sleep(0.1)
        running.pop()
        return real(mode, places)

    monkeypatch.setattr(routing, "_request_table", _slow)
    # The same trip twice: the second one uses what the first one got.
    threads = [threading.Thread(target=routing.fetch, args=(mode, [A, B]))
               for mode in (routing.CAR, routing.CAR, routing.FOOT)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert max(most) == 1 and len(server.urls) == 2


def test_sort_uses_the_road_distances(db):
    """A river: GC1 is next to GC0, but far by road."""
    class River:
        def km(self, a, b):
            return distance_km(*a, *b) + (100 if (a[0] == 47.1) != (b[0] == 47.1) else 0)

        def matrix(self, origins, targets):
            return np.array([[self.km(a, b) for b in targets] for a in origins])

    trip = _trip("GC0", "GC1", "GC2")
    trips.sort_by_distance(trip, 0, distances=River())
    assert _names(trip) == ["GC0", "GC2", "GC1"]


# ── My trip tab ───────────────────────────────────────────────────────────────

@pytest.fixture
def tab(qtbot, db):
    load_language("en")
    book = TripBook()
    book.create("T").add_caches(["GC0", "GC3", "GC1", "GC4", "GC2"], with_parking=False)
    trips.save(book)
    t = TripStopsTab([])
    qtbot.addWidget(t)
    return t


def _choose(monkeypatch, choice):
    monkeypatch.setattr(SortDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(SortDialog, "choice", lambda self: choice)


def test_tab_sort_and_undo(tab, monkeypatch):
    before = _names(trips.load().current)
    assert not tab._btn_undo.isEnabled()
    _choose(monkeypatch, SortChoice(0, None, False, STRAIGHT))
    tab._btn_sort.click()
    assert _names(trips.load().current) == ["GC0", "GC1", "GC2", "GC3", "GC4"]
    assert "shorter" in tab._status.text()
    tab._btn_undo.click()
    assert _names(trips.load().current) == before
    assert not tab._btn_undo.isEnabled()

    tab._btn_sort.click()
    tab._table.selectRow(1)
    tab._move(1)
    assert not tab._btn_undo.isEnabled()    # would throw the move away


def test_tab_sort_sends_nothing_unless_a_way_to_travel_is_chosen(tab, monkeypatch, server):
    assert trip_tab.travel_mode() == STRAIGHT
    monkeypatch.setattr(SortDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    tab._btn_sort.click()       # everything as preselected
    assert tab._btn_undo.isEnabled()
    assert server.urls == []


def test_the_way_to_travel_is_remembered(qapp):
    store = trip_tab.get_store()
    store.set(trip_tab._TRAVEL_MODE_KEY, routing.FOOT)
    assert trip_tab.travel_mode() == routing.FOOT
    store.set(trip_tab._TRAVEL_MODE_KEY, "rocket")
    assert trip_tab.travel_mode() == STRAIGHT


def test_tab_sort_cancelled(tab, monkeypatch):
    before = _names(trips.load().current)
    monkeypatch.setattr(SortDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    tab._btn_sort.click()
    assert _names(trips.load().current) == before


def test_tab_sort_between_points_that_are_not_on_the_trip(tab, monkeypatch):
    north = point_stop("North", 47.6, 8.0)
    _choose(monkeypatch, SortChoice(HOTEL, north, False, STRAIGHT))
    tab._btn_sort.click()
    assert _names(trips.load().current) == [
        "Hotel", "GC0", "GC1", "GC2", "GC3", "GC4", "North"]
    assert tab._table.item(0, 1).text() == ""


def test_tab_sort_from_a_home_point_to_a_stop(tab, monkeypatch):
    _choose(monkeypatch, SortChoice(HOTEL, 0, False, STRAIGHT))    # 0 is GC0
    tab._btn_sort.click()
    names = _names(trips.load().current)
    assert (names[0], names[-1], len(names)) == ("Hotel", "GC0", 6)


def test_tab_sort_respects_the_limit(tab, monkeypatch):
    before = _names(trips.load().current)
    monkeypatch.setattr(trips, "MAX_STOPS", 5)
    _choose(monkeypatch, SortChoice(0, None, True, STRAIGHT))
    tab._btn_sort.click()
    assert _names(trips.load().current) == before


def test_tab_adds_home_points_and_coordinates(tab, monkeypatch):
    get_settings().home_points = [HomePoint("Cottage", 47.05, 8.0)]
    tab._fill_home_menu()
    next(a for a in tab._menu_home.actions() if a.text() == "Cottage").trigger()
    monkeypatch.setattr(trip_tab.PointDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(trip_tab.PointDialog, "stop", lambda self: HOTEL)
    tab._act_add_point.trigger()
    assert _names(trips.load().current)[-2:] == ["Cottage", "Hotel"]


def test_tab_sort_by_road(tab, monkeypatch, qtbot, server):
    _choose(monkeypatch, SortChoice(HOTEL, None, True, routing.CAR))
    assert "straight" in tab.summary()
    straight = tab._length_km
    tab._btn_sort.click()
    qtbot.waitUntil(lambda: tab._sorted is not None)
    names = _names(trips.load().current)
    assert names[0] == names[-1] == "Hotel" and len(names) == 7
    assert len(server.urls) == 1
    # The table and the total show the distances by road, also after a move.
    assert "Driving" in tab.summary()
    assert tab._length_km == pytest.approx(2 * 2 * distance_km(46.9, 8.0, 47.4, 8.0), rel=1e-3)
    tab._table.selectRow(2)
    tab._move(1)
    assert "Driving" in tab.summary() and tab._length_km > straight
    assert trip_tab.travel_mode() == routing.CAR


@pytest.mark.parametrize("answer", [URLError("no network"), {"distances": [[0, None]] * 2}])
def test_tab_sort_by_road_fails(tab, monkeypatch, qtbot, server, answer):
    before = _names(trips.load().current)
    server.answer = answer
    shown = []
    monkeypatch.setattr(trip_tab.QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    _choose(monkeypatch, SortChoice(0, None, True, routing.BIKE))
    tab._btn_sort.click()
    qtbot.waitUntil(lambda: bool(shown))
    assert "Straight line" in shown[0]
    assert _names(trips.load().current) == before
    assert tab._progress is None


def test_tab_sort_by_road_cancelled(tab, monkeypatch, qtbot):
    before = _names(trips.load().current)
    _choose(monkeypatch, SortChoice(0, None, True, routing.CAR))
    tab._sort()
    worker = tab._worker
    tab._progress.canceled.emit()     # what its button does
    qtbot.waitUntil(lambda: worker not in trip_tab._RoadWorker._running)
    assert _names(trips.load().current) == before and tab._sorted is None


def test_tab_sort_by_road_too_many_places(tab, monkeypatch, server):
    shown = []
    monkeypatch.setattr(routing, "MAX_PLACES", 4)
    monkeypatch.setattr(trip_tab.QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    _choose(monkeypatch, SortChoice(0, None, True, routing.CAR))
    tab._btn_sort.click()
    assert len(shown) == 1 and server.urls == []


def test_the_planner_keeps_its_buttons_in_view(qtbot, tab):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QScrollArea

    from opensak.gui.dialogs.trip_dialog import TripPlannerDialog
    dlg = TripPlannerDialog(caches=[])      # opens on the trip
    qtbot.addWidget(dlg)
    dlg.show()
    view = dlg.findChild(QScrollArea).viewport()

    def _bottom():
        button = dlg._btn_export_gps
        return button.mapTo(dlg, QPoint(0, button.height())).y()

    def _view_bottom():
        return view.mapTo(dlg, QPoint(0, view.height())).y()

    qtbot.wait(100)
    assert _bottom() <= _view_bottom()
    before = _bottom()
    dlg._trip_tab._status.setText("No shorter order found for this start and end.")
    qtbot.wait(50)
    assert _bottom() == before
    dlg._trip_tab._status.setText("A long message. " * 15)
    qtbot.wait(50)
    assert _bottom() <= _view_bottom()


def _offered(tab, monkeypatch):
    """What the dialog has preselected."""
    choices = []

    def _exec(self):
        choices.append(self.choice())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(SortDialog, "exec", _exec)
    tab._sort()
    return choices[0]


def test_the_centre_point_is_start_and_end_by_default(tab, monkeypatch):
    settings = get_settings()
    settings.home_points = [HomePoint("Cottage", 47.05, 8.0), HomePoint("Hut", 47.3, 8.2)]
    settings.set_active_home(HomePoint("Hut", 47.3, 8.2))
    choice = _offered(tab, monkeypatch)
    assert (choice.start.name, choice.end, choice.round_trip) == ("Hut", None, True)
    assert choice.mode == STRAIGHT
    # Once it is on the trip, that stop is offered instead of another one.
    tab._add_point(point_stop("Hut", 47.3, 8.2))
    assert _offered(tab, monkeypatch).start == 5


def test_without_a_centre_point_the_first_stop_is_the_start(tab, monkeypatch):
    monkeypatch.setattr(trip_tab, "_centre_stop", lambda: None)
    choice = _offered(tab, monkeypatch)
    assert (choice.start, choice.round_trip) == (0, True)


def test_the_built_in_centre_does_not_count(qapp):
    settings = get_settings()
    settings.active_home_name = ""
    settings.home_lat, settings.home_lon = trip_tab._UNSET_CENTRE
    assert trip_tab._centre_stop() is None
