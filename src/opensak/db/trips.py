"""
src/opensak/db/trips.py — saved trips: ordered lists of stops (#1525).

A trip is a named list of stops in the order they are visited. A stop is a
cache or a child waypoint of a cache (a parking area, a trailhead, …).

Trips belong to the database their caches are in and are stored as one JSON
value in its settings table (db_settings.py), so they travel with the file
and need no schema migration.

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
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from opensak.db import db_settings
from opensak.geodesy import distance_km

logger = logging.getLogger(__name__)

SETTINGS_KEY = "trips"

KIND_CACHE = "cache"
KIND_WAYPOINT = "waypoint"

# A trip is a day out or a holiday, not a database: the limit keeps the JSON
# value and the planner's table small.
MAX_STOPS = 1000
# Parking areas closer together than this are the same one: neighbouring
# caches often list the same car park with slightly different coordinates.
SAME_PARKING_KM = 0.03
# GC codes per SELECT, well below SQLite's bound-parameter limit.
_CHUNK = 500

_PARKING_TYPES = ("parking area", "parking")


# ── Stops ─────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TripStop:
    kind: str
    gc_code: str            # of the cache, or of the waypoint's parent cache
    # Of the waypoint; of a cache only what to show once it is missing.
    name: str = ""
    # Waypoint stops only.
    prefix: str = ""
    wp_type: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None

    @property
    def is_cache(self) -> bool:
        return self.kind == KIND_CACHE

    @property
    def is_parking(self) -> bool:
        return not self.is_cache and is_parking_type(self.wp_type)

    def same_place(self, other: "TripStop") -> bool:
        """True if *other* is the same cache or the same waypoint."""
        if self.kind != other.kind or self.gc_code != other.gc_code:
            return False
        if self.is_cache:
            return True
        return (self.prefix, self.name, self.lat, self.lon) == (
            other.prefix, other.name, other.lat, other.lon)

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {"kind": self.kind, "gc": self.gc_code, "name": self.name}
        if not self.is_cache:
            data.update(prefix=self.prefix, type=self.wp_type, lat=self.lat, lon=self.lon)
        return data

    @classmethod
    def from_json(cls, data: Any) -> Optional["TripStop"]:
        """The stop stored as *data*, or None if it can't be read."""
        if not isinstance(data, dict) or not data.get("gc"):
            return None
        gc_code, name = str(data["gc"]), str(data.get("name") or "")
        if data.get("kind") == KIND_CACHE:
            return cls(KIND_CACHE, gc_code, name)
        if data.get("kind") != KIND_WAYPOINT:
            return None
        try:
            lat, lon = float(data["lat"]), float(data["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        return cls(KIND_WAYPOINT, gc_code, name, str(data.get("prefix") or ""),
                   str(data.get("type") or ""), lat, lon)


def is_parking_type(wp_type: Optional[str]) -> bool:
    return (wp_type or "").strip().lower() in _PARKING_TYPES


def waypoint_stop(gc_code: str, wp: Any) -> Optional[TripStop]:
    """A stop for the child waypoint *wp* of cache *gc_code*, or None if it
    has no coordinates (0/0 means hidden ones, #546)."""
    if not wp.latitude or not wp.longitude:
        return None
    return TripStop(KIND_WAYPOINT, gc_code, wp.name or "", wp.prefix or "",
                    wp.wp_type or "", wp.latitude, wp.longitude)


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
        """GC codes of the caches on the trip, in trip order."""
        return [s.gc_code for s in self.stops if s.is_cache]

    def has_cache(self, gc_code: str) -> bool:
        return any(s.is_cache and s.gc_code == gc_code for s in self.stops)

    def add_caches(self, gc_codes: Iterable[str], with_parking: bool) -> AddResult:
        """Append caches of the active database, in the given order.

        *with_parking* puts each cache's nearest parking area before it,
        unless a parking of that cache, or one at the same place, is on the
        trip already. A cache with a waypoint on the trip goes right after
        that waypoint instead of to the end.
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
            own = [i for i, s in enumerate(self.stops) if s.gc_code == code]
            at = own[-1] + 1 if own else len(self.stops)
            stops = [TripStop(KIND_CACHE, code, place.name)]
            if with_parking:
                parking = self._parking_to_add(place)
                if parking is not None:
                    stops.insert(0, parking)
            if len(self.stops) + len(stops) > MAX_STOPS:
                result.over_limit += 1
                continue
            self.stops[at:at] = stops
            result.caches += 1
            result.waypoints += len(stops) - 1
        return result

    def add_waypoints(self, stops: Iterable[TripStop]) -> AddResult:
        """Add waypoint stops: before their cache if that is on the trip
        (a parking or trailhead is where the way to it starts), else at the
        end."""
        result = AddResult()
        for stop in stops:
            if any(stop.same_place(s) for s in self.stops):
                result.already += 1
            elif len(self.stops) >= MAX_STOPS:
                result.over_limit += 1
            else:
                self._insert_before_cache(stop)
                result.waypoints += 1
        return result

    def add_missing_parking(self) -> AddResult:
        """Add the nearest parking area for every cache on the trip that has
        one and doesn't have a parking on the trip yet."""
        result = AddResult()
        codes = self.cache_codes()
        found = _load_places(codes)
        for code in codes:
            place = found.get(code)
            parking = self._parking_to_add(place) if place is not None else None
            if parking is None:
                continue
            if len(self.stops) >= MAX_STOPS:
                result.over_limit += 1
                continue
            self._insert_before_cache(parking)
            result.waypoints += 1
        return result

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

    def _insert_before_cache(self, stop: TripStop) -> None:
        at = next((i for i, s in enumerate(self.stops)
                   if s.is_cache and s.gc_code == stop.gc_code), len(self.stops))
        self.stops.insert(at, stop)

    def _parking_to_add(self, place: "_Place") -> Optional[TripStop]:
        parking = place.nearest_parking()
        if parking is None:
            return None
        for s in self.stops:
            if s.is_parking and (s.gc_code == parking.gc_code or _near(s, parking)):
                return None
        return parking


@dataclass
class TripBook:
    """All trips of the active database and which one is the current one,
    the one caches are added to."""

    trips: list[Trip] = field(default_factory=list)
    current_id: str = ""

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
            self.current_id = self.trips[0].id if self.trips else ""


def load() -> TripBook:
    """The trips of the active database. Unreadable entries are left out."""
    data = db_settings.get_value(SETTINGS_KEY, None)
    book = TripBook()
    if not isinstance(data, dict):
        return book
    book.current_id = str(data.get("current") or "")
    trips = data.get("trips")
    for raw in trips if isinstance(trips, list) else []:
        if not isinstance(raw, dict) or not raw.get("id"):
            logger.warning("trips: ignoring an unreadable trip")
            continue
        raw_stops = raw.get("stops")
        stops = [TripStop.from_json(s) for s in (raw_stops if isinstance(raw_stops, list) else [])]
        book.trips.append(Trip(str(raw.get("name") or ""), str(raw["id"]),
                               [s for s in stops if s is not None]))
    return book


def save(book: TripBook) -> bool:
    """Store *book* in the active database; False if that failed (no
    database open, or a read-only file)."""
    current = book.current
    data = {
        "current": current.id if current else "",
        "trips": [
            {"id": t.id, "name": t.name, "stops": [s.to_json() for s in t.stops]}
            for t in book.trips
        ],
    }
    # set_value() only logs a failed write; its cache then keeps the old value.
    db_settings.set_value(SETTINGS_KEY, None, data)
    return db_settings.get_value(SETTINGS_KEY, None) == data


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


def _near(a: TripStop, b: TripStop) -> bool:
    if a.lat is None or a.lon is None or b.lat is None or b.lon is None:
        return False
    return distance_km(a.lat, a.lon, b.lat, b.lon) <= SAME_PARKING_KM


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
