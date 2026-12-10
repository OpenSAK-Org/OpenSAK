"""tests/unit-tests/test_import_delete_files_520.py — issue #520 (step 2 of
#1415): "Delete files when finished" for the GPX import.

The files imported without errors, with the waypoints file imported with
them, go to the trash (recycle bin) when the import is finished: never a
permanent delete, and a file that can't go to the trash is kept with a
warning. A failed, cancelled or warnings-only file stays, and so does a
waypoints file a failed file used. Folders are never moved. A cancelled
import moves nothing. Lua macros only do it when their own options ask,
never because a saved setting says so.

send2trash is replaced by a fake that moves the files into a folder of the
test, so no test touches the real trash.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from opensak.importer import ImportResult
from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings, files_to_trash, move_to_trash,
)
from tests.data import SAMPLE_GPX, SAMPLE_WPTS_GPX, make_variant_gpx, write_gpx

DELETE = GpxImportOptions(delete_files=True)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def trash(monkeypatch, tmp_path) -> Path:
    """The fake trash: send2trash moves the files here."""
    import send2trash
    folder = tmp_path / "_trash"
    folder.mkdir()

    def fake(path):
        p = Path(path)
        if p.name.startswith("locked"):
            raise OSError("in use by another program")
        p.rename(folder / p.name)

    monkeypatch.setattr(send2trash, "send2trash", fake)
    return folder


def _result(created=1, updated=0, errors=(), warnings=(), waypoints=0, cancelled=False):
    r = ImportResult()
    r.created, r.updated, r.waypoints = created, updated, waypoints
    r.errors, r.warnings = list(errors), list(warnings)
    r.cancelled = cancelled
    return r


def _names(paths) -> list[str]:
    return sorted(Path(p).name for p in paths)


# ── Which files go ──────────────────────────────────────────────────────────

def test_a_good_file_goes_with_its_waypoints_file(tmp_path):
    gpx = write_gpx(tmp_path, "pq.gpx", SAMPLE_GPX)
    write_gpx(tmp_path, "pq-wpts.gpx", SAMPLE_WPTS_GPX)
    assert _names(files_to_trash([(gpx, _result())])) == ["pq-wpts.gpx", "pq.gpx"]


@pytest.mark.parametrize("result", [
    None,                                        # the file failed
    _result(errors=["GC1: bad"]),                # caches failed
    _result(cancelled=True),                     # cancelled in the file
    _result(created=0, warnings=["no caches"]),  # #648: nothing but warnings
])
def test_a_file_that_did_not_go_well_stays(tmp_path, result):
    gpx = write_gpx(tmp_path, "pq.gpx", SAMPLE_GPX)
    assert files_to_trash([(gpx, result)]) == []


def test_warnings_with_caches_imported_still_go(tmp_path):
    gpx = write_gpx(tmp_path, "pq.gpx", SAMPLE_GPX)
    assert files_to_trash([(gpx, _result(warnings=["unknown custom field"]))]) == [gpx]


def test_a_waypoints_file_a_failed_file_used_stays(tmp_path):
    a = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    b = write_gpx(tmp_path, "b.gpx", make_variant_gpx("GCB0001", "GCB0002"))
    write_gpx(tmp_path, "wpts.gpx", SAMPLE_WPTS_GPX)
    assert files_to_trash([(a, _result()), (b, None)]) == [a]


def test_zip_files_go(tmp_path):
    z = tmp_path / "pq.zip"
    z.write_bytes(b"PK")
    assert files_to_trash([(z, _result())]) == [z]


# ── Moving to the trash ─────────────────────────────────────────────────────

def test_move_to_trash_keeps_a_file_that_cannot_go(tmp_path, trash):
    good = write_gpx(tmp_path, "good.gpx", SAMPLE_GPX)
    locked = write_gpx(tmp_path, "locked.gpx", SAMPLE_GPX)
    moved, errors = move_to_trash([good, locked, tmp_path / "gone.gpx"])
    assert moved == [good]
    assert errors == ["locked.gpx: in use by another program"]
    assert locked.exists() and not good.exists()
    assert (trash / "good.gpx").exists()


def test_without_send2trash_nothing_is_deleted(tmp_path, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_send2trash(name, *args, **kwargs):
        if name == "send2trash":
            raise ImportError("No module named 'send2trash'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_send2trash)
    gpx = write_gpx(tmp_path, "pq.gpx", SAMPLE_GPX)
    moved, errors = move_to_trash([gpx])
    assert moved == [] and gpx.exists()
    assert errors and errors[0].startswith("pq.gpx: ")


# ── Settings ────────────────────────────────────────────────────────────────

def test_delete_files_is_saved_with_the_settings(tmp_path):
    settings = GpxImportSettings(files=["a.gpx"], options=DELETE)
    GpxImportProfile("Tidy", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "Tidy.json").settings.options.delete_files


def test_old_settings_do_not_delete():
    assert not GpxImportSettings.from_dict({"files": ["a.gpx"]}).options.delete_files


# ── Service (dialog-less import, command line) ──────────────────────────────

@pytest.fixture
def db(tmp_path) -> Path:
    from opensak.db.database import init_db
    path = tmp_path / "trash520.db"
    init_db(db_path=path)
    return path


def _run(db: Path, files: list[Path], options=DELETE, cancel_after: int | None = None):
    from opensak.importer.gpx_import_service import run_gpx_import
    calls = {"n": 0}

    def cancel() -> bool:
        calls["n"] += 1
        return cancel_after is not None and calls["n"] > cancel_after

    return run_gpx_import(files, db, options=options, geocode=False, cancel_cb=cancel)


def test_service_moves_good_files_and_keeps_bad_ones(db, tmp_path, trash):
    folder = tmp_path / "pq"
    folder.mkdir()
    good = write_gpx(folder, "a.gpx", SAMPLE_GPX)
    write_gpx(folder, "a-wpts.gpx", SAMPLE_WPTS_GPX)
    bad = folder / "b.zip"
    bad.write_bytes(b"not a zip")
    report = _run(db, [good, bad])
    assert _names(report.trashed) == ["a-wpts.gpx", "a.gpx"]
    assert bad.exists() and folder.is_dir()
    assert _names(trash.iterdir()) == ["a-wpts.gpx", "a.gpx"]
    assert "  Moved 2 files to the trash" in report.summary_lines()


def test_service_without_the_option_keeps_everything(db, tmp_path, trash):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    report = _run(db, [gpx], options=GpxImportOptions())
    assert report.trashed == [] and gpx.exists()


def test_service_cancelled_moves_nothing(db, tmp_path, trash):
    a = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    b = write_gpx(tmp_path, "b.gpx", make_variant_gpx("GCB0001", "GCB0002", "301", "302"))
    report = _run(db, [a, b], cancel_after=1)
    assert report.cancelled
    assert report.trashed == [] and a.exists() and b.exists()


def test_service_reports_a_kept_file(db, tmp_path, trash):
    locked = write_gpx(tmp_path, "locked.gpx", SAMPLE_GPX)
    report = _run(db, [locked])
    assert report.ok   # the import itself went well
    assert locked.exists()
    assert report.trash_errors == ["locked.gpx: in use by another program"]
    assert ("  Not moved to the trash (kept): locked.gpx: in use by another program"
            in report.summary_lines())


# ── Command line ────────────────────────────────────────────────────────────

@pytest.fixture
def nightly():
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    return manager.new_database("Nightly")


def test_cli_delete_imported(capsys, tmp_path, nightly, trash):
    from opensak import cli
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--delete-imported", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0
    assert data["trashed"] == [str(gpx)] and data["trash_errors"] == []
    assert not gpx.exists()


def test_cli_delete_and_move_exclude_each_other(capsys, tmp_path):
    from opensak import cli
    from opensak.utils.run_macro import EXIT_USAGE
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    assert cli.main(["import", "gpx", str(gpx), "--db", "N", "--delete-imported",
                     "--move-imported-to", str(tmp_path / "done")]) == EXIT_USAGE
    assert "not allowed with argument" in capsys.readouterr().err
    assert gpx.exists()


# ── Lua: opensak.import_gpx() ───────────────────────────────────────────────

class _Host:
    def __init__(self, folder_answer="once"):
        self.folder_answer = folder_answer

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
        return FolderApproval.DENY if write and self.folder_answer == "deny" \
            else FolderApproval.ONCE

    def caches_changed(self, codes, added):
        pass

    def end_macro(self):
        pass


def _lua(source: str, folder: Path, folder_answer: str = "once") -> list[str]:
    from opensak.macro import FolderPermission, MacroRuntime
    out: list[str] = []
    host: Any = _Host(folder_answer)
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


def test_lua_delete_files(active, tmp_path, trash):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, delete_files = true }) '
               'print(#r.trashed, #r.trash_errors)', tmp_path)
    assert out == ["1\t0"]
    assert not gpx.exists()


def test_lua_delete_files_needs_write_permission(active, tmp_path, trash):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    out = _lua('local r = opensak.import_gpx("a.gpx", { quiet = true, delete_files = true }) '
               'print(#r.trashed, #r.trash_errors)', tmp_path, folder_answer="deny")
    assert out == ["0\t1"]
    assert gpx.exists()


def test_lua_never_deletes_because_of_a_saved_setting(active, tmp_path, trash):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Tidy", GpxImportSettings(files=[str(gpx)], options=DELETE)).save(
        tmp_path / "import_settings")
    out = _lua('local r = opensak.import_gpx("Tidy", { quiet = true }) '
               'print(r.created, #r.trashed)', tmp_path)
    assert out == ["2\t0"]
    assert gpx.exists()


def test_lua_delete_files_must_be_a_boolean(active, tmp_path):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="delete_files must be true or false"):
        _lua('opensak.import_gpx("a.gpx", { delete_files = 1 })', tmp_path)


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
    saved: list = []
    monkeypatch.setattr(GpxImportProfile, "save_last_used",
                        classmethod(lambda cls, settings, profiles_dir=None: saved.append(settings)))
    d = ImportDialog()
    d.saved_last_used = saved
    qtbot.addWidget(d)
    return d


def test_dialog_option_round_trip(dlg):
    assert not dlg._chk_delete_files.isChecked()
    dlg._apply_settings(GpxImportSettings(options=DELETE))
    assert dlg._chk_delete_files.isChecked()
    assert dlg._collect_settings().options.delete_files


def test_dialog_takes_trashed_files_off_the_list(dlg, tmp_path):
    from opensak.lang import tr
    a = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    b = write_gpx(tmp_path, "b.gpx", make_variant_gpx("GCB0001", "GCB0002"))
    folder = tmp_path / "pq"
    folder.mkdir()
    dlg.add_files([a, b])
    dlg.add_folders([folder])
    dlg._on_files_trashed([a, folder], ["b.gpx: in use"])
    # A folder entry stays even if a path equal to it is reported.
    assert dlg._selected_paths == [b, folder]
    assert dlg._file_list.count() == 2
    log = dlg._log.toPlainText()
    assert tr("import_files_trashed", count=2) in log
    assert tr("import_trash_failed", error="b.gpx: in use") in log
    assert dlg.saved_last_used[-1].files == [str(b)]
    assert not dlg._import_btn.isEnabled()   # still running until _on_all_done


def test_worker_moves_the_good_files_after_the_run(monkeypatch, tmp_path, trash):
    import contextlib
    from unittest.mock import MagicMock
    from opensak.gui.dialogs.import_dialog import ImportWorker
    from types import SimpleNamespace

    @contextlib.contextmanager
    def fake_session():
        yield MagicMock()

    monkeypatch.setattr("opensak.db.manager.get_db_manager",
                        lambda: SimpleNamespace(active_path=Path("/active.db")))
    monkeypatch.setattr("opensak.db.database.get_session", fake_session)
    monkeypatch.setattr("opensak.db.database.optimize_database", lambda p: None)
    good = write_gpx(tmp_path, "good.gpx", SAMPLE_GPX)
    bad = write_gpx(tmp_path, "bad.gpx", SAMPLE_GPX)

    def fake_import(p, s, wpts_path=None, progress_cb=None, should_cancel=None, options=None):
        return _result(errors=["GC1: bad"] if p.name == "bad.gpx" else [])

    monkeypatch.setattr("opensak.importer.import_gpx", fake_import)
    w = ImportWorker([good, bad], options=DELETE)
    got: list = []
    w.files_trashed.connect(lambda moved, errors: got.append((moved, errors)))
    w.run()
    assert got == [([good], [])]
    assert bad.exists() and not good.exists()


def test_worker_cancelled_moves_nothing(monkeypatch, tmp_path, trash):
    import contextlib
    from unittest.mock import MagicMock
    from opensak.gui.dialogs.import_dialog import ImportWorker
    from types import SimpleNamespace

    @contextlib.contextmanager
    def fake_session():
        yield MagicMock()

    monkeypatch.setattr("opensak.db.manager.get_db_manager",
                        lambda: SimpleNamespace(active_path=Path("/active.db")))
    monkeypatch.setattr("opensak.db.database.get_session", fake_session)
    monkeypatch.setattr("opensak.db.database.optimize_database", lambda p: None)
    good = write_gpx(tmp_path, "good.gpx", SAMPLE_GPX)
    w = ImportWorker([good], options=DELETE)

    def fake_import(p, s, wpts_path=None, progress_cb=None, should_cancel=None, options=None):
        w.cancel.set()
        return _result()

    monkeypatch.setattr("opensak.importer.import_gpx", fake_import)
    got: list = []
    w.files_trashed.connect(lambda moved, errors: got.append(moved))
    w.run()
    assert got == [] and good.exists()
