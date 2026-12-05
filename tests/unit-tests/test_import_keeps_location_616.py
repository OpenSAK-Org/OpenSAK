"""tests/unit-tests/test_import_keeps_location_616.py — issue #616.

A GPX import set country/state/county from the file on every import, also
when the file had no value. A geocaching.com GPX has no county at all (#521),
so importing it after a GSAK import (which fills the county) blanked the
county. Reverse geocoding after the import usually filled it again, which hid
the bug; with geocoding off, outside the boundary data, or where GSAK's county
differs from it, the county was gone. The importer now only overwrites these
fields when the file has a value, as GSAK does.

import_gpx() / import_loc() don't reverse geocode (that is after_import() in
the import service), so these tests see the importer alone.
"""

import textwrap
from pathlib import Path

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache
from opensak.importer import import_gpx, import_loc
from tests.data import make_loc, write_gpx


@pytest.fixture(autouse=True)
def db(tmp_path):
    init_db(db_path=tmp_path / "location616.db")


def _gpx(
    *,
    country: str | None = "Denmark",
    state: str | None = "Zealand",
    gsak_county: str | None = None,
    lat: float = 55.0,
) -> str:
    """One cache GCTEST1. ``None`` leaves the element out, ``""`` writes it
    empty (geocaching.com sometimes sends an empty state or country)."""
    def el(tag: str, value: str | None) -> str:
        return "" if value is None else f"<groundspeak:{tag}>{value}</groundspeak:{tag}>"

    gsak = (
        "<gsak:wptExtension>"
        f"<gsak:County>{gsak_county}</gsak:County>"
        "</gsak:wptExtension>"
        if gsak_county is not None else ""
    )
    return textwrap.dedent(f"""\
        <?xml version="1.0" encoding="utf-8"?>
        <gpx xmlns="http://www.topografix.com/GPX/1/0"
             xmlns:groundspeak="http://www.groundspeak.com/cache/1/0/1"
             xmlns:gsak="http://www.gsak.net/xmlv1/6"
             version="1.0" creator="Groundspeak Pocket Query">
          <wpt lat="{lat}" lon="10.0000">
            <time>2024-01-01T00:00:00</time>
            <name>GCTEST1</name>
            <desc>Test Cache by Owner, Traditional Cache (2/2)</desc>
            <type>Geocache|Traditional Cache</type>
            <groundspeak:cache id="1" archived="False" available="True">
              <groundspeak:name>Test Cache</groundspeak:name>
              <groundspeak:placed_by>Owner</groundspeak:placed_by>
              <groundspeak:owner id="1">Owner</groundspeak:owner>
              <groundspeak:type>Traditional Cache</groundspeak:type>
              <groundspeak:container>Small</groundspeak:container>
              <groundspeak:difficulty>2.0</groundspeak:difficulty>
              <groundspeak:terrain>2.0</groundspeak:terrain>
              {el("country", country)}
              {el("state", state)}
              <groundspeak:logs></groundspeak:logs>
            </groundspeak:cache>
            {gsak}
          </wpt>
        </gpx>
    """)


def _import(tmp_path: Path, content: str) -> None:
    with get_session() as s:
        result = import_gpx(write_gpx(tmp_path, "test.gpx", content), s)
    assert result.errors == []


def _location() -> tuple[str | None, str | None, str | None]:
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GCTEST1").one()
        return cache.country, cache.state, cache.county


def _gsak_import(tmp_path: Path) -> None:
    """The first import, as from GSAK: all three fields filled."""
    _import(tmp_path, _gpx(gsak_county="Vestsjaelland"))
    assert _location() == ("Denmark", "Zealand", "Vestsjaelland")


def test_gc_com_gpx_keeps_the_county_from_gsak(tmp_path):
    _gsak_import(tmp_path)
    _import(tmp_path, _gpx())  # plain geocaching.com GPX: no county
    assert _location() == ("Denmark", "Zealand", "Vestsjaelland")


@pytest.mark.parametrize("country, state", [("", ""), (None, None)])
def test_empty_or_missing_state_and_country_are_kept(tmp_path, country, state):
    _gsak_import(tmp_path)
    _import(tmp_path, _gpx(country=country, state=state))
    assert _location() == ("Denmark", "Zealand", "Vestsjaelland")


def test_empty_gsak_county_keeps_the_county(tmp_path):
    _gsak_import(tmp_path)
    _import(tmp_path, _gpx(gsak_county=""))
    assert _location() == ("Denmark", "Zealand", "Vestsjaelland")


def test_values_from_the_file_still_overwrite(tmp_path):
    _gsak_import(tmp_path)
    _import(tmp_path, _gpx(country="Sweden", state="Skane", gsak_county="Malmo"))
    assert _location() == ("Sweden", "Skane", "Malmo")


def test_moved_coordinates_keep_the_county(tmp_path):
    # GSAK keeps the stored county when the file has none, also when the
    # cache moved; the new position doesn't clear it.
    _gsak_import(tmp_path)
    _import(tmp_path, _gpx(lat=55.5))
    assert _location() == ("Denmark", "Zealand", "Vestsjaelland")


def test_new_cache_without_county_stays_empty(tmp_path):
    _import(tmp_path, _gpx())
    assert _location() == ("Denmark", "Zealand", None)


def test_loc_import_keeps_the_location(tmp_path):
    _gsak_import(tmp_path)
    loc = write_gpx(tmp_path, "test.loc", make_loc(
        [{"gc_code": "GCTEST1", "name": "Test Cache", "lat": 55.0, "lon": 10.0}]
    ))
    with get_session() as s:
        result = import_loc(loc, s)
    assert result.errors == []
    assert _location() == ("Denmark", "Zealand", "Vestsjaelland")
