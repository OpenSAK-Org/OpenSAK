"""
src/opensak/db/trips.py — saved trips: ordered lists of stops (#1525).

A trip is a named list of stops in the order they are visited. A stop is a
cache, a child waypoint of a cache (a parking area, a trailhead, …) or a point
of its own (a home point, a typed coordinate).

A cache has one stop: itself, or one of its parking areas instead. Either way
it is "on the trip" (Trip.cache_codes), and is exported.

Trips belong to the database their caches are in. They are stored in its
companion database (companion.py), which is copied, moved, renamed, backed up
and deleted with it:

    trips        one row per trip
    trip_stops   its stops, by position

Both are registered as free, not cache-linked: stops must not vanish with
their cache. The tables, and the companion itself, are made when the first
trip is saved. Which trip is the current one is a setting of the database
(db_settings.py), as it changes without the trips changing.

A cache stop only names its cache by GC code: name, coordinates and status
are always read from the database, so a corrected coordinate applies at once.
A cache that is deleted or moved away stays on the trip as a missing one. A
waypoint stop holds a copy of the waypoint, because an import may replace the
waypoint's row and waypoints have no reliable key of their own (#536).

The changing methods of TripBook work in memory; save() stores the result.
Qt-free, so a macro binding can reuse it later.
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from opensak.db import companion, db_settings
from opensak.geodesy import distance_km
from opensak.route_order import Distances, LatLon, StraightLine, short_order

logger = logging.getLogger(__name__)

CURRENT_KEY = "trips.current"   # in db_settings: id of the current trip
TRIPS_TABLE = "trips"
STOPS_TABLE = "trip_stops"

KIND_CACHE = "cache"
KIND_WAYPOINT = "waypoint"
KIND_POINT = "point"

# A trip is a day out or a holiday, not a database: the limit keeps the
# planner's table small.
MAX_STOPS = 1000
# GC codes per SELECT, well below SQLite's bound-parameter limit.
_CHUNK = 500

_PARKING_TYPES = ("parking area", "parking")

_SCHEMA = (
    f"""CREATE TABLE IF NOT EXISTS {TRIPS_TABLE} (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {STOPS_TABLE} (
        trip_id TEXT NOT NULL REFERENCES {TRIPS_TABLE}(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('{KIND_CACHE}', '{KIND_WAYPOINT}', '{KIND_POINT}')),
        gc_code TEXT,
        name TEXT,
        prefix TEXT,
        wp_type TEXT,
        lat REAL,
        lon REAL,
        PRIMARY KEY (trip_id, position)
    )""",
    f"CREATE INDEX IF NOT EXISTS ix_trip_stops_gc ON {STOPS_TABLE} (gc_code)",
)
_TABLES = {TRIPS_TABLE: "Trips", STOPS_TABLE: "Stops of the trips"}


# ── Stops ─────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TripStop:
    kind: str
    # Of the cache, or of the waypoint's parent cache. A point has none, but
    # for the way back to a cache or waypoint (see Trip.is_round_trip).
    gc_code: str
    # Of the waypoint or point; of a cache only what to show once it is missing.
    name: str = ""
    # Waypoint stops only.
    prefix: str = ""
    wp_type: str = ""
    # Not of a cache.
    lat: Optional[float] = None
    lon: Optional[float] = None

    @property
    def is_cache(self) -> bool:
        return self.kind == KIND_CACHE

    @property
    def is_waypoint(self) -> bool:
        return self.kind == KIND_WAYPOINT

    @property
    def is_point(self) -> bool:
        return self.kind == KIND_POINT

    @property
    def is_parking(self) -> bool:
        return self.is_waypoint and is_parking_type(self.wp_type)

    @property
    def stands_for_cache(self) -> bool:
        """True for a cache and for a parking area, which is on a trip
        instead of its cache."""
        return self.is_cache or self.is_parking

    def same_place(self, other: "TripStop") -> bool:
        """True if *other* is the same cache or the same waypoint."""
        if self.kind != other.kind or self.gc_code != other.gc_code:
            return False
        if self.is_cache:
            return True
        return (self.prefix, self.name, self.lat, self.lon) == (
            other.prefix, other.name, other.lat, other.lon)

    @property
    def _row(self) -> tuple[Any, ...]:
        """The columns of STOPS_TABLE from ``kind`` on."""
        return (self.kind, self.gc_code or None, self.name, self.prefix, self.wp_type, self.lat, self.lon)

    @classmethod
    def _from_row(cls, row: tuple[Any, ...]) -> Optional["TripStop"]:
        """The stop stored as *row*, or None for one this version can't use."""
        kind, gc_code, name, prefix, wp_type, lat, lon = row
        if kind not in (KIND_CACHE, KIND_WAYPOINT, KIND_POINT):
            return None
        if not gc_code and kind != KIND_POINT:
            return None
        if kind != KIND_CACHE and (lat is None or lon is None):
            return None
        return cls(kind, gc_code or "", name or "", prefix or "", wp_type or "", lat, lon)


def is_parking_type(wp_type: Optional[str]) -> bool:
    return (wp_type or "").strip().lower() in _PARKING_TYPES


def waypoint_stop(gc_code: str, wp: Any) -> Optional[TripStop]:
    """A stop for the child waypoint *wp* of cache *gc_code*, or None if it
    has no coordinates (0/0 means hidden ones, #546)."""
    if not wp.latitude or not wp.longitude:
        return None
    return TripStop(KIND_WAYPOINT, gc_code, wp.name or "", wp.prefix or "",
                    wp.wp_type or "", wp.latitude, wp.longitude)


def point_stop(name: str, lat: float, lon: float) -> TripStop:
    """A stop that belongs to no cache."""
    return TripStop(KIND_POINT, "", name, lat=lat, lon=lon)


# ── Trips ─────────────────────────────────────────────────────────────────────

@dataclass
class AddResult:
    """What adding to a trip did."""

    caches: int = 0
    waypoints: int = 0
    already: int = 0        # were on the trip before
    over_limit: int = 0     # left out: the trip has MAX_STOPS stops

    @property
    def added(self) -> int:
        return self.caches + self.waypoints


@dataclass
class Trip:
    name: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    stops: list[TripStop] = field(default_factory=list)

    def cache_codes(self) -> list[str]:
        """GC codes of the caches on the trip, themselves or as their parking
        area, in trip order."""
        return list(dict.fromkeys(s.gc_code for s in self.stops if s.stands_for_cache))

    def cache_positions(self) -> dict[str, int]:
        """The place of each cache on the trip (or of its parking area),
        counted from 1 over all stops, as the planner and the map number them."""
        positions: dict[str, int] = {}
        for number, stop in enumerate(self.stops, start=1):
            if stop.stands_for_cache:
                positions.setdefault(stop.gc_code, number)
        return positions

    def has_cache(self, gc_code: str) -> bool:
        return self._cache_row(gc_code) is not None

    def _cache_row(self, gc_code: str) -> Optional[int]:
        return next((i for i, s in enumerate(self.stops)
                     if s.stands_for_cache and s.gc_code == gc_code), None)

    @property
    def is_round_trip(self) -> bool:
        """True if the last stop is the way back to the first one."""
        if len(self.stops) < 2 or not self.stops[-1].is_point:
            return False
        first, last = self.stops[0], self.stops[-1]
        if not first.is_point:      # a cache may have been replaced by its parking
            return first.gc_code == last.gc_code
        return (first.lat, first.lon) == (last.lat, last.lon)

    def _new_end(self) -> int:
        """Where a stop is added: at the end, but before the way back."""
        return len(self.stops) - self.is_round_trip

    def add_caches(self, gc_codes: Iterable[str], with_parking: bool) -> AddResult:
        """Add caches of the active database at the end, in the given order.

        *with_parking* takes a cache's nearest parking area instead of the
        cache, if it has one. A cache with another waypoint on the trip goes
        right after that waypoint instead of to the end.
        """
        result = AddResult()
        codes = list(dict.fromkeys(c for c in gc_codes if c))
        on_trip = set(self.cache_codes())
        new = [c for c in codes if c not in on_trip]
        result.already = len(codes) - len(new)
        found = _load_places(new)
        for code in new:
            place = found.get(code)
            if place is None:
                continue
            if len(self.stops) >= MAX_STOPS:
                result.over_limit += 1
                continue
            own = [i for i, s in enumerate(self.stops)
                   if s.is_waypoint and s.gc_code == code]
            at = own[-1] + 1 if own else self._new_end()
            parking = place.nearest_parking() if with_parking else None
            self.stops.insert(at, parking or TripStop(KIND_CACHE, code, place.name))
            result.caches += 1
        return result

    def add_waypoints(self, stops: Iterable[TripStop]) -> AddResult:
        """Add waypoint stops. A parking area replaces its cache, or another
        parking area of it. Others go before their cache (a trailhead is where
        the way to it starts), but after its parking area; or to the end."""
        result = AddResult()
        for stop in stops:
            row = self._cache_row(stop.gc_code)
            if any(stop.same_place(s) for s in self.stops):
                result.already += 1
            elif stop.is_parking and row is not None:
                self.stops[row] = stop
                result.waypoints += 1
            elif len(self.stops) >= MAX_STOPS:
                result.over_limit += 1
            else:
                if row is None:
                    row = self._new_end()
                elif self.stops[row].is_parking:
                    row += 1
                self.stops.insert(row, stop)
                result.waypoints += 1
        return result

    def add_point(self, stop: TripStop) -> bool:
        """Add a point; False if the trip is full. The same one may be on the
        trip more than once: a hotel is left and returned to."""
        if len(self.stops) >= MAX_STOPS:
            return False
        self.stops.insert(self._new_end(), stop)
        return True

    def use_parking(self) -> int:
        """Put the nearest parking area in place of every cache that has one;
        the number of caches replaced."""
        codes = [s.gc_code for s in self.stops if s.is_cache]
        parked = {s.gc_code for s in self.stops if s.is_parking}
        found = _load_places(codes)
        stops: list[TripStop] = []
        replaced = 0
        for stop in self.stops:
            place = found.get(stop.gc_code) if stop.is_cache else None
            parking = place.nearest_parking() if place is not None else None
            if stop.is_cache and stop.gc_code in parked:
                replaced += 1       # its parking area is a stop already
            elif parking is not None:
                # Before the waypoints that led to the cache: parking is first.
                at = len(stops)
                while at and stops[at - 1].is_waypoint and stops[at - 1].gc_code == stop.gc_code:
                    at -= 1
                stops.insert(at, parking)
                replaced += 1
            else:
                stops.append(stop)
        self._replace_stops(stops)
        return replaced

    def use_caches(self) -> int:
        """The reverse of use_parking(): put the cache in place of its parking
        areas; the number of caches that are a stop again. A parking area whose
        cache is missing from the database stays."""
        found = _load_places([s.gc_code for s in self.stops if s.is_parking])
        done = {s.gc_code for s in self.stops if s.is_cache}
        stops: list[TripStop] = []
        replaced = 0
        waiting: Optional[TripStop] = None
        for stop in self.stops:
            # After the waypoints that lead from the parking area to the cache.
            if waiting is not None and not (
                    stop.is_waypoint and stop.gc_code == waiting.gc_code):
                stops.append(waiting)
                waiting = None
            if not stop.is_parking or stop.gc_code not in found:
                stops.append(stop)
            elif stop.gc_code not in done:
                done.add(stop.gc_code)
                waiting = TripStop(KIND_CACHE, stop.gc_code, found[stop.gc_code].name)
                replaced += 1
        if waiting is not None:
            stops.append(waiting)
        self._replace_stops(stops)
        return replaced

    def _replace_stops(self, stops: list[TripStop]) -> None:
        """Take over *stops*; the way back leads to the first of them."""
        round_trip = self.is_round_trip
        self.stops = stops
        if round_trip and not stops[0].is_point:
            place = located(stops[:1])[0]
            if place is not None:
                lat, lon, name = place
                stops[-1] = TripStop(KIND_POINT, stops[0].gc_code, name, lat=lat, lon=lon)

    def remove_cache(self, gc_code: str) -> int:
        """Remove a cache together with its waypoints; the number of stops
        removed."""
        before = len(self.stops)
        self.stops = [s for s in self.stops if s.gc_code != gc_code]
        return before - len(self.stops)

    def remove_rows(self, rows: Iterable[int]) -> None:
        drop = set(rows)
        self.stops = [s for i, s in enumerate(self.stops) if i not in drop]

    def move_rows(self, rows: Iterable[int], step: int) -> list[int]:
        """Move the stops at *rows* one place up (step=-1) or down (step=1),
        keeping their order; the new rows. Nothing moves when one of them is
        at the edge already."""
        picked = sorted(set(rows), reverse=step > 0)
        if not picked or not all(0 <= r + step < len(self.stops) for r in picked):
            return sorted(picked)
        for r in picked:
            self.stops[r], self.stops[r + step] = self.stops[r + step], self.stops[r]
        return sorted(r + step for r in picked)


@dataclass
class TripBook:
    """All trips of the active database and which one is the current one,
    the one caches are added to."""

    trips: list[Trip] = field(default_factory=list)
    current_id: str = ""
    # Deleted since the last save(). Only these are deleted from the file, so
    # a book that couldn't be read doesn't wipe the trips when it is saved.
    _deleted: set[str] = field(default_factory=set, repr=False, compare=False)

    @property
    def current(self) -> Optional[Trip]:
        for trip in self.trips:
            if trip.id == self.current_id:
                return trip
        return self.trips[0] if self.trips else None

    def create(self, name: str) -> Trip:
        """Add an empty trip and make it the current one."""
        trip = Trip(name)
        self.trips.append(trip)
        self.current_id = trip.id
        return trip

    def current_or_new(self, default_name: str) -> Trip:
        return self.current or self.create(default_name)

    def delete_current(self) -> None:
        trip = self.current
        if trip is not None:
            self.trips.remove(trip)
            self._deleted.add(trip.id)
            self.current_id = self.trips[0].id if self.trips else ""


def load() -> TripBook:
    """The trips of the active database. Stops this version can't use are
    left out; so are all trips, with a log entry, if they can't be read."""
    book = TripBook()
    db_path = _active_path()
    if db_path is None or not _usable(db_path):
        return book
    try:
        conn = _connect(db_path)
        try:
            if _owned(conn):
                book.trips = _read_trips(conn)
        finally:
            conn.close()
    except (companion.CompanionError, sqlite3.Error) as exc:
        logger.warning("trips: cannot read the trips of %s: %s", db_path, exc)
    book.current_id = str(db_settings.get_value(CURRENT_KEY, None) or "")
    return book


def save(book: TripBook) -> bool:
    """Store *book* in the active database; False if that failed (no
    database open, a read-only file, an unusable companion)."""
    db_path = _active_path()
    if db_path is None:
        return False
    # Without a trip there is no reason to create a companion.
    if book.trips or companion.exists(db_path):
        try:
            _write(db_path, book)
        except (companion.CompanionError, sqlite3.Error) as exc:
            logger.warning("trips: cannot save the trips of %s: %s", db_path, exc)
            return False
    book._deleted.clear()
    current = book.current
    current_id = current.id if current else ""
    # set_value() only logs a failed write; its cache then keeps the old value.
    db_settings.set_value(CURRENT_KEY, None, current_id)
    return db_settings.get_value(CURRENT_KEY, None) == current_id


def _active_path() -> Optional[Path]:
    from opensak.db.database import get_engine
    try:
        database = get_engine().url.database
    except RuntimeError:    # no database open
        return None
    return Path(database) if database else None


def _usable(db_path: Path) -> bool:
    if not companion.exists(db_path):
        return False
    found = companion.status(db_path)
    if found is companion.Status.MISSING:   # not looked at yet
        found = companion.prepare(db_path)
    return found is companion.Status.OK


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(companion.companion_path(db_path)), timeout=30,
                           isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _owned(conn: sqlite3.Connection) -> bool:
    """True if the trip tables are there. Raises CompanionError if a macro
    already made a table or view with one of their names."""
    present = companion.objects(conn, "main")
    registry = companion.registry(conn, "main")
    found = [name for name in _TABLES if name in present]
    for name in found:
        if registry.get(name, {}).get("owner") != companion.OWNER_OPENSAK:
            raise companion.CompanionError(f"the table {name} belongs to a macro")
    return len(found) == len(_TABLES)


def _read_trips(conn: sqlite3.Connection) -> list[Trip]:
    by_id = {
        trip_id: Trip(name, trip_id) for trip_id, name in conn.execute(
            f"SELECT id, name FROM {TRIPS_TABLE} ORDER BY created_at, rowid")
    }
    for trip_id, *row in conn.execute(
        f"SELECT trip_id, kind, gc_code, name, prefix, wp_type, lat, lon FROM {STOPS_TABLE} "
        "ORDER BY trip_id, position"
    ):
        stop = TripStop._from_row(tuple(row))
        if stop is not None and trip_id in by_id:
            by_id[trip_id].stops.append(stop)
    return list(by_id.values())


def _write(db_path: Path, book: TripBook) -> None:
    """Store the new and changed trips of *book* and delete its deleted ones,
    in one transaction."""
    companion.create(db_path)
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if not _owned(conn):
                for ddl in _SCHEMA:
                    conn.execute(ddl)
                for name, description in _TABLES.items():
                    companion.register(conn, name, companion.OWNER_OPENSAK, "OpenSAK",
                                       companion.KIND_FREE, description=description,
                                       schema="main")
            conn.executemany(f"DELETE FROM {TRIPS_TABLE} WHERE id = ?",
                             [(trip_id,) for trip_id in book._deleted])
            stored = {trip.id: trip for trip in _read_trips(conn)}
            for trip in book.trips:
                # An unchanged trip is left alone, with any stops of a newer
                # version that _read_trips() skipped.
                if stored.get(trip.id) != trip:
                    _write_trip(conn, trip)
        except BaseException:
            conn.rollback()
            raise
        conn.commit()
    finally:
        conn.close()


def _write_trip(conn: sqlite3.Connection, trip: Trip) -> None:
    now = companion._now()
    conn.execute(
        f"INSERT INTO {TRIPS_TABLE} (id, name, created_at, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET name = excluded.name, updated_at = excluded.updated_at",
        (trip.id, trip.name, now, now),
    )
    conn.execute(f"DELETE FROM {STOPS_TABLE} WHERE trip_id = ?", (trip.id,))
    conn.executemany(
        f"INSERT INTO {STOPS_TABLE} (trip_id, position, kind, gc_code, name, prefix, wp_type, "
        "lat, lon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(trip.id, position, *stop._row) for position, stop in enumerate(trip.stops)],
    )


def route_points(trip: Trip) -> list[dict[str, Any]]:
    """The trip's stops for the map: number, coordinates (corrected ones if
    set) and name, in trip order.

    The number is the stop's place in the trip, as in the planner's table, so
    a stop that can't be shown (its cache is missing) leaves a gap.
    """
    return [
        {"number": number, "lat": place[0], "lon": place[1], "gc_code": stop.gc_code,
         "name": place[2], "is_cache": stop.is_cache}
        for number, (stop, place) in enumerate(zip(trip.stops, located(trip.stops)), start=1)
        if place is not None
    ]


def located(stops: list[TripStop]) -> list[Optional[tuple[float, float, str]]]:
    """Latitude, longitude (corrected ones if set) and name of each stop;
    None for one without coordinates or whose cache is missing."""
    places = _load_places([s.gc_code for s in stops if s.is_cache])
    result: list[Optional[tuple[float, float, str]]] = []
    for stop in stops:
        lat, lon, name = stop.lat, stop.lon, stop.name
        if stop.is_cache:
            place = places.get(stop.gc_code)
            lat, lon, name = (place.lat, place.lon, place.name) if place else (None, None, "")
        result.append((lat, lon, name) if lat and lon else None)
    return result


# ── Shortest order ────────────────────────────────────────────────────────────

def sort_by_distance(trip: Trip, start: int, end: Optional[int] = None,
                     round_trip: bool = False,
                     distances: Optional[Distances] = None) -> tuple[float, float]:
    """
    Put the stops in a short order (route_order.py), by straight-line distance
    or by *distances*, e.g. from routing.fetch().

    The stop at index *start* becomes the first, the one at *end* the last;
    without *end* the trip may end anywhere. *round_trip* adds the way back
    to the start as a last stop; one that is there already is replaced.
    Waypoints next to their cache stay with it, in their order. Stops that
    can't be located go to the end.

    Returns the length in km with these ends, in the old and the new order.
    """
    distances = distances or StraightLine()
    stops = trip.stops[:-1] if trip.is_round_trip else list(trip.stops)
    places = located(stops)
    if places[start] is None or (end is not None and places[end] is None):
        raise ValueError("the start and the end need coordinates")
    if end == start:
        end, round_trip = None, True

    groups = _groups(stops, [i for i, place in enumerate(places) if place], start, end)
    first = next(g for g in groups if g[0] == start)
    last = next((g for g in groups if g[-1] == end), None)
    given = [first, *(g for g in groups if g is not first and g is not last)]
    if last is not None:
        given.append(last)

    def coords(i: int) -> LatLon:
        place = places[i]
        assert place is not None
        return place[0], place[1]

    def length(ordered: list[list[int]]) -> float:
        path = [coords(i) for group in ordered for i in group]
        if round_trip:
            path.append(coords(start))
        return sum(distances.km(a, b) for a, b in zip(path, path[1:]))

    cost = distances.matrix([coords(g[-1]) for g in given], [coords(g[0]) for g in given])
    order = short_order(cost, fixed_end=last is not None, round_trip=round_trip)
    best = [given[i] for i in order]

    new = [stops[i] for group in best for i in group]
    unknown = [s for s, place in zip(stops, places) if place is None]
    at = len(new) - (end is not None)
    new[at:at] = unknown
    if round_trip:
        lat, lon = coords(start)
        name = (places[start] or (0, 0, ""))[2]
        new.append(TripStop(KIND_POINT, stops[start].gc_code, name, lat=lat, lon=lon))
    trip.stops = new
    return length(given), length(best)


def _groups(stops: list[TripStop], indexes: list[int], start: int,
            end: Optional[int]) -> list[list[int]]:
    """*indexes* in groups that stay together: neighbours of the same cache.
    *start* is the first of its group and *end* the last of its own."""
    apart = end is not None and stops[start].gc_code == stops[end].gc_code
    groups: list[list[int]] = []
    for i in indexes:
        previous = groups[-1][-1] if groups else None
        if (previous is None or i == start or previous == end
                or (apart and previous == start)
                or stops[i].is_point or stops[previous].is_point
                or stops[i].gc_code != stops[previous].gc_code):
            groups.append([i])
        else:
            groups[-1].append(i)
    return groups


def user_sort_overwrites(trip: Trip) -> int:
    """How many caches of the trip have a UserSort that write_user_sort()
    would replace with another number."""
    numbers = trip.cache_positions()
    return sum(1 for code, value in _user_sort_values(list(numbers)).items()
               if value is not None and value != numbers[code])


def write_user_sort(trip: Trip) -> int:
    """Store the trip's stop numbers (Trip.cache_positions) in the UserSort of
    its caches, all or none; the number of caches that have theirs now. Other
    caches, and those missing from the database, are left alone."""
    from sqlalchemy import bindparam, update

    from opensak.db.database import get_session
    from opensak.db.models import Cache

    numbers = trip.cache_positions()
    stored = _user_sort_values(list(numbers))
    rows = [{"code": code, "number": numbers[code]}
            for code, value in stored.items() if value != numbers[code]]
    if rows:
        with get_session() as session:
            session.connection().execute(
                update(Cache).where(Cache.gc_code == bindparam("code"))
                .values(user_sort=bindparam("number")), rows)
    return len(stored)


def _user_sort_values(gc_codes: list[str]) -> dict[str, Optional[int]]:
    """UserSort by GC code, of the caches that are in the database."""
    from opensak.db.database import get_session
    from opensak.db.models import Cache

    values: dict[str, Optional[int]] = {}
    with get_session() as session:
        for start in range(0, len(gc_codes), _CHUNK):
            values.update(
                (code, value) for code, value in
                session.query(Cache.gc_code, Cache.user_sort)
                .filter(Cache.gc_code.in_(gc_codes[start:start + _CHUNK])))
    return values


def load_caches(gc_codes: Iterable[str]) -> dict[str, Any]:
    """The Cache objects of *gc_codes* by GC code, usable after the session
    is closed: with the user note (corrected coordinates) and the texts, but
    without logs and waypoints. Codes not in the database are left out."""
    from sqlalchemy.orm import joinedload, undefer

    from opensak.db.database import get_session
    from opensak.db.models import Cache

    codes = list(dict.fromkeys(gc_codes))
    caches: dict[str, Any] = {}
    if not codes:
        return caches
    with get_session() as session:
        for start in range(0, len(codes), _CHUNK):
            rows = (
                session.query(Cache)
                .options(
                    joinedload(Cache.user_note),
                    undefer(Cache.short_description),
                    undefer(Cache.long_description),
                    undefer(Cache.encoded_hints),
                )
                .filter(Cache.gc_code.in_(codes[start:start + _CHUNK]))
            )
            caches.update((c.gc_code, c) for c in rows)
    return caches


# ── Internals ─────────────────────────────────────────────────────────────────

@dataclass
class _Place:
    """What adding a cache needs to know about it."""

    name: str
    lat: Optional[float]    # corrected coordinates if set
    lon: Optional[float]
    parkings: list[TripStop] = field(default_factory=list)

    def nearest_parking(self) -> Optional[TripStop]:
        if not self.parkings:
            return None
        lat, lon = self.lat, self.lon
        if lat is None or lon is None:
            return self.parkings[0]
        return min(self.parkings,
                   key=lambda p: distance_km(lat, lon, p.lat or 0.0, p.lon or 0.0))


def _load_places(gc_codes: list[str]) -> dict[str, _Place]:
    from sqlalchemy import func

    from opensak.db.database import get_session
    from opensak.db.models import Cache, UserNote, Waypoint

    places: dict[str, _Place] = {}
    if not gc_codes:
        return places
    with get_session() as session:
        for start in range(0, len(gc_codes), _CHUNK):
            chunk = gc_codes[start:start + _CHUNK]
            for code, name, lat, lon, corrected, c_lat, c_lon in (
                session.query(Cache.gc_code, Cache.name, Cache.latitude, Cache.longitude,
                              UserNote.is_corrected, UserNote.corrected_lat, UserNote.corrected_lon)
                .outerjoin(UserNote, UserNote.cache_id == Cache.id)
                .filter(Cache.gc_code.in_(chunk))
            ):
                if corrected and c_lat is not None and c_lon is not None:
                    lat, lon = c_lat, c_lon
                places[code] = _Place(name or "", lat, lon)
            for code, wp in (
                session.query(Cache.gc_code, Waypoint)
                .join(Waypoint, Waypoint.cache_id == Cache.id)
                .filter(Cache.gc_code.in_(chunk))
                .filter(func.lower(func.trim(Waypoint.wp_type)).in_(_PARKING_TYPES))
                .order_by(Waypoint.id)
            ):
                stop = waypoint_stop(code, wp)
                if stop is not None:
                    places[code].parkings.append(stop)
    return places
