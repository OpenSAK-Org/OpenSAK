"""tests/unit-tests/test_import_waypoints_1415.py — issue #1415, step 7:
GSAK's "Additional waypoints" for the GPX import.

- child (default, what an import always did): the file's waypoints (inline
  or in the -wpts.gpx companion) replace the waypoints a cache got from
  earlier files; user waypoints stay (#1388);
- exclude: the file's waypoints are not imported; a cache already in the
  database keeps the waypoints it has, and no "waypoints without cache"
  warning is given (#648).

GSAK's third choice, as normal waypoints (own cache rows), waits for the
cache types of #684.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache, Waypoint
from opensak.importer import import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    WAYPOINT_MODES, GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import (
    SAMPLE_GPX, SAMPLE_WPTS_GPX, make_gpx_with_inline_wpt, make_zip, write_gpx,
)

MOVED_INLINE = make_gpx_with_inline_wpt().replace('lat="55.6770"', 'lat="56.0000"')


def _wpts(mode: str, **kw) -> GpxImportOptions:
    return GpxImportOptions(additional_waypoints=mode, **kw)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "wpts1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str = SAMPLE_GPX, options=None, wpts: str | None = None):
    gpx = write_gpx(tmp_path, "pq.gpx", content)
    wpts_path = write_gpx(tmp_path, "pq-wpts.gpx", wpts) if wpts else None
    with get_session() as s:
        return import_gpx(gpx, s, wpts_path=wpts_path, options=options)


def _waypoints(gc_code: str = "GC12345") -> list[tuple[str, bool, float | None]]:
    with get_session() as s:
        return sorted((w.prefix, w.created_by_user, w.latitude) for w in
                      s.query(Waypoint).join(Cache).filter(Cache.gc_code == gc_code))


def _count(gc_code: str = "GC12345") -> int:
    with get_session() as s:
        return s.query(Cache).filter_by(gc_code=gc_code).one().waypoint_count


def _add_user_wpt() -> None:
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GC12345").one()
        s.add(Waypoint(cache_id=cache.id, parent_gc_code="GC12345", prefix="P1",
                       wp_type="Parking Area", name="Mine", latitude=55.0,
                       longitude=12.57, created_by_user=True))
        s.commit()


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_is_child():
    assert GpxImportOptions().additional_waypoints == "child"
    assert not GpxImportOptions().exclude_waypoints
    assert GpxImportSettings.from_dict({"files": []}).options.additional_waypoints == "child"


@pytest.mark.parametrize("mode", WAYPOINT_MODES)
def test_round_trip(tmp_path, mode):
    settings = GpxImportSettings(options=_wpts(mode))
    GpxImportProfile("W", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "W.json").settings == settings


@pytest.mark.parametrize("value", ["normal", 2, None])
def test_invalid_mode_falls_back_to_child(value):
    assert GpxImportOptions.from_dict({"additional_waypoints": value}) \
        .additional_waypoints == "child"


# ── child (default) ─────────────────────────────────────────────────────────

def test_child_replaces_file_waypoints(db, tmp_path):
    _import(tmp_path, make_gpx_with_inline_wpt())
    _import(tmp_path, MOVED_INLINE, options=_wpts("child"))
    assert _waypoints() == [("PK", False, 56.0)]


# ── exclude ─────────────────────────────────────────────────────────────────

def test_exclude_imports_no_inline_waypoints(db, tmp_path):
    result = _import(tmp_path, make_gpx_with_inline_wpt(), options=_wpts("exclude"))
    assert result.created == 2
    assert (result.waypoints, result.skipped, result.warnings) == (0, 0, [])
    assert _waypoints() == []


def test_exclude_imports_no_companion_waypoints(db, tmp_path):
    result = _import(tmp_path, options=_wpts("exclude"), wpts=SAMPLE_WPTS_GPX)
    assert result.waypoints == 0
    assert _waypoints() == []


def test_exclude_keeps_stored_waypoints(db, tmp_path):
    _import(tmp_path, make_gpx_with_inline_wpt())
    _add_user_wpt()
    before = _waypoints()
    assert len(before) == 2
    result = _import(tmp_path, MOVED_INLINE, options=_wpts("exclude"))
    assert result.updated == 2
    assert _waypoints() == before
    assert _count() == 2


def test_exclude_keeps_waypoints_when_the_file_has_none(db, tmp_path):
    # Without the option, a file without waypoints removes the old file
    # waypoints (they were replaced by none).
    _import(tmp_path, make_gpx_with_inline_wpt())
    _import(tmp_path, options=_wpts("exclude"))
    assert _waypoints() == [("PK", False, 55.677)]
    _import(tmp_path)
    assert _waypoints() == []


def test_exclude_in_a_zip(db, tmp_path):
    _import(tmp_path, make_gpx_with_inline_wpt())
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": MOVED_INLINE,
                                            "pq-wpts.gpx": SAMPLE_WPTS_GPX})
    with get_session() as s:
        result = import_zip(zip_path, s, options=_wpts("exclude"))
    assert (result.updated, result.waypoints, result.warnings) == (2, 0, [])
    assert _waypoints() == [("PK", False, 55.677)]


def test_zip_child_still_links_companion(db, tmp_path):
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": SAMPLE_GPX,
                                            "pq-wpts.gpx": SAMPLE_WPTS_GPX})
    with get_session() as s:
        result = import_zip(zip_path, s, options=_wpts("child"))
    assert result.waypoints == 1


def test_exclude_with_locked_fields_still_updates_the_rest(db, tmp_path):
    _import(tmp_path, make_gpx_with_inline_wpt())
    _import(tmp_path, MOVED_INLINE.replace("Test Traditional</groundspeak:name>",
                                           "Renamed</groundspeak:name>"),
            options=_wpts("exclude", locked_fields=("county",)))
    with get_session() as s:
        assert s.query(Cache).filter_by(gc_code="GC12345").one().name == "Renamed"
    assert _waypoints() == [("PK", False, 55.677)]


# ── Service, command line ───────────────────────────────────────────────────

def test_service(db, tmp_path):
    from opensak.importer.gpx_import_service import run_gpx_import
    gpx = write_gpx(tmp_path, "a.gpx", make_gpx_with_inline_wpt())
    report = run_gpx_import([gpx], db, options=_wpts("exclude"), geocode=False)
    assert report.ok and report.total("waypoints") == 0


def test_cli_waypoints(capsys, tmp_path):
    from opensak import cli
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", make_gpx_with_inline_wpt())
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--waypoints", "exclude", "--location-fields", "none", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert (data["created"], data["waypoints"]) == (2, 0)


def test_cli_default_and_bad_waypoints():
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    assert cli.parse_args(["import", "gpx", "a.gpx", "--db", "N"]).waypoints == "child"
    assert cli.main(["import", "gpx", "a.gpx", "--db", "N", "--waypoints", "normal"]) \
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


def test_lua_additional_waypoints(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", make_gpx_with_inline_wpt())
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, '
               'additional_waypoints = "exclude" }) print(r.created, r.files[1].waypoints)',
               tmp_path)
    assert out == ["2\t0"]


def test_lua_takes_the_mode_of_a_saved_setting_and_the_table_replaces_it(active, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", make_gpx_with_inline_wpt())
    GpxImportProfile("NoWpts", GpxImportSettings(files=[str(gpx)],
                                                options=_wpts("exclude"))).save(
        tmp_path / "import_settings")
    out = _lua('local r = opensak.import_gpx("NoWpts", { quiet = true }) '
               'print(r.files[1].waypoints)', tmp_path)
    assert out == ["0"]
    out = _lua('local r = opensak.import_gpx("NoWpts", { quiet = true, '
               'additional_waypoints = "child" }) print(r.files[1].waypoints)', tmp_path)
    assert out == ["1"]


def test_lua_bad_additional_waypoints(active, tmp_path):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="additional_waypoints must be one of"):
        _lua('opensak.import_gpx("a.gpx", { additional_waypoints = "normal" })', tmp_path)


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
    assert [dlg._wpt_combo.itemData(i) for i in range(dlg._wpt_combo.count())] \
        == list(WAYPOINT_MODES)
    assert dlg._collect_options().additional_waypoints == "child"
    dlg._apply_settings(GpxImportSettings(options=_wpts("exclude")))
    assert dlg._collect_options().additional_waypoints == "exclude"
