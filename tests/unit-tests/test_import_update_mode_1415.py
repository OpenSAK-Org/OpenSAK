"""tests/unit-tests/test_import_update_mode_1415.py — issue #1415, step 4:
GSAK's "Database update options" for the GPX import.

- always: add new caches, update existing ones (what an import always did);
- newer: update an existing cache only when the file is newer than its last
  import (the file's <time>, else its modification time, against the
  cache's last_gpx_update);
- existing: update existing caches, add none;
- add: add new caches, update none.

Caches the mode leaves out keep their data and waypoints, and are counted
as "not updated" / "not added", not as "skipped" (which counts caches that
could not be imported). The waypoints of caches not added are dropped
without a "waypoints without cache" warning.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache, Waypoint
from opensak.importer import _gpx_file_time, import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    UPDATE_MODES, GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import (
    INLINE_WPT_SUFFIX, SAMPLE_GPX, SAMPLE_WPTS_GPX, make_gpx_with_inline_wpt, make_variant_gpx, make_zip,
    write_gpx,
)

# SAMPLE_GPX has <time>2026-03-10T07:22:19Z</time> and GC12345 + GC99999.
FILE_TIME = datetime(2026, 3, 10, 7, 22, 19, tzinfo=timezone.utc)


def _mode(mode: str, **kw) -> GpxImportOptions:
    return GpxImportOptions(update_mode=mode, **kw)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "mode1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str = SAMPLE_GPX, options=None, wpts: str | None = None,
            name: str = "pq.gpx"):
    gpx = write_gpx(tmp_path, name, content)
    wpts_path = write_gpx(tmp_path, "pq-wpts.gpx", wpts) if wpts else None
    with get_session() as s:
        return import_gpx(gpx, s, wpts_path=wpts_path, options=options)


def _codes() -> list[str]:
    with get_session() as s:
        return sorted(c.gc_code for c in s.query(Cache))


def _set(gc_code: str, **fields) -> None:
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code=gc_code).one()
        for key, value in fields.items():
            setattr(cache, key, value)
        s.commit()


def _get(gc_code: str, field: str):
    with get_session() as s:
        return getattr(s.query(Cache).filter_by(gc_code=gc_code).one(), field)


def _waypoints(gc_code: str) -> list[tuple[str, float | None]]:
    with get_session() as s:
        return sorted((w.prefix, w.latitude) for w in
                      s.query(Waypoint).join(Cache).filter(Cache.gc_code == gc_code))


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_is_always():
    assert GpxImportOptions().update_mode == "always"
    assert GpxImportSettings.from_dict({"files": []}).options.update_mode == "always"


@pytest.mark.parametrize("mode", UPDATE_MODES)
def test_round_trip(tmp_path, mode):
    settings = GpxImportSettings(options=_mode(mode))
    GpxImportProfile("M", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "M.json").settings == settings


@pytest.mark.parametrize("value", ["sometimes", 3, None])
def test_invalid_mode_falls_back_to_always(value):
    assert GpxImportOptions.from_dict({"update_mode": value}).update_mode == "always"


# ── always / add / existing ─────────────────────────────────────────────────

def test_always_adds_and_updates(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _set("GC12345", name="Mine")
    result = _import(tmp_path, options=_mode("always"))
    assert (result.created, result.updated, result.not_added, result.not_updated) == (1, 1, 0, 0)
    assert _get("GC12345", "name") != "Mine"


def test_add_only_leaves_existing_caches_alone(db, tmp_path):
    # GC12345 with its inline parking waypoint (PK12345) is in the database.
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER").replace("</gpx>", INLINE_WPT_SUFFIX))
    _set("GC12345", name="Mine")
    before = _waypoints("GC12345")
    assert before
    # The file moves that waypoint and has a new cache instead of GC99999.
    moved = make_gpx_with_inline_wpt().replace("GC99999", "GCNEW01").replace(
        'lat="55.6770"', 'lat="56.0000"')
    result = _import(tmp_path, moved, options=_mode("add"))
    assert (result.created, result.updated, result.not_updated) == (1, 0, 1)
    assert result.skipped == 0
    assert _get("GC12345", "name") == "Mine"
    assert _waypoints("GC12345") == before
    assert "GCNEW01" in _codes()


def test_existing_only_adds_nothing(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _set("GC12345", name="Mine")
    result = _import(tmp_path, options=_mode("existing"))
    assert (result.created, result.updated, result.not_added) == (0, 1, 1)
    assert _codes() == ["GC12345", "GCOTHER"]
    assert _get("GC12345", "name") != "Mine"


def test_existing_only_drops_waypoints_of_caches_not_added(db, tmp_path):
    # Companion waypoints of GC12345 (PK2345) and an inline one (PK12345):
    # the cache isn't added, so no "waypoints without cache" warning.
    result = _import(tmp_path, make_gpx_with_inline_wpt(), options=_mode("existing"),
                     wpts=SAMPLE_WPTS_GPX)
    assert result.not_added == 2 and result.created == 0
    assert result.warnings == []
    with get_session() as s:
        assert s.query(Waypoint).count() == 0


def test_add_only_with_set_user_flag_does_not_flag_existing_caches(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _import(tmp_path, options=_mode("add", set_user_flag=True))
    assert _get("GC12345", "user_flag") is False
    assert _get("GC99999", "user_flag") is True


def test_flag_only_matched_comes_first(db, tmp_path):
    # Existing caches only get the flag; the mode then decides about new ones.
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    result = _import(tmp_path, options=_mode("existing", set_user_flag=True,
                                              user_flag_only_matched=True))
    assert (result.flag_only, result.not_added, result.created) == (1, 1, 0)
    assert _get("GC12345", "user_flag") is True


def test_left_out_caches_are_not_looked_up(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    result = _import(tmp_path, options=_mode("add"))
    assert result.gc_codes == {"GC99999"}


# ── newer ───────────────────────────────────────────────────────────────────

def test_newer_updates_only_caches_imported_before_the_file(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _import(tmp_path, make_variant_gpx("GCOLD01", "GC99999", "601", "602"))
    _set("GC12345", name="Old", last_gpx_update=datetime(2026, 1, 1))
    _set("GC99999", name="New", last_gpx_update=datetime(2026, 6, 1))
    result = _import(tmp_path, options=_mode("newer"))
    assert (result.updated, result.not_updated) == (1, 1)
    assert _get("GC12345", "name") != "Old"
    assert _get("GC99999", "name") == "New"


def test_newer_adds_new_caches(db, tmp_path):
    result = _import(tmp_path, options=_mode("newer"))
    assert result.created == 2


def test_newer_uses_the_file_date_without_a_time_element(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _set("GC12345", last_gpx_update=datetime(2026, 1, 1))
    gpx = write_gpx(tmp_path, "notime.gpx", SAMPLE_GPX.replace(
        "<time>2026-03-10T07:22:19Z</time>\n", ""))
    old = datetime(2025, 12, 1, tzinfo=timezone.utc).timestamp()
    os.utime(gpx, (old, old))
    with get_session() as s:
        result = import_gpx(gpx, s, options=_mode("newer"))
    assert result.not_updated == 1   # the file (Dec 2025) is older than the import


def test_newer_in_a_zip(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    _set("GC12345", name="New", last_gpx_update=datetime(2026, 6, 1))
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": SAMPLE_GPX})
    with get_session() as s:
        result = import_zip(zip_path, s, options=_mode("newer"))
    assert (result.created, result.updated, result.not_updated) == (1, 0, 1)
    assert _get("GC12345", "name") == "New"


def test_add_only_in_a_zip(db, tmp_path):
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": SAMPLE_GPX})
    with get_session() as s:
        result = import_zip(zip_path, s, options=_mode("add"))
    assert (result.created, result.updated, result.not_updated) == (1, 0, 1)


def test_gpx_file_time_reads_gpx_1_0_and_1_1(tmp_path):
    assert _gpx_file_time(write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)) == FILE_TIME
    gpx11 = ('<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" '
             'version="1.1"><metadata><time>2026-05-01T10:00:00Z</time></metadata>'
             '<wpt lat="1" lon="1"><time>2001-01-01T00:00:00Z</time></wpt></gpx>')
    assert _gpx_file_time(write_gpx(tmp_path, "b.gpx", gpx11)) == datetime(
        2026, 5, 1, 10, tzinfo=timezone.utc)


def test_gpx_file_time_does_not_take_a_cache_time(tmp_path):
    # A <time> inside the first <wpt> is the cache's hidden date, not the file's.
    gpx = ('<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/0" version="1.0">'
           '<wpt lat="1" lon="1"><time>2001-01-01T00:00:00Z</time></wpt></gpx>')
    path = write_gpx(tmp_path, "c.gpx", gpx)
    mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    assert _gpx_file_time(path) == mtime


# ── Service, command line ───────────────────────────────────────────────────

def test_service_summary(db, tmp_path):
    from opensak.importer.gpx_import_service import run_gpx_import
    _import(tmp_path, make_variant_gpx("GC12345", "GCOTHER"))
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    report = run_gpx_import([gpx], db, options=_mode("existing"), geocode=False)
    assert report.ok
    assert any("1 not added, " in line for line in report.summary_lines())


def test_cli_update_mode(capsys, tmp_path):
    from opensak import cli
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--update-mode", "existing", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert (data["created"], data["not_added"], data["not_updated"]) == (0, 2, 0)
    assert data["files"][0]["not_added"] == 2


def test_cli_bad_update_mode(capsys):
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    assert cli.main(["import", "gpx", "a.gpx", "--db", "N", "--update-mode", "never"]) \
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


def test_lua_update_mode(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, update_mode = "existing" }) '
               'print(r.created, r.not_added, r.not_updated, r.files[1].not_added)', tmp_path)
    assert out == ["0\t2\t0\t2"]


def test_lua_takes_the_mode_of_a_saved_setting_and_the_table_replaces_it(active, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Existing", GpxImportSettings(files=[str(gpx)],
                                                  options=_mode("existing"))).save(
        tmp_path / "import_settings")
    out = _lua('local r = opensak.import_gpx("Existing", { quiet = true }) print(r.created)',
               tmp_path)
    assert out == ["0"]
    out = _lua('local r = opensak.import_gpx("Existing", { quiet = true, '
               'update_mode = "always" }) print(r.created)', tmp_path)
    assert out == ["2"]


def test_lua_bad_update_mode(active, tmp_path):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="update_mode must be one of"):
        _lua('opensak.import_gpx("a.gpx", { update_mode = "never" })', tmp_path)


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
    assert [dlg._mode_combo.itemData(i) for i in range(dlg._mode_combo.count())] \
        == list(UPDATE_MODES)
    assert dlg._collect_options().update_mode == "always"
    dlg._apply_settings(GpxImportSettings(options=_mode("newer")))
    assert dlg._collect_options().update_mode == "newer"


def test_dialog_logs_the_counts(dlg):
    from opensak.importer import ImportResult
    from opensak.lang import tr
    dlg._run_paths, dlg._run_rows = [Path("/a.gpx")], [0]
    dlg.add_files([Path("/a.gpx")])
    result = ImportResult()
    result.not_added, result.not_updated = 3, 4
    dlg._on_file_finished(0, result)
    log = dlg._log.toPlainText()
    assert f"{tr('import_not_added'):<20} 3" in log
    assert f"{tr('import_not_updated'):<20} 4" in log
