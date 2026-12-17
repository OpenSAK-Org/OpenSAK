"""tests/unit-tests/test_loc_import_1460.py — issue #1460: import .loc files.

The main window accepted a dropped .loc file, but the import failed with
"Unsupported file format: .loc": import_loc() existed but wasn't connected,
and .loc wasn't accepted by the file dialog, folder import, CLI or Lua.
import_loc() itself wrote a .loc's defaults over a cache already in the
database: a Mystery became a Traditional without D/T, descriptions, hint,
waypoints, attributes and trackables, and an archived cache became active.

Now a .loc only updates the coordinates of an existing cache (not when it has
corrected coordinates, which OpenSAK's and GSAK's LOC export write), and a new
cache takes name, owner and D/T from the label ("Name by Owner (D/T)").
"""

import importlib
from pathlib import Path

import pytest

from opensak.db.corrected_coords import set_corrected_coords
from opensak.db.database import get_session, init_db, reload_caches_full
from opensak.db.models import Attribute, Cache, Trackable, Waypoint
from opensak.gps.garmin import generate_loc
from opensak.importer import _parse_loc_label, import_gpx, import_loc
from opensak.importer.gpx_import_service import collect_files
from opensak.importer.gpx_import_settings import folder_import_files, import_file
from opensak.lang import AVAILABLE_LANGUAGES
from opensak.utils.types import ImportType
from opensak.utils.utils import get_import_type
from tests.data import SAMPLE_GPX, SAMPLE_WPTS_GPX, make_loc, write_gpx

# GC12345 of SAMPLE_GPX as an archived Mystery.
MYSTERY_GPX = (
    SAMPLE_GPX
    .replace("Geocache|Traditional Cache", "Geocache|Unknown Cache", 1)
    .replace("<groundspeak:type>Traditional Cache", "<groundspeak:type>Unknown Cache", 1)
    .replace('id="9999" archived="False"', 'id="9999" archived="True"', 1)
)


@pytest.fixture(autouse=True)
def db(tmp_path):
    init_db(db_path=tmp_path / "loc1460.db")


def _seed(tmp_path: Path) -> None:
    """GC12345 from a Pocket Query (with its waypoint) plus a trackable."""
    gpx = write_gpx(tmp_path, "pq.gpx", MYSTERY_GPX)
    wpts = write_gpx(tmp_path, "pq-wpts.gpx", SAMPLE_WPTS_GPX)
    with get_session() as s:
        import_gpx(gpx, s, wpts_path=wpts)
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GC12345").one()
        s.add(Trackable(cache_id=cache.id, ref="TB1234", name="Travel Bug"))
        cache.trackable_count = 1
        s.commit()


def _snapshot() -> dict:
    """Everything a .loc must leave alone on GC12345."""
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        return {
            "fields": (
                c.name, c.cache_type, c.container, c.difficulty, c.terrain,
                c.placed_by, c.owner_name, c.owner_id, c.hidden_date,
                c.available, c.archived, c.country, c.state,
                c.short_description, c.long_description, c.encoded_hints,
                c.gc_cache_id, c.symbol, c.trackable_count, c.waypoint_count,
                c.log_count,
            ),
            "waypoints": sorted(w.prefix for w in s.query(Waypoint).filter_by(cache_id=c.id)),
            "attributes": s.query(Attribute).filter_by(cache_id=c.id).count(),
            "trackables": s.query(Trackable).filter_by(cache_id=c.id).count(),
        }


def _coords() -> tuple:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        return c.latitude, c.longitude


def _loc(tmp_path: Path, name="Test Traditional by TestOwner (2/3)", lat=55.7, lon=12.6) -> Path:
    path = tmp_path / "cache.loc"
    path.write_text(make_loc([{"gc_code": "GC12345", "name": name, "lat": lat, "lon": lon}]),
                    encoding="utf-8")
    return path


# ── The .loc file is imported at all ─────────────────────────────────────────

def test_loc_is_an_accepted_import_file(tmp_path):
    loc = _loc(tmp_path)
    assert get_import_type(loc) == ImportType.LOC
    assert collect_files([loc]) == [loc]
    assert loc in collect_files([tmp_path])
    assert loc in folder_import_files(tmp_path)


def test_import_file_imports_a_loc(tmp_path):
    # Used to raise ValueError("Unsupported file format: .loc"), which the
    # import dialog showed as a failed file. Without a session it goes into
    # the active database, as for a GPX.
    result = import_file(_loc(tmp_path))
    assert result.created == 1
    assert result.errors == []
    with get_session() as s:
        assert s.query(Cache).filter_by(gc_code="GC12345").count() == 1


def test_import_dialog_filter_offers_loc():
    for code in AVAILABLE_LANGUAGES:
        strings = importlib.import_module(f"opensak.lang.{code}").STRINGS
        assert "*.loc" in strings["import_file_filter"], code


# ── A cache already in the database ──────────────────────────────────────────

def test_existing_cache_keeps_its_data(tmp_path):
    _seed(tmp_path)
    before = _snapshot()
    assert before["fields"][1] == "Unknown Cache"
    assert before["fields"][10] is True   # archived
    assert before["waypoints"] and before["attributes"] and before["trackables"]

    with get_session() as s:
        result = import_loc(_loc(tmp_path, name="Something else by Someone (1/1)"), s)

    assert result.updated == 1
    assert _snapshot() == before
    assert _coords() == (55.7, 12.6)


def test_existing_cache_with_corrected_coords_keeps_its_coords(tmp_path):
    _seed(tmp_path)
    original = _coords()
    set_corrected_coords("GC12345", 55.9, 12.9)

    with get_session() as s:
        import_loc(_loc(tmp_path, lat=55.9, lon=12.9), s)

    assert _coords() == original


def test_locked_cache_keeps_its_coords(tmp_path):
    _seed(tmp_path)
    original = _coords()
    with get_session() as s:
        s.query(Cache).filter_by(gc_code="GC12345").one().locked = True
        s.commit()

    with get_session() as s:
        import_loc(_loc(tmp_path), s)

    assert _coords() == original


def test_own_loc_export_round_trip_changes_nothing(tmp_path):
    # OpenSAK's LOC export writes the label and the corrected coordinates;
    # importing it back leaves the database as it was.
    _seed(tmp_path)
    set_corrected_coords("GC12345", 55.9, 12.9)
    before, coords = _snapshot(), _coords()
    with get_session() as s:
        caches = reload_caches_full(s.query(Cache).all())
        data = generate_loc(caches)
    path = tmp_path / "export.loc"
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    result = import_file(path)

    assert result.errors == []
    assert result.updated == 2
    assert _snapshot() == before
    assert _coords() == coords


# ── A new cache ──────────────────────────────────────────────────────────────

def test_new_cache_from_opensak_label(tmp_path):
    with get_session() as s:
        import_loc(_loc(tmp_path, name="Test Traditional by TestOwner (2.5/3)"), s)
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        assert (c.name, c.placed_by, c.owner_name, c.difficulty, c.terrain) == (
            "Test Traditional", "TestOwner", "TestOwner", 2.5, 3.0)
        assert c.cache_type == "Traditional Cache"
        assert (c.latitude, c.longitude) == (55.7, 12.6)


@pytest.mark.parametrize("label, expected", [
    ("Name by Owner (2/3)", ("Name", "Owner", 2.0, 3.0)),
    ("Name by Owner (1.5/4.5)", ("Name", "Owner", 1.5, 4.5)),
    ("Name by Owner", ("Name", "Owner", None, None)),               # geocaching.com
    ("Stand by me by Owner (1/1)", ("Stand by me", "Owner", 1.0, 1.0)),
    ("Name by  (1/1)", ("Name", None, 1.0, 1.0)),                   # export without owner
    ("Just a name", ("Just a name", None, None, None)),
    ("Name by Owner (7/9)", ("Name", "Owner (7/9)", None, None)),   # not D/T
])
def test_parse_loc_label(label, expected):
    assert _parse_loc_label(label) == expected
