"""tests/unit-tests/test_import_found_status_1415.py — issue #1415, step 6:
GSAK's "Found status update" for the GPX import.

- found_only (default, what an import always did): a cache the file marks
  as found by me is set to found; nothing is set to not found;
- always: a cache already in the database that the file doesn't mark as
  found is set to not found too (found date cleared, as Mark as not found
  does), counted in ImportResult.found_cleared;
- never: caches already in the database keep their found status, date
  and count.

New caches always get the file's status.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache
from opensak.importer import import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    FOUND_STATUS_MODES, GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, make_variant_gpx, make_zip, write_gpx

# GC12345 marked as found by the PQ owner (gc.com's convention).
FOUND_GPX = SAMPLE_GPX.replace("<sym>Geocache</sym>", "<sym>Geocache Found</sym>", 1)
MARKED = datetime(2025, 5, 5)


def _found(mode: str, **kw) -> GpxImportOptions:
    return GpxImportOptions(found_status=mode, **kw)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "found1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str = SAMPLE_GPX, options=None, name: str = "pq.gpx"):
    gpx = write_gpx(tmp_path, name, content)
    with get_session() as s:
        return import_gpx(gpx, s, options=options)


def _set(gc_code: str, **fields) -> None:
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code=gc_code).one()
        for key, value in fields.items():
            setattr(cache, key, value)
        s.commit()


def _state(gc_code: str = "GC12345") -> tuple:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code=gc_code).one()
        return c.found, c.found_date


def _mark_found(gc_code: str = "GC12345") -> None:
    _set(gc_code, found=True, found_date=MARKED, found_log_count=1)


def _sample_is_not_found():
    # The test data: GC12345 is not marked as found in SAMPLE_GPX.
    assert "<sym>Geocache</sym>" in SAMPLE_GPX


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_is_found_only():
    assert GpxImportOptions().found_status == "found_only"
    assert GpxImportSettings.from_dict({"files": []}).options.found_status == "found_only"


@pytest.mark.parametrize("mode", FOUND_STATUS_MODES)
def test_round_trip(tmp_path, mode):
    settings = GpxImportSettings(options=_found(mode))
    GpxImportProfile("F", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "F.json").settings == settings


@pytest.mark.parametrize("value", ["sometimes", 1, None])
def test_invalid_mode_falls_back_to_found_only(value):
    assert GpxImportOptions.from_dict({"found_status": value}).found_status == "found_only"


# ── found_only (default) ────────────────────────────────────────────────────

def test_found_only_sets_found(db, tmp_path):
    _import(tmp_path)
    _import(tmp_path, FOUND_GPX, options=_found("found_only"))
    assert _state()[0] is True


def test_found_only_never_clears(db, tmp_path):
    _sample_is_not_found()
    _import(tmp_path)
    _mark_found()
    result = _import(tmp_path, options=_found("found_only"))
    assert _state() == (True, MARKED)
    assert result.found_cleared == 0


def test_no_options_is_found_only(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    _import(tmp_path)
    assert _state() == (True, MARKED)


# ── always ──────────────────────────────────────────────────────────────────

def test_always_clears_found_and_date(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    result = _import(tmp_path, options=_found("always"))
    assert _state() == (False, None)
    assert result.found_cleared == 1
    assert result.updated == 2


def test_always_still_sets_found(db, tmp_path):
    _import(tmp_path)
    result = _import(tmp_path, FOUND_GPX, options=_found("always"))
    assert _state()[0] is True
    assert result.found_cleared == 0


def test_always_counts_only_caches_that_were_found(db, tmp_path):
    _import(tmp_path)
    result = _import(tmp_path, options=_found("always"))
    assert result.found_cleared == 0
    assert _state() == (False, None)


def test_always_leaves_caches_not_in_the_file(db, tmp_path):
    _import(tmp_path)
    _import(tmp_path, make_variant_gpx("GCOTHER", "GCOTHR2"))
    _mark_found("GCOTHER")
    _import(tmp_path, options=_found("always"))
    assert _state("GCOTHER") == (True, MARKED)


def test_always_leaves_caches_the_update_mode_left_out(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    result = _import(tmp_path, options=_found("always", update_mode="add"))
    assert _state() == (True, MARKED)
    assert result.found_cleared == 0


def test_always_leaves_caches_that_only_get_the_flag(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    _import(tmp_path, options=_found("always", set_user_flag=True,
                                     user_flag_only_matched=True))
    assert _state() == (True, MARKED)


def test_always_in_a_zip(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": SAMPLE_GPX})
    with get_session() as s:
        result = import_zip(zip_path, s, options=_found("always"))
    assert _state() == (False, None)
    assert result.found_cleared == 1


def test_always_count_survives_a_replayed_batch(db, tmp_path):
    # A cache that can't be saved makes _flush_cache_batch replay the batch
    # cache by cache; the count must not double up or include the bad one.
    from opensak.importer import (
        ImportResult, _flush_cache_batch, _load_existing_gc_map, _parse_gpx_to_data,
    )
    _import(tmp_path)
    _mark_found()
    _mark_found("GC99999")
    with get_session() as s:
        existing = _load_existing_gc_map(s)
        result = ImportResult()
        good, bad = _parse_gpx_to_data(write_gpx(tmp_path, "b.gpx", SAMPLE_GPX))[0]
        bad["cache_type"] = None   # NOT NULL → this cache fails
        batch = [good, bad]
        _flush_cache_batch(s, batch, "x.gpx", existing, result, found_status="always")
        s.commit()
    assert result.found_cleared == 1
    assert result.skipped == 1
    assert _state("GC99999") == (True, MARKED)
    assert all("_found_cleared" not in d for d in batch)


# ── never ───────────────────────────────────────────────────────────────────

def test_never_keeps_not_found(db, tmp_path):
    _import(tmp_path)
    _import(tmp_path, FOUND_GPX, options=_found("never"))
    assert _state() == (False, None)


def test_never_keeps_found_date_and_count(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    _set("GC12345", found_log_count=7)
    _import(tmp_path, FOUND_GPX, options=_found("never"))
    assert _state() == (True, MARKED)
    with get_session() as s:
        assert s.query(Cache).filter_by(gc_code="GC12345").one().found_log_count == 7


@pytest.mark.parametrize("mode", FOUND_STATUS_MODES)
def test_new_caches_get_the_files_status(db, tmp_path, mode):
    _import(tmp_path, FOUND_GPX, options=_found(mode))
    assert _state()[0] is True
    assert _state("GC99999")[0] is False


# ── Service, command line ───────────────────────────────────────────────────

def test_service_summary(db, tmp_path):
    from opensak.importer.gpx_import_service import run_gpx_import
    _import(tmp_path)
    _mark_found()
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    report = run_gpx_import([gpx], db, options=_found("always"), geocode=False)
    assert report.ok
    assert any("1 set to not found, " in line for line in report.summary_lines())


def test_import_result_text(db, tmp_path):
    _import(tmp_path)
    _mark_found()
    assert "Set not found  : 1" in str(_import(tmp_path, options=_found("always")))


def test_cli_found_status(capsys, tmp_path):
    from opensak import cli
    from opensak.db.database import session_on
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    assert cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path), "--json"]) == 0
    capsys.readouterr()
    with session_on(nightly.path) as s:
        s.query(Cache).filter_by(gc_code="GC12345").update({Cache.found: True})
        s.commit()
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--found-status", "always", "--location-fields", "none", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["found_cleared"] == 1 and data["files"][0]["found_cleared"] == 1


def test_cli_default_and_bad_found_status():
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    assert cli.parse_args(["import", "gpx", "a.gpx", "--db", "N"]).found_status == "found_only"
    assert cli.main(["import", "gpx", "a.gpx", "--db", "N", "--found-status", "sometimes"]) \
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


def test_lua_found_status(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    _lua('opensak.import_gpx("a.gpx", { quiet = true })', tmp_path)
    _mark_found()
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, found_status = "always" }) '
               'print(r.found_cleared, r.files[1].found_cleared)', tmp_path)
    assert out == ["1\t1"]
    assert _state() == (False, None)


def test_lua_takes_the_mode_of_a_saved_setting_and_the_table_replaces_it(active, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Always", GpxImportSettings(files=[str(gpx)],
                                                options=_found("always"))).save(
        tmp_path / "import_settings")
    _lua('opensak.import_gpx("a.gpx", { quiet = true })', tmp_path)
    _mark_found()
    out = _lua('local r = opensak.import_gpx("Always", { quiet = true, '
               'found_status = "found_only" }) print(r.found_cleared)', tmp_path)
    assert out == ["0"]
    out = _lua('local r = opensak.import_gpx("Always", { quiet = true }) '
               'print(r.found_cleared)', tmp_path)
    assert out == ["1"]


def test_lua_bad_found_status(active, tmp_path):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="found_status must be one of"):
        _lua('opensak.import_gpx("a.gpx", { found_status = "sometimes" })', tmp_path)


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


def test_dialog_combo(dlg):
    assert [dlg._found_combo.itemData(i) for i in range(dlg._found_combo.count())] \
        == list(FOUND_STATUS_MODES)
    assert dlg._collect_options().found_status == "found_only"
    dlg._apply_settings(GpxImportSettings(options=_found("never")))
    assert dlg._collect_options().found_status == "never"


def test_dialog_logs_the_count(dlg):
    from opensak.importer import ImportResult
    from opensak.lang import tr
    dlg._run_paths, dlg._run_rows = [Path("/a.gpx")], [0]
    dlg.add_files([Path("/a.gpx")])
    result = ImportResult()
    result.updated, result.found_cleared = 2, 1
    dlg._on_file_finished(0, result)
    assert f"{tr('import_found_cleared'):<20} 1" in dlg._log.toPlainText()
