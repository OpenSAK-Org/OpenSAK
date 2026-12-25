"""tests/unit-tests/test_ggz_import_694.py — issue #694: import GGZ files.

A GGZ is a zip with the GPX file(s) under data/ and a Garmin index under
index/com/garmin/geocaches/v0/index.xml. import_zip() only read *.gpx at the
top level of a zip, so a GGZ imported nothing, and .ggz wasn't accepted by the
import dialog, folder import, drag & drop, CLI or Lua. OpenSAK's own GGZ
export writes the child waypoints into the GPX; a GGZ without any (other
tools) must not delete the waypoints a Pocket Query brought in.
"""

import zipfile
from pathlib import Path

from opensak.db.database import get_session, init_db, reload_caches_full
from opensak.db.models import Cache, Log, Waypoint
from opensak.gps.garmin import generate_ggz
from opensak.importer import import_gpx, import_zip
from opensak.importer.gpx_import_service import collect_files
from opensak.importer.gpx_import_settings import folder_import_files, import_file
from opensak.utils.types import ImportType
from opensak.utils.utils import get_import_type
from tests.data import SAMPLE_GPX, SAMPLE_WPTS_GPX, write_gpx


def _seed(tmp_path: Path, name: str, wpts: bool = True) -> None:
    """A database with the two sample caches, from a Pocket Query (with its
    waypoints file: GC12345 gets one waypoint)."""
    init_db(db_path=tmp_path / name)
    gpx = write_gpx(tmp_path, f"{name}.gpx", SAMPLE_GPX)
    wpts_path = write_gpx(tmp_path, f"{name}-wpts.gpx", SAMPLE_WPTS_GPX) if wpts else None
    with get_session() as s:
        import_gpx(gpx, s, wpts_path=wpts_path)


def _export_ggz(tmp_path: Path, name: str = "export.ggz", **kw) -> Path:
    """The caches of the active database as a GGZ, as File → Export writes it."""
    with get_session() as s:
        caches = reload_caches_full(s.query(Cache).all())
        data = generate_ggz(caches, "export", **kw)
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _state() -> dict:
    with get_session() as s:
        return {
            c.gc_code: (
                c.name, c.cache_type, c.difficulty, c.terrain, c.hidden_date,
                sorted(w.prefix for w in s.query(Waypoint).filter_by(cache_id=c.id)),
                c.waypoint_count,
                sorted(str(l.log_id) for l in s.query(Log).filter_by(cache_id=c.id)),
            )
            for c in s.query(Cache).all()
        }


def _import(path: Path):
    with get_session() as s:
        result = import_zip(path, s)
    assert result.errors == []
    return result


def test_exported_ggz_has_its_gpx_under_data(tmp_path):
    # The structure the import relies on (and the reason it used to fail).
    _seed(tmp_path, "src.db")
    names = zipfile.ZipFile(_export_ggz(tmp_path)).namelist()
    assert "data/export.gpx" in names
    assert not any("/" not in n and n.endswith(".gpx") for n in names)


def test_ggz_round_trip_into_an_empty_database(tmp_path):
    _seed(tmp_path, "src.db")
    before = _state()
    assert before["GC12345"][5] == ["PK"]   # the waypoint from the PQ
    ggz = _export_ggz(tmp_path)

    init_db(db_path=tmp_path / "dst.db")
    result = _import(ggz)

    assert result.created == 2
    assert _state() == before


def test_ggz_without_waypoints_keeps_the_pq_waypoints(tmp_path):
    _seed(tmp_path, "src.db")
    ggz = _export_ggz(tmp_path, child_waypoints=False)
    with zipfile.ZipFile(ggz) as zf:
        assert "PK2345" not in zf.read("data/export.gpx").decode("utf-8")

    _seed(tmp_path, "dst.db")
    before = _state()
    result = _import(ggz)

    assert result.updated == 2
    assert _state() == before


def test_ggz_with_waypoints_replaces_the_file_waypoints(tmp_path):
    # A GGZ that carries waypoints behaves like a GPX: a cache's file
    # waypoints are replaced by those in the GGZ.
    _seed(tmp_path, "src.db", wpts=False)
    with get_session() as s:
        s.add(Waypoint(
            cache_id=s.query(Cache).filter_by(gc_code="GC12345").one().id,
            parent_gc_code="GC12345", prefix="P1", wp_type="Parking Area",
            name="Parking", latitude=55.0, longitude=12.0,
        ))
        s.commit()
    ggz = _export_ggz(tmp_path)

    _seed(tmp_path, "dst.db")   # GC12345 has PK from the PQ
    _import(ggz)

    state = _state()
    assert state["GC12345"][5] == ["P1"]
    assert state["GC12345"][6] == 1


def test_ggz_renamed_to_zip_is_still_read(tmp_path):
    _seed(tmp_path, "src.db")
    ggz = _export_ggz(tmp_path, name="export.zip")
    init_db(db_path=tmp_path / "dst.db")
    assert _import(ggz).created == 2


def test_pq_zip_still_reads_only_the_top_level(tmp_path):
    # A plain zip isn't searched in subfolders, as before.
    path = tmp_path / "pq.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("sub/pq.gpx", SAMPLE_GPX)
    init_db(db_path=tmp_path / "dst.db")
    with get_session() as s:
        result = import_zip(path, s)
    assert result.created == 0
    assert result.errors


def test_ggz_is_an_accepted_import_file(tmp_path):
    _seed(tmp_path, "src.db")
    ggz = _export_ggz(tmp_path)
    assert get_import_type(ggz) == ImportType.ZIP
    assert collect_files([ggz]) == [ggz]
    assert ggz in collect_files([tmp_path])
    assert ggz in folder_import_files(tmp_path)

    init_db(db_path=tmp_path / "dst.db")
    with get_session() as s:
        assert import_file(ggz, s).created == 2


def test_import_dialog_filter_offers_ggz():
    import importlib
    from opensak.lang import AVAILABLE_LANGUAGES
    for code in AVAILABLE_LANGUAGES:
        strings = importlib.import_module(f"opensak.lang.{code}").STRINGS
        assert "*.ggz" in strings["import_file_filter"], code
