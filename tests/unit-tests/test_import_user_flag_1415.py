"""tests/unit-tests/test_import_user_flag_1415.py — issue #1415, step 1.

The GPX import gets the user flag options of GSAK's Load GPX dialog:

- "Set the user flag": every cache in the files, new and updated ones,
  gets the user flag; flags already set stay set.
- "If matched, only update the user flag": a cache already in the
  database only gets the flag, its data and waypoints stay as they are;
  new caches are added as usual.
- "Clear all user flags first": once per import, before the first file.

The two sub-options only work together with "Set the user flag" (as in
GSAK). The options are stored with the import settings (older settings
without them load with the defaults), and the dialog, `opensak import gpx`
and opensak.import_gpx() in Lua macros use them.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache, Waypoint
from opensak.importer import import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings, import_file,
)
from tests.data import (
    SAMPLE_GPX, SAMPLE_WPTS_GPX, make_gpx_with_inline_wpt, make_variant_gpx,
    make_zip, write_gpx,
)

FLAG = GpxImportOptions(set_user_flag=True)
FLAG_ONLY = GpxImportOptions(set_user_flag=True, user_flag_only_matched=True)
FLAG_CLEAR = GpxImportOptions(set_user_flag=True, clear_user_flags=True)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "flags1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str = SAMPLE_GPX, options=None, wpts: str | None = None):
    gpx = write_gpx(tmp_path, "pq.gpx", content)
    wpts_path = write_gpx(tmp_path, "pq-wpts.gpx", wpts) if wpts else None
    with get_session() as s:
        return import_gpx(gpx, s, wpts_path=wpts_path, options=options)


def _flags() -> dict[str, bool]:
    with get_session() as s:
        return {c.gc_code: c.user_flag for c in s.query(Cache)}


def _set(gc_code: str, **fields) -> None:
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code=gc_code).one()
        for key, value in fields.items():
            setattr(cache, key, value)
        s.commit()


def _name(gc_code: str) -> str:
    with get_session() as s:
        return s.query(Cache).filter_by(gc_code=gc_code).one().name


def _waypoints(gc_code: str) -> list[tuple[str, float | None]]:
    with get_session() as s:
        return sorted(
            (w.prefix, w.latitude)
            for w in s.query(Waypoint).join(Cache).filter(Cache.gc_code == gc_code)
        )


# ── Settings ────────────────────────────────────────────────────────────────

def test_options_default_to_what_an_import_did_before():
    assert GpxImportSettings().options == GpxImportOptions(
        set_user_flag=False, user_flag_only_matched=False, clear_user_flags=False)


def test_settings_round_trip(tmp_path):
    settings = GpxImportSettings(files=["a.gpx"], options=GpxImportOptions(
        set_user_flag=True, user_flag_only_matched=True, clear_user_flags=True))
    GpxImportProfile("Flags", settings).save(tmp_path)
    loaded = GpxImportProfile.load(tmp_path / "Flags.json").settings
    assert loaded == settings


def test_old_settings_without_options_load_with_defaults():
    settings = GpxImportSettings.from_dict({"database": "", "files": ["a.gpx"], "folders": []})
    assert settings.options == GpxImportOptions()
    assert settings.files == ["a.gpx"]


def test_invalid_option_values_fall_back_to_the_default():
    options = GpxImportOptions.from_dict(
        {"set_user_flag": "yes", "user_flag_only_matched": 1, "clear_user_flags": None})
    assert options == GpxImportOptions()


def test_sub_options_only_work_with_set_user_flag():
    off = GpxImportOptions(user_flag_only_matched=True, clear_user_flags=True)
    assert not off.flag_only_matched and not off.clear_flags_first
    on = GpxImportOptions(set_user_flag=True, user_flag_only_matched=True,
                          clear_user_flags=True)
    assert on.flag_only_matched and on.clear_flags_first


# ── Set the user flag ───────────────────────────────────────────────────────

def test_without_the_option_no_flag_is_set(db, tmp_path):
    _import(tmp_path)
    assert _flags() == {"GC12345": False, "GC99999": False}


def test_set_user_flag_flags_new_caches(db, tmp_path):
    result = _import(tmp_path, options=FLAG)
    assert result.created == 2
    assert _flags() == {"GC12345": True, "GC99999": True}


def test_set_user_flag_flags_updated_caches_and_keeps_other_flags(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GCOTHER", "GC99999"))
    _set("GCOTHER", user_flag=True)
    result = _import(tmp_path, options=FLAG)
    assert (result.created, result.updated) == (1, 1)
    assert _flags() == {"GCOTHER": True, "GC12345": True, "GC99999": True}


def test_set_user_flag_wins_over_a_gsak_flag_in_the_file(db, tmp_path):
    gsak = SAMPLE_GPX.replace(
        "</groundspeak:cache>",
        "</groundspeak:cache>\n    <gsak:wptExtension xmlns:gsak=\"http://www.gsak.net/xmlv1/6\">"
        "<gsak:UserFlag>false</gsak:UserFlag></gsak:wptExtension>", 1)
    _import(tmp_path, gsak, options=FLAG)
    assert _flags()["GC12345"] is True


def test_set_user_flag_in_a_zip(db, tmp_path):
    _import(tmp_path)    # GC12345, GC99999 already there
    zip_path = make_zip(tmp_path, "pq.zip", {
        "pq.gpx": make_variant_gpx("GC12345", "GCNEW01"),
    })
    with get_session() as s:
        result = import_zip(zip_path, s, options=FLAG)
    assert (result.created, result.updated) == (1, 1)
    assert _flags() == {"GC12345": True, "GC99999": False, "GCNEW01": True}


# ── If matched, only update the user flag ───────────────────────────────────

def test_flag_only_matched_leaves_the_data_of_existing_caches(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _set("GC12345", name="My own name")
    result = _import(tmp_path, options=FLAG_ONLY)
    # GC12345 was there: only the flag. GC99999 is new: imported and flagged.
    assert (result.created, result.updated, result.flag_only) == (1, 0, 1)
    assert _name("GC12345") == "My own name"
    assert _flags() == {"GC12345": True, "GCOTHER": False, "GC99999": True}


def test_flag_only_matched_leaves_inline_waypoints(db, tmp_path):
    _import(tmp_path, make_gpx_with_inline_wpt())
    before = _waypoints("GC12345")
    assert before   # the file's parking waypoint
    moved = make_gpx_with_inline_wpt().replace('lat="55.6770"', 'lat="56.0000"')
    result = _import(tmp_path, moved, options=FLAG_ONLY)
    assert result.flag_only == 2
    assert _waypoints("GC12345") == before


def test_flag_only_matched_leaves_companion_waypoints(db, tmp_path):
    _import(tmp_path, wpts=SAMPLE_WPTS_GPX)
    before = _waypoints("GC12345")
    assert before
    moved = SAMPLE_WPTS_GPX.replace('lat="55.6762"', 'lat="56.0000"')
    _import(tmp_path, options=FLAG_ONLY, wpts=moved)
    assert _waypoints("GC12345") == before


def test_flag_only_matched_in_a_zip(db, tmp_path):
    _import(tmp_path)
    _set("GC12345", name="My own name")
    zip_path = make_zip(tmp_path, "pq.zip", {
        "pq.gpx": make_variant_gpx("GC12345", "GCNEW01"),
    })
    with get_session() as s:
        result = import_zip(zip_path, s, options=FLAG_ONLY)
    assert (result.created, result.updated, result.flag_only) == (1, 0, 1)
    assert _name("GC12345") == "My own name"
    assert _flags() == {"GC12345": True, "GC99999": False, "GCNEW01": True}


def test_flag_only_matched_without_set_user_flag_is_a_normal_import(db, tmp_path):
    _import(tmp_path)
    _set("GC12345", name="My own name")
    result = _import(tmp_path, options=GpxImportOptions(user_flag_only_matched=True))
    assert (result.updated, result.flag_only) == (2, 0)
    assert _name("GC12345") != "My own name"
    assert _flags() == {"GC12345": False, "GC99999": False}


# ── Clear all user flags first (once per import) ────────────────────────────

def _run(db: Path, files: list[Path], options):
    from opensak.importer.gpx_import_service import run_gpx_import
    return run_gpx_import(files, db, options=options, geocode=False)


def test_clear_user_flags_first_once_per_import(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GCOTHER", "GCOTHR2", "201", "202"))
    _set("GCOTHER", user_flag=True)
    _set("GCOTHR2", user_flag=True)
    a = write_gpx(tmp_path, "a.gpx", make_variant_gpx("GCAAA01", "GCAAA02", "203", "204"))
    b = write_gpx(tmp_path, "b.gpx", make_variant_gpx("GCBBB01", "GCBBB02", "205", "206"))
    report = _run(db, [a, b], FLAG_CLEAR)
    assert report.ok and report.flags_cleared == 2
    # The flags of the first file survive the second file.
    assert _flags() == {"GCOTHER": False, "GCOTHR2": False, "GCAAA01": True,
                        "GCAAA02": True, "GCBBB01": True, "GCBBB02": True}
    assert "  User flags cleared first: 2" in report.summary_lines()


def test_clear_user_flags_needs_set_user_flag(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GCOTHER", "GCOTHR2", "201", "202"))
    _set("GCOTHER", user_flag=True)
    a = write_gpx(tmp_path, "a.gpx", make_variant_gpx("GCAAA01", "GCAAA02", "203", "204"))
    report = _run(db, [a], GpxImportOptions(clear_user_flags=True))
    assert report.flags_cleared == 0
    assert _flags()["GCOTHER"] is True


def test_service_reports_flag_only(db, tmp_path):
    _import(tmp_path)
    a = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    report = _run(db, [a], FLAG_ONLY)
    assert report.total("flag_only") == 2
    assert any("2 only flagged" in line for line in report.summary_lines())


def test_import_file_passes_the_options(db, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with get_session() as s:
        import_file(gpx, s, options=FLAG)
    assert _flags() == {"GC12345": True, "GC99999": True}


# ── Command line ────────────────────────────────────────────────────────────

@pytest.fixture
def nightly():
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    return manager.new_database("Nightly")


def _db_flags(db_path: Path) -> dict[str, bool]:
    conn = sqlite3.connect(db_path)
    try:
        return {code: bool(flag) for code, flag in
                conn.execute("SELECT gc_code, user_flag FROM caches")}
    finally:
        conn.close()


def test_cli_set_user_flag(capsys, tmp_path, nightly):
    from opensak import cli
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--set-user-flag", "--clear-user-flags", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["ok"]
    assert data["user_flags_cleared"] == 0 and data["flag_only"] == 0
    assert _db_flags(nightly.path) == {"GC12345": True, "GC99999": True}

    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--set-user-flag", "--user-flag-only-matched", "--clear-user-flags",
                     "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["user_flags_cleared"] == 2 and data["flag_only"] == 2
    assert data["files"][0]["flag_only"] == 2


@pytest.mark.parametrize("option", ["--user-flag-only-matched", "--clear-user-flags"])
def test_cli_sub_options_need_set_user_flag(capsys, tmp_path, option):
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    assert cli.main(["import", "gpx", str(gpx), "--db", "N", option]) == EXIT_USAGE
    assert "need --set-user-flag" in capsys.readouterr().err


# ── Lua: opensak.import_gpx() ───────────────────────────────────────────────

class _Host:
    def __init__(self):
        self.events: list[str] = []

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
        self.events.append(f"changed:{added}")

    def end_macro(self):
        pass


def _lua(source: str, folder: Path) -> list[str]:
    from opensak.macro import FolderPermission, MacroRuntime
    out: list[str] = []
    host: Any = _Host()   # only what import_gpx() uses of a MacroHost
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


def test_lua_set_user_flag_and_flag_only(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, set_user_flag = true }) '
               'print(r.created, r.flag_only, r.user_flags_cleared)', tmp_path)
    assert out == ["2\t0\t0"]
    assert _db_flags(active.path) == {"GC12345": True, "GC99999": True}
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, set_user_flag = true, '
               'user_flag_only_matched = true, clear_user_flags = true }) '
               'print(r.updated, r.flag_only, r.user_flags_cleared, r.files[1].flag_only)',
               tmp_path)
    assert out == ["0\t2\t2\t2"]


def test_lua_uses_the_options_of_a_saved_setting(active, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Flagged", GpxImportSettings(
        files=[str(gpx)], options=GpxImportOptions(set_user_flag=True),
    )).save(tmp_path / "import_settings")
    _lua('opensak.import_gpx("Flagged", { quiet = true })', tmp_path)
    assert _db_flags(active.path) == {"GC12345": True, "GC99999": True}


def test_lua_options_replace_the_setting_s(active, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Flagged", GpxImportSettings(
        files=[str(gpx)], options=GpxImportOptions(set_user_flag=True),
    )).save(tmp_path / "import_settings")
    _lua('opensak.import_gpx("Flagged", { quiet = true, set_user_flag = false })', tmp_path)
    assert _db_flags(active.path) == {"GC12345": False, "GC99999": False}


@pytest.mark.parametrize("options, message", [
    ("{ clear_user_flags = true }", "need set_user_flag = true"),
    ("{ user_flag_only_matched = true }", "need set_user_flag = true"),
    ('{ set_user_flag = "yes" }', "set_user_flag must be true or false"),
])
def test_lua_bad_options(active, tmp_path, options, message):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match=message):
        _lua(f'opensak.import_gpx("a.gpx", {options})', tmp_path)


# ── Dialog ──────────────────────────────────────────────────────────────────

@pytest.fixture
def dlg(qtbot, monkeypatch, tmp_path):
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


def test_dialog_sub_options_greyed_out_without_set_user_flag(dlg):
    assert not dlg._chk_set_user_flag.isChecked()
    assert not dlg._chk_flag_only_matched.isEnabled()
    assert not dlg._chk_clear_user_flags.isEnabled()
    dlg._chk_set_user_flag.setChecked(True)
    assert dlg._chk_flag_only_matched.isEnabled() and dlg._chk_clear_user_flags.isEnabled()


def test_dialog_options_round_trip(dlg):
    options = GpxImportOptions(set_user_flag=True, user_flag_only_matched=True,
                               clear_user_flags=False)
    dlg._apply_settings(GpxImportSettings(options=options))
    assert dlg._chk_flag_only_matched.isEnabled()
    assert dlg._collect_settings().options == options


def test_dialog_passes_the_options_to_the_worker(dlg, monkeypatch, tmp_path):
    from opensak.gui.dialogs import import_dialog as idlg
    created = {}

    class FakeWorker:
        def __init__(self, paths, target_db_path=None, options=None):
            created["options"] = options
            from opensak.utils.cancel import CancelFlag
            self.cancel = CancelFlag()
            for name in ("flags_cleared", "caches_deleted", "start_failed", "files_trashed", "file_started", "file_finished",
                         "file_error", "progress", "total", "finished"):
                setattr(self, name, type("S", (), {"connect": lambda self, f: None})())

        def deleteLater(self):
            pass

        def start(self):
            pass

    monkeypatch.setattr(idlg, "ImportWorker", FakeWorker)
    monkeypatch.setattr(GpxImportProfile, "save_last_used",
                        classmethod(lambda cls, settings, profiles_dir=None: None))
    dlg.add_files([write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)])
    dlg._chk_set_user_flag.setChecked(True)
    dlg._chk_clear_user_flags.setChecked(True)
    dlg._start_import()
    assert created["options"] == GpxImportOptions(set_user_flag=True, clear_user_flags=True)
    assert not dlg._options_group.isEnabled()


def test_dialog_logs_flag_only_and_cleared_flags(dlg):
    from opensak.importer import ImportResult
    from opensak.lang import tr
    dlg.add_files([Path("/a.gpx")])
    dlg._update_run()
    dlg._run_paths, dlg._run_rows = [Path("/a.gpx")], [0]
    dlg._on_flags_cleared(3)
    result = ImportResult()
    result.flag_only = 4
    dlg._on_file_finished(0, result)
    log = dlg._log.toPlainText()
    assert tr("import_user_flags_cleared", count=3) in log
    assert tr("import_flag_only") in log and "4" in log
    assert dlg._any_success
