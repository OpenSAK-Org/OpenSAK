# tests/unit-tests/test_region_names_1285.py — state and county names from GSAK's
# boundary data: underscores for spaces (#1285) and garbled accents (#1507).
# The converter is tested in test_gsak_to_opensak.py.

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import text

from opensak.db.database import SCHEMA_VERSION, _run_migrations, get_engine, init_db
from opensak.db.region_name_fixes import COUNTY_NAME_FIXES, STATE_NAME_FIXES
from opensak.geo.region_names import clean_region_name
from opensak.geo.store import BoundaryStore

_JUNIN_GARBLED = "Departamento Jun\u00c3\u00adn"
_UROZGAN_GARBLED = "Ur\u00c5\u008dzg\u00c4\u0081n"


@pytest.mark.parametrize("raw, expected", [
    ("East_Sussex", "East Sussex"),
    ("St._Clair", "St. Clair"),
    ("Prince_of_Wales-Hyder", "Prince of Wales-Hyder"),
    ("M_Ziraa", "M'Ziraa"),
    (_JUNIN_GARBLED, "Departamento Junín"),
    ("Departamento \u00c3\u2018orqu\u00c3\u00adn", "Departamento Ñorquín"),  # Windows-1252
    ("La\u00e2\u20ac\u02dcl wa Sar Jangal", "La\u2018l wa Sar Jangal"),
])
def test_county_names_are_corrected(raw: str, expected: str) -> None:
    assert clean_region_name("county", raw) == expected
    assert clean_region_name("county", expected) == expected


@pytest.mark.parametrize("name", [
    "Berlin Mitte", "Trøndelag", "Québec", "Ângulo", "Santo Ângelo", "Łódzkie", "北京市",
    "Plze\u0148sk\u00fd\u00a0kraj",
])
def test_correct_names_are_kept(name: str) -> None:
    assert clean_region_name("county", name) == name
    assert clean_region_name("state", name) == name


def test_only_counties_lose_underscores() -> None:
    assert clean_region_name("state", "A_B") == "A_B"
    assert clean_region_name("state", _UROZGAN_GARBLED) == "Urōzgān"


# ── Reading installed data that is older than the fix ────────────────────────

def test_store_corrects_names_from_old_data(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "boundaries.db")
    db.execute("CREATE VIRTUAL TABLE rtree_county USING rtree(id, min_lat, max_lat, min_lon, max_lon)")
    db.execute("CREATE TABLE region_county (id INTEGER PRIMARY KEY, name TEXT, parent TEXT, "
               "pack TEXT, feature_index INTEGER)")
    db.execute("INSERT INTO rtree_county VALUES (1, 50, 51, 0, 1)")
    db.execute("INSERT INTO region_county VALUES (1, 'East_Sussex', 'gbr', 'gbr_all_gbr.geojson', 0)")
    db.commit()
    db.close()

    store = BoundaryStore(tmp_path)
    try:
        region = store.region("county", 1)
        assert region is not None and region.name == "East Sussex"
        assert [r.name for r, _box in store.regions_with_boxes("county")] == ["East Sussex"]
    finally:
        store.close()


# ── Migration 31: values already stored in caches ────────────────────────────

_ROWS = {
    # gc_code: (state, county)
    "GCSUSX": ("South East England", "East_Sussex"),
    "GCZIRA": (None, "M_Ziraa"),
    "GCJUNN": ("Mendoza", _JUNIN_GARBLED),
    "GCUROZ": (_UROZGAN_GARBLED, None),
    "GCUSER": ("My_State", "My_County"),
    "GCGOOD": ("Bern", "Köniz"),
    "GCNONE": (None, None),
}
_EXPECTED = _ROWS | {
    "GCSUSX": ("South East England", "East Sussex"),
    "GCZIRA": (None, "M'Ziraa"),
    "GCJUNN": ("Mendoza", "Departamento Junín"),
    "GCUROZ": ("Urōzgān", None),
}


def _locations() -> dict[str, tuple[str | None, str | None]]:
    with get_engine().connect() as c:
        rows = c.execute(text("SELECT gc_code, state, county FROM caches")).fetchall()
    return {row[0]: (row[1], row[2]) for row in rows}


def test_migration_corrects_only_the_known_names(tmp_path: Path) -> None:
    init_db(db_path=tmp_path / "old.db")
    engine = get_engine()
    with engine.connect() as c:
        for gc_code, (state, county) in _ROWS.items():
            c.execute(text(
                "INSERT INTO caches (gc_code, name, cache_type, latitude, longitude, state, county) "
                "VALUES (:gc, :gc, 'Traditional Cache', 50.9, 0.3, :state, :county)"
            ), {"gc": gc_code, "state": state, "county": county})
        c.commit()

    for _ in range(2):  # the second run must not change anything
        with engine.connect() as c:
            c.execute(text("PRAGMA user_version = 30"))
            c.commit()
        _run_migrations(engine)
        assert _locations() == _EXPECTED
        with engine.connect() as c:
            assert c.execute(text("PRAGMA user_version")).scalar() == SCHEMA_VERSION


@pytest.mark.parametrize("layer, fixes", [("state", STATE_NAME_FIXES), ("county", COUNTY_NAME_FIXES)])
def test_migration_and_new_data_give_the_same_names(layer: str, fixes: dict[str, str]) -> None:
    # Otherwise the same region would get two names, depending on when it was looked up.
    for old, new in fixes.items():
        assert clean_region_name(layer, old) == new
        assert new not in fixes
