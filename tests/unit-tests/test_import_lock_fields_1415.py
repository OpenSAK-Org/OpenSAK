"""tests/unit-tests/test_import_lock_fields_1415.py — issue #1415, step 5:
GSAK's "Lock fields" for the GPX import.

The fields named in GpxImportOptions.locked_fields are left as they are on
caches already in the database; new caches get every field from the file.
A locked country / state / county is not looked up from the coordinates
for those caches either. Not the same as locking a whole cache (#202) or
the "lock found date" of #1416.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Attribute, Cache, Trackable
from opensak.importer import LOCKED_FIELD_COLUMNS, import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    LOCKABLE_FIELDS, GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, build_boundary_test_data, make_zip, write_gpx

TRAVELBUG = ('<groundspeak:travelbugs><groundspeak:travelbug id="77" ref="TB1234">'
             '<groundspeak:name>Bug</groundspeak:name></groundspeak:travelbug>'
             '</groundspeak:travelbugs>')


def _lock(*fields: str, **kw) -> GpxImportOptions:
    return GpxImportOptions(locked_fields=fields, **kw)


def _changed(content: str = SAMPLE_GPX) -> str:
    """*content* with every field of GC12345 changed, as a later PQ would."""
    first, rest = content.split("</wpt>", 1)
    for old, new in [
        ('lat="55.6761" lon="12.5683"', 'lat="55.7000" lon="12.6000"'),
        ("Test Traditional</groundspeak:name>", "Renamed</groundspeak:name>"),
        ("<groundspeak:placed_by>TestOwner", "<groundspeak:placed_by>NewPlacer"),
        ('<groundspeak:owner id="12345">TestOwner', '<groundspeak:owner id="777">NewOwner'),
        ("<groundspeak:type>Traditional Cache", "<groundspeak:type>Multi-cache"),
        ("<groundspeak:container>Small", "<groundspeak:container>Large"),
        ("<groundspeak:difficulty>2.0", "<groundspeak:difficulty>4.5"),
        ("<groundspeak:terrain>3.0", "<groundspeak:terrain>1.5"),
        ("<groundspeak:country>Denmark", "<groundspeak:country>Sweden"),
        ("<groundspeak:state>Zealand", "<groundspeak:state>Skane"),
        ("<groundspeak:county>Copenhagen", "<groundspeak:county>Malmo"),
        ('html="False">A short description.', 'html="True">New short.'),
        ('html="True">&lt;p&gt;A longer description.', 'html="False">New long.'),
        ("Under a rock.", "In a tree."),
        ("<time>2024-06-01T00:00:00</time>", "<time>2020-02-02T00:00:00</time>"),
        ('archived="False" available="True"', 'archived="True" available="False"'),
    ]:
        assert old in first, old
        first = first.replace(old, new)
    # Other attributes, no trackables.
    first = re.sub(r"<groundspeak:attributes>.*?</groundspeak:attributes>",
                   '<groundspeak:attributes><groundspeak:attribute id="1" inc="1">'
                   'Dogs</groundspeak:attribute></groundspeak:attributes>',
                   first, flags=re.S)
    return first + "</wpt>" + rest


def _with_travelbug(content: str = SAMPLE_GPX) -> str:
    return content.replace("</groundspeak:logs>", "</groundspeak:logs>" + TRAVELBUG, 1)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "lock1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str = SAMPLE_GPX, options=None, name: str = "pq.gpx"):
    gpx = write_gpx(tmp_path, name, content)
    with get_session() as s:
        return import_gpx(gpx, s, options=options)


def _cache(gc_code: str = "GC12345") -> dict:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code=gc_code).one()
        values = {col: getattr(c, col) for cols in LOCKED_FIELD_COLUMNS.values()
                  for col in cols}
        values["attributes"] = sorted(a.attribute_id for a in
                                      s.query(Attribute).filter_by(cache_id=c.id))
        values["trackables"] = sorted(t.ref for t in s.query(Trackable).filter_by(cache_id=c.id))
        values["trackable_count"] = c.trackable_count
        return values


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_locks_nothing():
    assert GpxImportOptions().locked_fields == ()
    assert GpxImportSettings.from_dict({"files": []}).options.locked_fields == ()


def test_every_lockable_field_has_columns():
    assert set(LOCKED_FIELD_COLUMNS) == set(LOCKABLE_FIELDS)


def test_round_trip(tmp_path):
    settings = GpxImportSettings(options=_lock("name", "county", "attributes"))
    GpxImportProfile("L", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "L.json").settings == settings


def test_saved_fields_are_put_in_order_and_unknown_ones_dropped():
    options = GpxImportOptions.from_dict({"locked_fields": ["county", "colour", "name"]})
    assert options.locked_fields == ("name", "county")


@pytest.mark.parametrize("value", ["name", 3, None, {"name": True}])
def test_invalid_value_locks_nothing(value):
    assert GpxImportOptions.from_dict({"locked_fields": value}).locked_fields == ()


def test_locked_location_fields():
    assert _lock("name", "county", "state").locked_location_fields() == {"state", "county"}


# ── The import ──────────────────────────────────────────────────────────────

def test_without_locks_everything_is_updated(db, tmp_path):
    _import(tmp_path, _with_travelbug())
    before = _cache()
    _import(tmp_path, _changed())
    after = _cache()
    for field, cols in LOCKED_FIELD_COLUMNS.items():
        for col in cols:
            assert after[col] != before[col], col
    assert after["attributes"] != before["attributes"]
    assert (after["trackables"], after["trackable_count"]) == ([], 0)


@pytest.mark.parametrize("field", LOCKABLE_FIELDS)
def test_a_locked_field_keeps_its_value(db, tmp_path, field):
    _import(tmp_path, _with_travelbug())
    before = _cache()
    result = _import(tmp_path, _changed(), options=_lock(field))
    assert result.updated == 2
    after = _cache()
    kept = set(LOCKED_FIELD_COLUMNS[field])
    if field == "attributes":
        kept = {"attributes"}
    elif field == "trackables":
        kept = {"trackables", "trackable_count"}
    for key in before:
        if key in kept:
            assert after[key] == before[key], key
        elif key in {c for cols in LOCKED_FIELD_COLUMNS.values() for c in cols}:
            assert after[key] != before[key], key


def test_several_locks(db, tmp_path):
    _import(tmp_path)
    before = _cache()
    _import(tmp_path, _changed(), options=_lock("name", "county", "descriptions"))
    after = _cache()
    assert after["name"] == before["name"]
    assert after["county"] == "Copenhagen"
    assert after["long_description"] == before["long_description"]
    assert after["country"] == "Sweden" and after["difficulty"] == 4.5


def test_new_caches_get_every_field(db, tmp_path):
    result = _import(tmp_path, _changed(), options=_lock(*LOCKABLE_FIELDS))
    assert result.created == 2
    c = _cache()
    assert (c["name"], c["county"], c["difficulty"]) == ("Renamed", "Malmo", 4.5)
    assert c["attributes"] == [1]
    assert result.new_codes == {"GC12345", "GC99999"}


def test_logs_are_still_merged_with_every_field_locked(db, tmp_path):
    _import(tmp_path)
    changed = _changed().replace('id="111"', 'id="999111"', 1)
    _import(tmp_path, changed, options=_lock(*LOCKABLE_FIELDS))
    with get_session() as s:
        assert s.query(Cache).filter_by(gc_code="GC12345").one().log_count == 3


def test_locks_in_a_zip(db, tmp_path):
    _import(tmp_path)
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": _changed()})
    with get_session() as s:
        result = import_zip(zip_path, s, options=_lock("name"))
    assert result.updated == 2
    assert _cache()["name"] == "Test Traditional"
    assert _cache()["difficulty"] == 4.5


def test_gsak_original_coordinates_respect_the_lock(db, tmp_path):
    # GSAK's format B: the <wpt> has the corrected coordinates and
    # gsak:LatBeforeCorrect the original ones, which replace the cache's.
    _import(tmp_path)
    gsak = _changed().replace(
        "</groundspeak:cache>",
        '</groundspeak:cache><gsak:wptExtension xmlns:gsak="http://www.gsak.net/xmlv1/6">'
        "<gsak:LatBeforeCorrect>50.1</gsak:LatBeforeCorrect>"
        "<gsak:LonBeforeCorrect>10.1</gsak:LonBeforeCorrect></gsak:wptExtension>", 1)
    _import(tmp_path, gsak, options=_lock("coordinates"))
    c = _cache()
    assert (c["latitude"], c["longitude"]) == (55.6761, 12.5683)
    with get_session() as s:   # the file was read as format B
        note = s.query(Cache).filter_by(gc_code="GC12345").one().user_note
        assert (note.corrected_lat, note.is_corrected) == (55.7, True)


def test_gsak_original_coordinates_without_the_lock(db, tmp_path):
    _import(tmp_path)
    gsak = _changed().replace(
        "</groundspeak:cache>",
        '</groundspeak:cache><gsak:wptExtension xmlns:gsak="http://www.gsak.net/xmlv1/6">'
        "<gsak:LatBeforeCorrect>50.1</gsak:LatBeforeCorrect>"
        "<gsak:LonBeforeCorrect>10.1</gsak:LonBeforeCorrect></gsak:wptExtension>", 1)
    _import(tmp_path, gsak, options=_lock("name"))
    c = _cache()
    assert (c["latitude"], c["longitude"]) == (50.1, 10.1)


def test_new_codes_only_has_the_caches_the_import_added(db, tmp_path):
    _import(tmp_path, SAMPLE_GPX.replace("GC99999", "GCOTHER"))
    result = _import(tmp_path)
    assert result.gc_codes == {"GC12345", "GC99999"}
    assert result.new_codes == {"GC99999"}


# ── The location lookup ─────────────────────────────────────────────────────

@pytest.fixture
def boundaries(monkeypatch, tmp_path):
    """The synthetic boundary data (Testland / Teststate / Alpha County
    around 0.5, 0.5), and no county pack download."""
    data = tmp_path / "boundaries"
    data.mkdir()
    build_boundary_test_data(data)
    monkeypatch.setenv("OPENSAK_BOUNDARIES_DIR", str(data))
    monkeypatch.setattr("opensak.geo.packs.fetch_packs", lambda *a, **k: 0)


def _add(gc_code: str, country=None, state=None, county=None) -> None:
    with get_session() as s:
        s.add(Cache(gc_code=gc_code, name=gc_code, cache_type="Traditional Cache",
                    latitude=0.5, longitude=0.5, country=country, state=state, county=county))
        s.commit()


def _loc(gc_code: str) -> tuple:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code=gc_code).one()
        return c.country, c.state, c.county


def _geocode(db, codes, new_codes=(), locked=(), only_empty=True):
    from opensak.geo.reverse_geocode import LOCATION_FIELDS, reverse_geocode, rows_for_codes
    rows = rows_for_codes(codes, db, fields=LOCATION_FIELDS, only_empty=only_empty,
                          locked=locked, new_codes=new_codes)
    return rows, reverse_geocode(rows, db, fields=LOCATION_FIELDS, only_empty=only_empty)


def test_lookup_leaves_a_locked_field_of_an_existing_cache(db, boundaries):
    _add("GC1", county="")
    _geocode(db, ["GC1"], locked={"county"})
    assert _loc("GC1") == ("Testland", "Teststate", "")


def test_lookup_fills_a_locked_field_of_a_new_cache(db, boundaries):
    _add("GC1")
    _geocode(db, ["GC1"], new_codes={"GC1"}, locked={"county"})
    assert _loc("GC1") == ("Testland", "Teststate", "Alpha County")


def test_lookup_always_mode_keeps_locked_fields(db, boundaries):
    _add("GC1", country="Denmark", state="Zealand", county="Old")
    _geocode(db, ["GC1"], locked={"country", "county"}, only_empty=False)
    assert _loc("GC1") == ("Denmark", "Teststate", "Old")


def test_lookup_leaves_out_a_cache_with_only_locked_fields_missing(db, boundaries):
    _add("GC1", country="Denmark", state="Zealand", county=None)
    rows, _ = _geocode(db, ["GC1"], locked={"county"})
    assert rows == []
    assert _loc("GC1") == ("Denmark", "Zealand", None)


def test_service_lookup_respects_locks(db, boundaries, tmp_path, monkeypatch):
    from opensak.importer.gpx_import_service import run_gpx_import
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", True)
    at = re.sub(r'<wpt lat="[^"]+" lon="[^"]+">', '<wpt lat="0.5" lon="0.5">', SAMPLE_GPX)
    at = re.sub(r"\s*<groundspeak:county>[^<]*</groundspeak:county>", "", at)
    _add("GC12345", county="Mine")
    with get_session() as s:
        s.query(Cache).filter_by(gc_code="GC12345").update({Cache.county: None})
        s.commit()
    gpx = write_gpx(tmp_path, "a.gpx", at)
    report = run_gpx_import([gpx], db, options=_lock("county"), geocode=True)
    assert report.ok
    assert _loc("GC12345")[2] is None          # existing, county locked
    assert _loc("GC99999")[2] == "Alpha County"  # new: looked up


# ── Command line ────────────────────────────────────────────────────────────

def test_cli_lock_fields(capsys, tmp_path):
    from opensak import cli
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    assert cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path), "--json"]) == 0
    gpx = write_gpx(tmp_path, "b.gpx", _changed())
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--lock-fields", "county,name", "--location-fields", "none", "--json"])
    capsys.readouterr()
    assert code == 0
    from opensak.db.database import session_on
    with session_on(nightly.path) as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        assert (c.name, c.county, c.country) == ("Test Traditional", "Copenhagen", "Sweden")


def test_cli_parses_lock_fields():
    from opensak import cli
    args = cli.parse_args(["import", "gpx", "a.gpx", "--db", "N", "--lock-fields", "Hint, name"])
    assert args.lock_fields == ("name", "hint")
    assert cli.parse_args(["import", "gpx", "a.gpx", "--db", "N"]).lock_fields == ()


def test_cli_bad_lock_field():
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    assert cli.main(["import", "gpx", "a.gpx", "--db", "N", "--lock-fields", "colour"]) \
        == EXIT_USAGE


# ── Lua ─────────────────────────────────────────────────────────────────────

class _Host:
    def database_name(self):
        return "Default"

    def clear_filter(self):
        pass

    def cache_count(self):
        return 0

    def database_list_changed(self):
        pass

    def caches_removed(self):
        pass

    def approve_macro_write(self, macro, change=None, editing=False):
        from opensak.macro import WriteApproval
        return WriteApproval.SESSION

    def approve_folder(self, target, folder, write, macro=None):
        from opensak.macro.runtime import FolderApproval
        return FolderApproval.ONCE

    def caches_changed(self, codes, added):
        pass

    def end_macro(self):
        pass


def _lua(source: str, folder: Path) -> list[str]:
    from opensak.macro import FolderPermission, MacroRuntime
    out: list[str] = []
    host: Any = _Host()
    MacroRuntime(host, output=out.append,
                 folder_permissions=[FolderPermission(str(folder), read=True, write=False)],
                 import_settings_dir=folder / "import_settings").run(
        source, chunk_name="m.lua", base_dir=folder)
    return out


@pytest.fixture
def active():
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    return manager.active


def _active_name() -> str:
    with get_session() as s:
        return s.query(Cache).filter_by(gc_code="GC12345").one().name


def test_lua_locked_fields(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    write_gpx(tmp_path, "b.gpx", _changed())
    _lua('opensak.import_gpx("a.gpx", { quiet = true }) '
         'opensak.import_gpx("b.gpx", { quiet = true, locked_fields = { "name" } })', tmp_path)
    assert _active_name() == "Test Traditional"


def test_lua_takes_the_locks_of_a_saved_setting_and_the_table_replaces_them(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    b = write_gpx(tmp_path, "b.gpx", _changed())
    GpxImportProfile("Locked", GpxImportSettings(files=[str(b)], options=_lock("name"))).save(
        tmp_path / "import_settings")
    _lua('opensak.import_gpx("a.gpx", { quiet = true }) '
         'opensak.import_gpx("Locked", { quiet = true })', tmp_path)
    assert _active_name() == "Test Traditional"
    _lua('opensak.import_gpx("Locked", { quiet = true, locked_fields = {} })', tmp_path)
    assert _active_name() == "Renamed"


def test_lua_bad_locked_field(active, tmp_path):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="locked_fields must be a list of"):
        _lua('opensak.import_gpx("a.gpx", { locked_fields = { "colour" } })', tmp_path)


# ── Dialog ──────────────────────────────────────────────────────────────────

@pytest.fixture
def dlg(qtbot, monkeypatch):
    pytest.importorskip("pytestqt")
    from types import SimpleNamespace
    from opensak.gui.dialogs.import_dialog import ImportDialog
    mgr = SimpleNamespace(active_path=Path("/active.db"), databases=[
        SimpleNamespace(name="Active", path=Path("/active.db"))])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    d = ImportDialog()
    qtbot.addWidget(d)
    return d


def test_dialog_shows_and_keeps_the_locked_fields(dlg):
    from opensak.lang import tr
    assert dlg._collect_options().locked_fields == ()
    assert dlg._lock_summary.text() == tr("import_lock_none")
    dlg._apply_settings(GpxImportSettings(options=_lock("name", "county")))
    assert dlg._collect_options().locked_fields == ("name", "county")
    assert dlg._lock_summary.text() == f"{tr('col_name')}, {tr('col_county')}"


def test_dialog_chooser(dlg, qtbot, monkeypatch):
    from PySide6.QtWidgets import QDialog
    from opensak.gui.dialogs.import_dialog import LockedFieldsDialog

    chooser = LockedFieldsDialog(("hint",), dlg)
    qtbot.addWidget(chooser)
    assert chooser.locked_fields() == ("hint",)
    chooser._checks["coordinates"].setChecked(True)
    assert chooser.locked_fields() == ("coordinates", "hint")
    chooser._clear()
    assert chooser.locked_fields() == ()

    def fake_exec(self):
        self._checks["status"].setChecked(True)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(LockedFieldsDialog, "exec", fake_exec)
    dlg._choose_locked_fields()
    assert dlg._collect_options().locked_fields == ("status",)


def test_every_lock_label_is_translated():
    from opensak.gui.dialogs.import_dialog import locked_field_label
    for name in LOCKABLE_FIELDS:
        label = locked_field_label(name)
        assert label and not label.startswith(("import_lock_", "col_")), name


def test_dialog_looks_up_with_the_locks(dlg, monkeypatch):
    import opensak.geo.reverse_geocode as geo
    from unittest.mock import MagicMock
    seen: dict = {}
    monkeypatch.setattr(geo, "rows_for_codes",
                        lambda codes, db_path, **kw: seen.update(kw) or [])
    dlg._imported_codes = {"GC1", "GC2"}
    dlg._new_codes = {"GC2"}
    dlg._run_options = _lock("county", "name")
    monkeypatch.setattr(dlg, "_finish_geocoding", MagicMock())
    dlg._start_geocoding()
    assert seen["locked"] == {"county"} and seen["new_codes"] == {"GC2"}


def test_json_of_the_cli_still_loads(capsys, tmp_path):
    # --lock-fields doesn't change the JSON output's keys.
    from opensak import cli
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly2")
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path), "--lock-fields", "name",
              "--json"])
    assert json.loads(capsys.readouterr().out)["created"] == 2
