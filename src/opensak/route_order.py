"""
src/opensak/route_order.py — a short order to visit places in (#1525).

The travelling salesman problem. A nearest-
neighbour route and the given order are both improved until neither
reversing a stretch (2-opt) nor moving up to three places elsewhere (Or-opt)
makes them shorter, and the shorter result wins. The distances may be
straight lines or come from a routing server (routing.py), and may differ by
direction. That is usually within a few
percent of the shortest route, and never longer than the given order.

Qt-free and without a database; db/trips.py applies it to a trip.
"""

from __future__ import annotations

from typing import Protocol, Sequence

import numpy as np

from opensak.geodesy import distance_km
from opensak.utils.constants import EARTH_RADIUS_M

LatLon = tuple[float, float]

# Shorter by less than this (km) is rounding, not an improvement.
_EPSILON = 1e-9
_MAX_MOVED = 3


class Distances(Protocol):
    """Where the distances between places come from."""

    def km(self, a: LatLon, b: LatLon) -> float: ...

    def matrix(self, origins: Sequence[LatLon], targets: Sequence[LatLon]) -> np.ndarray:
        """From each origin (row) to each target (column)."""
        ...


class StraightLine:
    def km(self, a: LatLon, b: LatLon) -> float:
        return distance_km(*a, *b)

    def matrix(self, origins: Sequence[LatLon], targets: Sequence[LatLon]) -> np.ndarray:
        return distances_km(origins, targets)


def distances_km(origins: Sequence[LatLon], targets: Sequence[LatLon]) -> np.ndarray:
    """Great-circle distances from each origin (row) to each target (column)."""
    a = np.radians(np.asarray(origins, dtype=float))[:, None, :]
    b = np.radians(np.asarray(targets, dtype=float))[None, :, :]
    h = (np.sin((b[..., 0] - a[..., 0]) / 2) ** 2
         + np.cos(a[..., 0]) * np.cos(b[..., 0]) * np.sin((b[..., 1] - a[..., 1]) / 2) ** 2)
    return 2 * EARTH_RADIUS_M / 1000 * np.arcsin(np.minimum(1.0, np.sqrt(h)))


def short_order(cost: np.ndarray, fixed_end: bool = False,
                round_trip: bool = False) -> list[int]:
    """
    A short order of the places 0…n-1, starting with place 0.

    *cost* holds the distance from each place (row) to each other (column).
    A place may be a group of stops that stays together, like a parking area
    and its cache: it is reached at its first stop and left from its last.
    *fixed_end* keeps the last place last; *round_trip* counts the way back
    to place 0. With neither, the route may end anywhere.
    """
    n = len(cost)
    if n < 3:
        return list(range(n))
    if not fixed_end:
        # An extra last place that stands for the end: the way back, or free.
        back = cost[:, :1] if round_trip else np.zeros((n, 1))
        cost = np.vstack([np.hstack([cost, back]), np.zeros((1, n + 1))])
    elif round_trip:
        raise ValueError("a round trip ends at its start")
    given = np.arange(len(cost))
    routes = [_improve(route, cost) for route in (_nearest_neighbour(cost), given)]
    best = min(routes, key=lambda route: _length(route, cost))
    return [int(i) for i in best if i < n]


def _length(route: np.ndarray, cost: np.ndarray) -> float:
    return float(cost[route[:-1], route[1:]].sum())


def _nearest_neighbour(cost: np.ndarray) -> np.ndarray:
    """From the first place always to the nearest one left; the last stays last."""
    last = len(cost) - 1
    left = np.ones(len(cost), dtype=bool)
    left[[0, last]] = False
    route = [0]
    while left.any():
        nearest = int(np.argmin(np.where(left, cost[route[-1]], np.inf)))
        route.append(nearest)
        left[nearest] = False
    return np.array([*route, last])


def _improve(route: np.ndarray, cost: np.ndarray) -> np.ndarray:
    improved = True
    while improved:
        route, reversed_ = _two_opt(route, cost)
        route, moved = _or_opt(route, cost)
        improved = reversed_ or moved
    return route


def _two_opt(route: np.ndarray, cost: np.ndarray) -> tuple[np.ndarray, bool]:
    """One pass: from each position, reverse the stretch that helps most."""
    route = route.copy()
    last = len(route) - 1
    changed = False
    there, back = _running_lengths(route, cost)
    for i in range(1, last - 1):
        ends = np.arange(i + 1, last)
        before, first = route[i - 1], route[i]
        gain = (there[ends + 1] - there[i - 1]
                - cost[before, route[ends]] - (back[ends] - back[i])
                - cost[first, route[ends + 1]])
        k = int(np.argmax(gain))
        if gain[k] > _EPSILON:
            end = int(ends[k]) + 1
            route[i:end] = route[i:end][::-1].copy()
            there, back = _running_lengths(route, cost)
            changed = True
    return route, changed


def _running_lengths(route: np.ndarray, cost: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The length up to each position, along the route and against it."""
    there = np.concatenate(([0.0], np.cumsum(cost[route[:-1], route[1:]])))
    back = np.concatenate(([0.0], np.cumsum(cost[route[1:], route[:-1]])))
    return there, back


def _or_opt(route: np.ndarray, cost: np.ndarray) -> tuple[np.ndarray, bool]:
    """One pass: move one to three neighbours to where they fit best, turned
    around if that is shorter."""
    changed = False
    for size in range(1, _MAX_MOVED + 1):
        for i in range(1, len(route) - size):
            part = route[i:i + size]
            before, after = route[i - 1], route[i + size]
            taken = (cost[before, part[0]] + _length(part, cost) + cost[part[-1], after]
                     - cost[before, after])
            rest = np.concatenate((route[:i], route[i + size:]))
            left, right = rest[:-1], rest[1:]
            for piece in (part, part[::-1]):
                added = (cost[left, piece[0]] + _length(piece, cost) + cost[piece[-1], right]
                         - cost[left, right])
                k = int(np.argmin(added))
                if taken - added[k] > _EPSILON:
                    route = np.concatenate((rest[:k + 1], piece, rest[k + 1:]))
                    changed = True
                    break
    return route, changed
