"""tests/unit-tests/test_import_clear_database_1415.py — issue #1415, step 9:
GSAK's "Clear database before loading" for the GPX import.

Every cache of the target database is deleted (with its logs, waypoints,
attributes, trackables, user notes and companion rows) once, before the
first file. It is destructive, so:
- the dialog asks each time, naming the database and the cache count
  (No is the default), and never restores it from "last used";
- Lua macros take it only from their own options table, never from a
  saved setting;
- the command line needs an explicit --clear-database.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache, Log, UserNote, Waypoint
from opensak.importer import clear_all_caches, import_gpx
from opensak.importer.gpx_import_settings import (
    BeforeImport, GpxImportOptions, GpxImportProfile, GpxImportSettings, before_import,
)
from tests.data import SAMPLE_GPX, make_gpx_with_inline_wpt, make_variant_gpx, write_gpx


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "clear1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str = SAMPLE_GPX, name: str = "pq.gpx", options=None):
    gpx = write_gpx(tmp_path, name, content)
    with get_session() as s:
        return import_gpx(gpx, s, options=options)


def _codes() -> list[str]:
    with get_session() as s:
        return sorted(c for (c,) in s.query(Cache.gc_code))


def _fill(tmp_path) -> None:
    """Two caches with logs and an inline waypoint, two other caches, and a
    user note."""
    _import(tmp_path, make_gpx_with_inline_wpt())
    _import(tmp_path, make_variant_gpx("GCOLD01", "GCOLD02"), name="old.gpx")
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GCOLD01").one()
        s.add(UserNote(cache_id=cache.id, note="mine"))
        s.commit()


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_is_off():
    options = GpxImportOptions()
    assert options.clear_database is False and not options.has_steps_before
    assert GpxImportSettings.from_dict({"files": []}).options.clear_database is False


def test_named_setting_round_trip(tmp_path):
    settings = GpxImportSettings(options=GpxImportOptions(clear_database=True))
    GpxImportProfile("Fresh", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "Fresh.json").settings == settings


def test_last_used_never_keeps_it(tmp_path):
    settings = GpxImportSettings(files=["a.gpx"], options=GpxImportOptions(
        clear_database=True, set_user_flag=True))
    GpxImportProfile.save_last_used(settings, tmp_path)
    loaded = GpxImportProfile.load_last_used(tmp_path)
    assert loaded.options.clear_database is False
    assert loaded.options.set_user_flag is True and loaded.files == ["a.gpx"]
    assert settings.options.clear_database is True   # the caller's object is untouched


def test_has_steps_before():
    assert GpxImportOptions(clear_database=True).has_steps_before


# ── Clearing ────────────────────────────────────────────────────────────────

def test_clear_all_caches(db, tmp_path):
    _fill(tmp_path)
    with get_session() as s:
        assert clear_all_caches(s) == 4
    with get_session() as s:
        for model in (Cache, Log, Waypoint, UserNote):
            assert s.query(model).count() == 0, model


def test_clear_all_caches_on_an_empty_database(db):
    with get_session() as s:
        assert clear_all_caches(s) == 0


def test_before_import_clears_the_database_then_the_flags(db, tmp_path):
    _fill(tmp_path)
    with get_session() as s:
        done = before_import(s, GpxImportOptions(clear_database=True, set_user_flag=True,
                                                 clear_user_flags=True))
    assert done == BeforeImport(caches_deleted=4, flags_cleared=0)
    assert _codes() == []


def test_before_import_without_options(db):
    with get_session() as s:
        assert before_import(s, None) == BeforeImport()


def test_service_import_leaves_only_the_files_caches(db, tmp_path):
    from opensak.importer.gpx_import_service import run_gpx_import
    _fill(tmp_path)
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    report = run_gpx_import([gpx], db, options=GpxImportOptions(clear_database=True),
                            geocode=False)
    assert report.ok and report.caches_deleted == 4
    assert report.total("created") == 2
    assert _codes() == ["GC12345", "GC99999"]
    assert any("Caches deleted first: 4" in line for line in report.summary_lines())


def test_companion_rows_are_deleted_with_the_caches(db, tmp_path, monkeypatch):
    import opensak.db.cache_delete as cd
    _fill(tmp_path)
    seen: list = []
    monkeypatch.setattr(cd, "_delete_companion_rows", lambda session, codes: seen.extend(codes))
    with get_session() as s:
        clear_all_caches(s)
    assert sorted(seen) == ["GC12345", "GC99999", "GCOLD01", "GCOLD02"]


# ── Command line ────────────────────────────────────────────────────────────

def _nightly(tmp_path, name: str):
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    return manager.new_database(name)


def test_cli_clear_database(capsys, tmp_path):
    from opensak import cli
    from opensak.db.database import session_on
    nightly = _nightly(tmp_path, "Nightly")
    old = write_gpx(tmp_path, "old.gpx", make_variant_gpx("GCOLD01", "GCOLD02"))
    assert cli.main(["import", "gpx", str(old), "--db", str(nightly.path), "--json"]) == 0
    capsys.readouterr()
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--clear-database", "--location-fields", "none", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert (data["caches_deleted"], data["created"]) == (2, 2)
    with session_on(nightly.path) as s:
        assert sorted(c for (c,) in s.query(Cache.gc_code)) == ["GC12345", "GC99999"]


def test_cli_does_not_clear_without_the_flag(capsys, tmp_path):
    from opensak import cli
    nightly = _nightly(tmp_path, "Nightly2")
    old = write_gpx(tmp_path, "old.gpx", make_variant_gpx("GCOLD01", "GCOLD02"))
    cli.main(["import", "gpx", str(old), "--db", str(nightly.path), "--json"])
    capsys.readouterr()
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path), "--json"])
    assert json.loads(capsys.readouterr().out)["caches_deleted"] == 0


# ── Lua ─────────────────────────────────────────────────────────────────────

class _Host:
    def __init__(self):
        self.removed = 0

    def database_name(self):
        return "Default"

    def clear_filter(self):
        pass

    def cache_count(self):
        return 0

    def database_list_changed(self):
        pass

    def caches_removed(self):
        self.removed += 1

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


def _lua(source: str, folder: Path, host: Any = None) -> list[str]:
    from opensak.macro import FolderPermission, MacroRuntime
    out: list[str] = []
    the_host: Any = host or _Host()
    MacroRuntime(the_host, output=out.append,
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


def test_lua_clear_database(active, tmp_path):
    write_gpx(tmp_path, "old.gpx", make_variant_gpx("GCOLD01", "GCOLD02"))
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    host = _Host()
    out = _lua('opensak.import_gpx("old.gpx", { quiet = true }) '
               'local r = opensak.import_gpx("a.gpx", { quiet = true, clear_database = true }) '
               'print(r.caches_deleted, r.created)', tmp_path, host)
    assert out[-1].split("\t")[1] == "2"
    assert int(out[-1].split("\t")[0]) >= 2
    assert "GCOLD01" not in _codes() and "GC12345" in _codes()
    assert host.removed == 1


def test_lua_never_takes_it_from_a_setting(active, tmp_path):
    write_gpx(tmp_path, "old.gpx", make_variant_gpx("GCOLD01", "GCOLD02"))
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Fresh", GpxImportSettings(
        files=[str(gpx)], options=GpxImportOptions(clear_database=True))).save(
        tmp_path / "import_settings")
    out = _lua('opensak.import_gpx("old.gpx", { quiet = true }) '
               'local r = opensak.import_gpx("Fresh", { quiet = true }) '
               'print(r.caches_deleted)', tmp_path)
    assert out == ["0"]
    assert "GCOLD01" in _codes()


def test_lua_clear_database_must_be_boolean(active, tmp_path):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="clear_database must be true or false"):
        _lua('opensak.import_gpx("a.gpx", { clear_database = "yes" })', tmp_path)


# ── Dialog ──────────────────────────────────────────────────────────────────

@pytest.fixture
def dlg(qtbot, monkeypatch, db):
    pytest.importorskip("pytestqt")
    from opensak.gui.dialogs.import_dialog import ImportDialog
    mgr = SimpleNamespace(active_path=db, databases=[SimpleNamespace(name="Active", path=db)])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    d = ImportDialog()
    qtbot.addWidget(d)
    return d


def _answer(monkeypatch, button: str) -> list:
    from opensak.gui.dialogs import import_dialog
    asked: list = []

    def warning(parent, title, text, buttons, default):
        asked.append((text, default))
        return getattr(import_dialog.QMessageBox.StandardButton, button)
    monkeypatch.setattr(import_dialog.QMessageBox, "warning", staticmethod(warning))
    return asked


def test_dialog_checkbox(dlg):
    assert dlg._collect_options().clear_database is False
    dlg._apply_settings(GpxImportSettings(options=GpxImportOptions(clear_database=True)))
    assert dlg._collect_options().clear_database is True


def test_dialog_asks_with_the_count_and_no_is_the_default(dlg, monkeypatch, tmp_path):
    from opensak.gui.dialogs import import_dialog
    _fill(tmp_path)
    asked = _answer(monkeypatch, "No")
    assert dlg._confirm_clear_database() is False
    text, default = asked[0]
    assert "4" in text and "Active" in text
    assert default == import_dialog.QMessageBox.StandardButton.No


def test_dialog_yes(dlg, monkeypatch, tmp_path):
    _fill(tmp_path)
    _answer(monkeypatch, "Yes")
    assert dlg._confirm_clear_database() is True


def test_dialog_doesnt_ask_for_an_empty_database(dlg, monkeypatch):
    asked = _answer(monkeypatch, "No")
    assert dlg._confirm_clear_database() is True
    assert asked == []


def test_dialog_no_doesnt_start_the_import(dlg, monkeypatch, tmp_path):
    _fill(tmp_path)
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    dlg.add_files([gpx])
    dlg._chk_clear_db.setChecked(True)
    _answer(monkeypatch, "No")
    started: list = []
    monkeypatch.setattr("opensak.gui.dialogs.import_dialog.ImportWorker",
                        lambda *a, **k: started.append(1))
    dlg._start_import()
    assert started == []
    assert dlg._import_btn.isEnabled()
    assert len(_codes()) == 4


def test_dialog_logs_the_deleted_caches(dlg):
    from opensak.lang import tr
    dlg._on_caches_deleted(7)
    assert tr("import_caches_deleted", count=7) in dlg._log.toPlainText()
    assert dlg._any_success
