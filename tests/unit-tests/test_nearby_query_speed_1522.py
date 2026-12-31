"""tests/unit-tests/test_nearby_query_speed_1522.py — issue #1522.

Selecting a cache looks up its neighbours for the split-screen map. That
lookup scanned the whole caches table and loaded every cache within 50 km
of the radius. These tests check the query plan and the number of loaded
candidates rather than the time taken, which would be flaky.
"""

import pytest
from sqlalchemy import event

import opensak.filters.engine as engine_mod
from opensak.db.database import get_engine, get_session
from opensak.db.models import Cache, UserNote
from opensak.filters.engine import (
    DistanceFilter, FilterSet, apply_filters, apply_filters_auto,
    get_nearby_caches,
)

LAT, LON = 51.5074, -0.1278
KM = 1 / 111.195  # degrees of latitude per km, on the haversine sphere


@pytest.fixture(scope="module", autouse=True)
def seed_data(tmp_db):
    def add(s, code, km_north, corrected_km=None):
        cache = Cache(
            gc_code=code, name=code, cache_type="Traditional Cache",
            latitude=LAT + km_north * KM, longitude=LON,
        )
        s.add(cache)
        if corrected_km is not None:
            s.flush()
            s.add(UserNote(
                cache_id=cache.id, is_corrected=True,
                corrected_lat=LAT + corrected_km * KM, corrected_lon=LON,
            ))

    with get_session() as s:
        add(s, "GCNEAR", 1.0)
        add(s, "GCEDGE", 1.99)
        add(s, "GCFAR", 200.0, corrected_km=0.5)
        add(s, "GCAWAY", 0.5, corrected_km=200.0)
        for i in range(20):
            add(s, f"GCMID{i:02d}", 10.0 + i)


@pytest.fixture(params=["haversine", "vincenty"])
def distance_method(request, monkeypatch):
    monkeypatch.setattr(engine_mod, "distance_method_setting", lambda: request.param)


def _nearby_codes(radius_km):
    with get_session() as s:
        nearby, total = get_nearby_caches(s, LAT, LON, radius_km, 500)
        codes = [c.gc_code for c in nearby]
    assert total == len(codes)
    return codes


def test_caches_outside_the_radius_are_not_loaded(monkeypatch):
    loaded = []

    def spy(*args, **kwargs):
        result = apply_filters_auto(*args, **kwargs)
        loaded.extend(c.gc_code for c in result)
        return result

    monkeypatch.setattr(engine_mod, "apply_filters_auto", spy)
    _nearby_codes(2.0)
    assert set(loaded) == {"GCNEAR", "GCEDGE", "GCFAR"}


def test_nearby_query_does_not_scan_the_caches_table():
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append((statement, parameters))

    db = get_engine()
    event.listen(db, "before_cursor_execute", record)
    try:
        _nearby_codes(2.0)
    finally:
        event.remove(db, "before_cursor_execute", record)

    queries = [(q, p) for q, p in statements if "FROM caches" in q]
    assert queries
    with db.connect() as conn:
        for query, params in queries:
            plan = [row[3] for row in
                    conn.exec_driver_sql("EXPLAIN QUERY PLAN " + query, params)]
            assert not [step for step in plan if step.startswith("SCAN caches")], plan
            assert any("ix_caches_lat_lon" in step for step in plan), plan


def test_corrected_coordinates_far_from_the_listing(distance_method):
    """GCFAR's listing is further away than the old 50 km margin."""
    assert _nearby_codes(2.0) == ["GCFAR", "GCNEAR", "GCEDGE"]


@pytest.mark.parametrize("radius_km", [0.0, 1.5, 15.0, 1000.0])
def test_same_result_as_checking_every_cache(distance_method, radius_km):
    with get_session() as s:
        everything = s.query(Cache).all()
        eff = [engine_mod.effective_coords(c) for c in everything]
        dists = engine_mod.distance_km_batch(
            LAT, LON, [e[0] for e in eff], [e[1] for e in eff],
            method=engine_mod.distance_method_setting(),
        )
        expected = {c.gc_code for c, d in zip(everything, dists) if d <= radius_km}
    assert set(_nearby_codes(radius_km)) == expected


@pytest.mark.parametrize("run", [apply_filters, apply_filters_auto])
def test_distance_filter_on_both_query_paths(run):
    fs = FilterSet().add(DistanceFilter(lat=LAT, lon=LON, max_km=2.0))
    with get_session() as s:
        assert {c.gc_code for c in run(s, fs)} == {"GCNEAR", "GCEDGE", "GCFAR"}
