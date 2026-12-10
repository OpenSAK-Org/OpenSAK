"""tests/unit-tests/test_import_locations_1415.py — issue #1415, step 3.

After a GPX import, country / state / county are looked up from the
coordinates of the imported caches, with GSAK's County/State update
choices but without its letter codes:

- which fields: country, state, county (none = no lookup);
- only when empty (no value, "nil" or "none"), or always replace.

Each field is written on its own: before, a cache missing only its state got
all three replaced, so a county from GSAK was overwritten (or cleared where
the boundary data has none). A lookup without a value never clears a field
now, and only the caches of the import are looked up, not every cache of
the database that misses a field.

The lookup runs on a small synthetic boundary dataset (tests.data):
(0.5, 0.5) is Testland / Teststate / Alpha County, (21.5, 21.5) has no county.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache
from opensak.geo.reverse_geocode import (
    LOCATION_FIELDS, is_empty_location, reverse_geocode, rows_for_codes,
)
from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, build_boundary_test_data, make_variant_gpx, write_gpx

ALPHA = ("Testland", "Teststate", "Alpha County")


@pytest.fixture(autouse=True)
def boundaries(monkeypatch, tmp_path):
    """The synthetic boundary data, and no county pack download."""
    import tempfile
    data = tmp_path / "boundaries"
    data.mkdir()
    build_boundary_test_data(data)
    monkeypatch.setenv("OPENSAK_BOUNDARIES_DIR", str(data))
    monkeypatch.setattr("opensak.geo.packs.fetch_packs", lambda *a, **k: 0)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "loc1415.db"
    init_db(db_path=path)
    return path


def _at(content: str, lat: float, lon: float) -> str:
    """*content* with every cache at (lat, lon), without a county (a plain
    gc.com file has none)."""
    content = re.sub(r"\s*<groundspeak:county>[^<]*</groundspeak:county>", "", content)
    return re.sub(r'<wpt lat="[^"]+" lon="[^"]+">', f'<wpt lat="{lat}" lon="{lon}">', content)


def _add(gc_code: str, lat: float = 0.5, lon: float = 0.5, *,
         country=None, state=None, county=None) -> None:
    with get_session() as s:
        s.add(Cache(gc_code=gc_code, name=gc_code, cache_type="Traditional Cache",
                    latitude=lat, longitude=lon,
                    country=country, state=state, county=county))
        s.commit()


def _loc(gc_code: str) -> tuple:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code=gc_code).one()
        return c.country, c.state, c.county


def _geocode(codes, db: Path, fields=LOCATION_FIELDS, only_empty=True):
    rows = rows_for_codes(codes, db, fields=fields, only_empty=only_empty)
    return reverse_geocode(rows, db, fields=fields, only_empty=only_empty)


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_is_what_an_import_did_before():
    options = GpxImportOptions()
    assert options.location_fields == ("country", "state", "county")
    assert options.location_only_empty is True


def test_old_settings_look_up_all_three_only_where_empty():
    options = GpxImportSettings.from_dict({"files": []}).options
    assert options.location_fields == LOCATION_FIELDS and options.location_only_empty


def test_settings_round_trip(tmp_path):
    settings = GpxImportSettings(options=GpxImportOptions(
        location_fields=("county",), location_only_empty=False))
    GpxImportProfile("County", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "County.json").settings == settings


def test_no_field_is_saved_as_no_lookup():
    data = GpxImportOptions(location_fields=()).to_dict()
    assert data["location_fields"] == []
    assert GpxImportOptions.from_dict(data).location_fields == ()


def test_saved_fields_are_put_in_order_and_unknown_ones_dropped():
    options = GpxImportOptions.from_dict({"location_fields": ["county", "planet", "country"]})
    assert options.location_fields == ("country", "county")


@pytest.mark.parametrize("value, empty", [
    (None, True), ("", True), ("  ", True), ("nil", True), ("None", True), ("NONE ", True),
    ("Bern", False), ("Nile", False),
])
def test_empty_location(value, empty):
    assert is_empty_location(value) is empty


# ── The lookup: each field on its own ───────────────────────────────────────

def test_only_empty_keeps_a_known_county(db):
    # The bug: a cache missing only its state got all three replaced.
    _add("GC1", country="Testland", state=None, county="My County")
    result = _geocode(["GC1"], db)
    assert _loc("GC1") == ("Testland", "Teststate", "My County")
    assert (result.updated, result.skipped) == (1, 0)


def test_nil_and_none_count_as_empty(db):
    _add("GC1", country="nil", state="None", county="")
    _geocode(["GC1"], db)
    assert _loc("GC1") == ALPHA


def test_only_the_chosen_fields(db):
    _add("GC1")
    _geocode(["GC1"], db, fields=("county",))
    assert _loc("GC1") == (None, None, "Alpha County")


def test_always_replaces_the_chosen_fields_only(db):
    _add("GC1", country="Denmark", state="Zealand", county="Old County")
    _geocode(["GC1"], db, fields=("state", "county"), only_empty=False)
    assert _loc("GC1") == ("Denmark", "Teststate", "Alpha County")


def test_a_lookup_without_a_value_never_clears(db):
    _add("GC1", 21.5, 21.5, county="My County")   # no county polygon here
    _geocode(["GC1"], db, fields=("county",), only_empty=False)
    assert _loc("GC1")[2] == "My County"


def test_an_unchanged_cache_is_counted_as_skipped(db):
    _add("GC1", country="Testland", state="Teststate", county="Alpha County")
    result = _geocode(["GC1"], db, only_empty=False)
    assert (result.updated, result.skipped) == (0, 1)


def test_rows_for_codes_only_the_codes_given(db):
    _add("GC1")
    _add("GC2")
    assert [r.gc_code for r in rows_for_codes(["GC1"], db)] == ["GC1"]


def test_rows_for_codes_only_empty_leaves_out_complete_caches(db):
    _add("GC1", country="A", state="B", county="C")
    _add("GC2", country="A", state="B", county=None)
    assert [r.gc_code for r in rows_for_codes(["GC1", "GC2"], db)] == ["GC2"]
    assert [r.gc_code for r in rows_for_codes(["GC1", "GC2"], db, fields=("state",))] == []
    assert len(rows_for_codes(["GC1", "GC2"], db, only_empty=False)) == 2


def test_update_locations_dialog_still_writes_all_three(db):
    # fields=None: the Update locations dialog, unchanged by this step.
    _add("GC1", country="Testland", state=None, county="My County")
    rows = rows_for_codes(["GC1"], db, only_empty=False)
    reverse_geocode(rows, db)
    assert _loc("GC1") == ALPHA


# ── After an import (service, command line) ─────────────────────────────────

def _run(db: Path, files: list[Path], options=None):
    from opensak.importer.gpx_import_service import run_gpx_import
    return run_gpx_import(files, db, options=options, geocode=True)


def test_import_looks_up_only_the_imported_caches(db, tmp_path):
    _add("GCOTHER")   # in the database, not in the file: left alone
    gpx = write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    report = _run(db, [gpx])
    assert report.locations is not None and report.locations.updated == 2
    # The file's country and state stay (only empty fields), the county is new.
    assert _loc("GC12345") == ("Denmark", "Zealand", "Alpha County")
    assert _loc("GCOTHER") == (None, None, None)


def test_import_always_replaces_the_file_values(db, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    _run(db, [gpx], GpxImportOptions(location_fields=("country",), location_only_empty=False))
    assert _loc("GC12345") == ("Testland", "Zealand", None)


def test_import_without_fields_looks_nothing_up(db, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    report = _run(db, [gpx], GpxImportOptions(location_fields=()))
    assert report.locations is None
    assert _loc("GC12345") == ("Denmark", "Zealand", None)


def test_flag_only_caches_are_not_looked_up(db, tmp_path):
    # "If matched, only set the user flag" leaves their data alone.
    _add("GC12345", 0.5, 0.5)
    gpx = write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    _run(db, [gpx], GpxImportOptions(set_user_flag=True, user_flag_only_matched=True))
    assert _loc("GC12345") == (None, None, None)
    assert _loc("GC99999") == ("Denmark", "Region Midtjylland", "Alpha County")


@pytest.mark.parametrize("arg, expected", [
    ("county", ("county",)),
    ("County, country", ("country", "county")),
    ("none", ()),
])
def test_cli_location_fields(arg, expected):
    from opensak import cli
    args = cli.parse_args(["import", "gpx", "a.gpx", "--db", "N", "--location-fields", arg])
    assert args.location_fields == expected and not args.location_always


def test_cli_defaults():
    from opensak import cli
    args = cli.parse_args(["import", "gpx", "a.gpx", "--db", "N", "--location-always"])
    assert args.location_fields == LOCATION_FIELDS and args.location_always


@pytest.mark.parametrize("arg", ["planet", "", "none,county"])
def test_cli_bad_location_fields(capsys, arg):
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    assert cli.main(["import", "gpx", "a.gpx", "--db", "N", "--location-fields", arg]) == EXIT_USAGE
    assert "--location-fields expects" in capsys.readouterr().err


def test_cli_run(capsys, tmp_path):
    from opensak import cli
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--location-fields", "county", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["locations"] == {"updated": 2, "unchanged": 0, "errors": 0}


# ── Lua: opensak.import_gpx() ───────────────────────────────────────────────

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


def _active_loc(active, gc_code: str) -> tuple:
    import sqlite3
    conn = sqlite3.connect(active.path)
    try:
        return conn.execute("SELECT country, state, county FROM caches WHERE gc_code = ?",
                            (gc_code,)).fetchone()
    finally:
        conn.close()


def test_lua_looks_nothing_up_by_default(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true }) '
               'print(r.locations == nil)', tmp_path)
    assert out == ["true"]
    assert _active_loc(active, "GC12345") == ("Denmark", "Zealand", None)


def test_lua_ignores_the_lookup_of_a_saved_setting(active, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", _at(SAMPLE_GPX, 0.5, 0.5))
    GpxImportProfile("Loc", GpxImportSettings(files=[str(gpx)])).save(
        tmp_path / "import_settings")
    out = _lua('local r = opensak.import_gpx("Loc", { quiet = true }) '
               'print(r.locations == nil)', tmp_path)
    assert out == ["true"]


def test_lua_location_fields(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", _at(make_variant_gpx("GCLUA01", "GCLUA02", "501", "502"),
                                     0.5, 0.5))
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, '
               'location_fields = { "county", "state" }, location_only_empty = false }) '
               'print(r.locations.updated, r.locations.unchanged, r.locations.errors)',
               tmp_path)
    assert out == ["2\t0\t0"]
    assert _active_loc(active, "GCLUA01") == ("Denmark", "Teststate", "Alpha County")


@pytest.mark.parametrize("options, message", [
    ('{ location_fields = { "planet" } }', "location_fields must be a list"),
    ('{ location_fields = "county" }', "location_fields must be a list"),
    ("{ location_only_empty = false }", "location_only_empty needs location_fields"),
    ('{ location_fields = { "county" }, location_only_empty = "no" }',
     "location_only_empty must be true or false"),
])
def test_lua_bad_location_options(active, tmp_path, options, message):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match=message):
        _lua(f'opensak.import_gpx("a.gpx", {options})', tmp_path)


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


def test_dialog_defaults(dlg):
    assert all(c.isChecked() for c in dlg._chk_loc.values())
    assert dlg._rb_loc_empty.isChecked() and dlg._rb_loc_empty.isEnabled()


def test_dialog_round_trip(dlg):
    options = GpxImportOptions(location_fields=("state",), location_only_empty=False)
    dlg._apply_settings(GpxImportSettings(options=options))
    assert dlg._rb_loc_always.isChecked()
    assert dlg._collect_options() == options


def test_dialog_mode_greyed_out_without_a_field(dlg):
    dlg._apply_settings(GpxImportSettings(options=GpxImportOptions(location_fields=())))
    assert not dlg._rb_loc_empty.isEnabled() and not dlg._rb_loc_always.isEnabled()
    dlg._chk_loc["county"].setChecked(True)
    assert dlg._rb_loc_empty.isEnabled()


def test_dialog_looks_up_the_imported_caches_with_the_chosen_fields(dlg, monkeypatch):
    import opensak.geo.reverse_geocode as geo
    from unittest.mock import MagicMock
    seen: dict = {}
    monkeypatch.setattr(geo, "rows_for_codes",
                        lambda codes, db_path, fields, only_empty, **kw: seen.update(
                            codes=set(codes), fields=fields, only_empty=only_empty) or ["row"])

    class FakeGeo:
        def __init__(self, rows, parent=None, db_path=None, fields=None, only_empty=False):
            seen.update(worker=(fields, only_empty))
            self.all_done = self.cancelled = self.finished = MagicMock()
            self.deleteLater = MagicMock()
            self.isRunning = MagicMock(return_value=False)

        def start(self):
            pass

    monkeypatch.setattr("opensak.gui.dialogs.update_location_dialog.ReverseGeocodeWorker",
                        FakeGeo)
    dlg._imported_codes = {"GC1", "GC2"}
    dlg._run_options = GpxImportOptions(location_fields=("county",), location_only_empty=False)
    dlg._start_geocoding()
    assert seen == {"codes": {"GC1", "GC2"}, "fields": ("county",), "only_empty": False,
                    "worker": (("county",), False)}
