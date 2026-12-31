"""
src/opensak/routing.py — driving, cycling and walking distances (#1525).

Asks an OSRM routing server for the distances between all places of a trip,
in one request. The default is the server of FOSSGIS e.V., which has all three
ways to travel; openstreetmap.org uses it too. Its terms
(https://www.fossgis.de/arbeitsgruppen/osm-server/nutzungsbedingungen/) allow
requests a person starts, about 10 a minute for all users of an application
together. So: never call fetch() automatically, one request per trip at most,
and distances that are known already are not asked for again. Another server
with the same profiles can be set under SERVER_KEY in opensak.json.

Coordinates leave the computer here: the user has to be told before.

Qt-free; fetch() blocks, so call it from a worker thread.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from typing import Iterable, Optional, Sequence
from urllib.error import HTTPError
from urllib.parse import urlsplit

import numpy as np

from opensak import __version__, net
from opensak.logger import get_logger
from opensak.net import SSL_CONTEXT
from opensak.route_order import LatLon
from opensak.settings_store import get_store

log = get_logger("routing")

SERVER_KEY = "routing.server"
DEFAULT_SERVER = "https://routing.openstreetmap.de"

CAR = "car"
BIKE = "bike"
FOOT = "foot"
MODES = (CAR, BIKE, FOOT)

# The server's limit for one request.
MAX_PLACES = 100
# A table of 100 places took the server about 9 seconds.
TIMEOUT = 60
# Distances kept for this session, before starting over.
_MAX_KNOWN = 200_000

_lock = threading.Lock()
_known: dict[tuple[str, LatLon, LatLon], float] = {}


class RoutingError(Exception):
    """The distances could not be fetched."""


class NoRouteError(RoutingError):
    """There is no way between some of the places."""


def server() -> str:
    """The server's address, without a slash at the end."""
    return str(get_store().get(SERVER_KEY, "") or DEFAULT_SERVER).rstrip("/")


def server_name() -> str:
    return urlsplit(server()).netloc or server()


def distinct(places: Iterable[LatLon]) -> list[LatLon]:
    """*places* as they are sent, each once."""
    return list(dict.fromkeys(_rounded(p) for p in places))


def _rounded(place: LatLon) -> LatLon:
    return round(place[0], 5), round(place[1], 5)     # about a metre


def known_km(mode: str, a: LatLon, b: LatLon) -> Optional[float]:
    """The distance from *a* to *b* if it was fetched in this session."""
    a, b = _rounded(a), _rounded(b)
    return 0.0 if a == b else _known.get((mode, a, b))


class RoadDistances:
    """Fetched distances, for trips.sort_by_distance()."""

    def __init__(self, mode: str):
        self._mode = mode

    def km(self, a: LatLon, b: LatLon) -> float:
        km = known_km(self._mode, a, b)
        if km is None:
            raise RoutingError(f"no {self._mode} distance from {a} to {b}")
        return km

    def matrix(self, origins: Sequence[LatLon], targets: Sequence[LatLon]) -> np.ndarray:
        return np.array([[self.km(a, b) for b in targets] for a in origins])


def fetch(mode: str, places: Iterable[LatLon]) -> RoadDistances:
    """The distances by *mode* between all *places*, at most MAX_PLACES
    different ones. Raises RoutingError."""
    if mode not in MODES:
        raise ValueError(mode)
    todo = distinct(places)
    if all(known_km(mode, a, b) is not None for a in todo for b in todo):
        return RoadDistances(mode)
    if len(todo) > MAX_PLACES:
        raise RoutingError(f"{len(todo)} places, at most {MAX_PLACES} are possible")
    table = _request_table(mode, todo)
    with _lock:
        if len(_known) > _MAX_KNOWN:
            _known.clear()
        for a, row in zip(todo, table):
            for b, metres in zip(todo, row):
                _known[(mode, a, b)] = metres / 1000
    return RoadDistances(mode)


def _request_table(mode: str, places: list[LatLon]) -> list[list[float]]:
    coordinates = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in places)
    url = (f"{server()}/routed-{mode}/table/v1/driving/{coordinates}"
           "?annotations=distance&generate_hints=false&skip_waypoints=true")
    request = urllib.request.Request(url, headers={
        "User-Agent": f"OpenSAK/{__version__} (+https://github.com/OpenSAK-Org/OpenSAK)"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=SSL_CONTEXT) as response:
            data = json.load(response)
        net.note_success()
    except HTTPError as exc:
        # Not the URL in the log: it holds the coordinates.
        log.warning("routing: %s answered %s for %d places", server_name(), exc.code, len(places))
        if exc.code == 400 and b"NoSegment" in exc.read(2000):
            raise NoRouteError("a place is not near any road") from exc
        raise RoutingError(f"HTTP {exc.code}") from exc
    except (OSError, ValueError) as exc:
        net.note_failure(exc)
        log.warning("routing: %s failed: %s", server_name(), exc)
        raise RoutingError(str(exc)) from exc
    table = data.get("distances") if isinstance(data, dict) else None
    if not isinstance(table, list) or len(table) != len(places) or any(
            not isinstance(row, list) or len(row) != len(places) for row in table):
        log.warning("routing: %s sent an unexpected answer", server_name())
        raise RoutingError("unexpected answer")
    if any(metres is None for row in table for metres in row):
        raise NoRouteError("no way between some of the places")
    return table
