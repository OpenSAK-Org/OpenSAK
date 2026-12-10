"""tests/unit-tests/test_import_show_summary_1415.py — issue #1415, step 8:
GSAK's "Show summary" for the GPX import.

The summary is the result log of the import dialog. With the option off,
the dialog closes by itself after an import without errors, warnings,
failed files or cancel (the main window's status bar shows the result);
otherwise it stays open. A Lua macro running a setting with the option off
prints no summary, unless its options table sets `quiet`.
"""

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from opensak.importer import ImportResult
from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, write_gpx


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_shows_the_summary():
    assert GpxImportOptions().show_summary is True
    assert GpxImportSettings.from_dict({"files": []}).options.show_summary is True


@pytest.mark.parametrize("value", [True, False])
def test_round_trip(tmp_path, value):
    settings = GpxImportSettings(options=GpxImportOptions(show_summary=value))
    GpxImportProfile("S", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "S.json").settings == settings


@pytest.mark.parametrize("value", ["no", 0, None])
def test_invalid_value_shows_the_summary(value):
    assert GpxImportOptions.from_dict({"show_summary": value}).show_summary is True


# ── Dialog ──────────────────────────────────────────────────────────────────

@pytest.fixture
def dlg(qtbot, monkeypatch):
    pytest.importorskip("pytestqt")
    from opensak.gui.dialogs.import_dialog import ImportDialog
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    mgr = SimpleNamespace(active_path=Path("/active.db"), databases=[
        SimpleNamespace(name="Active", path=Path("/active.db"))])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    d = ImportDialog()
    qtbot.addWidget(d)
    d.accepted_calls = 0

    def accept():
        d.accepted_calls += 1
    monkeypatch.setattr(d, "accept", accept)
    return d


def _run(dlg, qtbot, show_summary: bool, result: ImportResult | None = None,
         cancelled: bool = False, file_error: bool = False) -> None:
    """One file imported in *dlg* the way the worker reports it."""
    dlg._run_paths, dlg._run_rows = [Path("/a.gpx")], [0]
    dlg.add_files([Path("/a.gpx")])
    dlg._run_options = GpxImportOptions(show_summary=show_summary, location_fields=())
    dlg._had_problems = False
    cancel = threading.Event()
    if cancelled:
        cancel.set()
    dlg._import_cancel = cancel
    if file_error:
        dlg._on_file_error(0, "boom")
    else:
        if result is None:
            result = ImportResult()
            result.created = 2
        dlg._on_file_finished(0, result)
    dlg._on_all_done()
    qtbot.wait(20)


def test_dialog_checkbox(dlg):
    assert dlg._collect_options().show_summary is True
    dlg._apply_settings(GpxImportSettings(options=GpxImportOptions(show_summary=False)))
    assert dlg._collect_options().show_summary is False


def test_dialog_stays_open_with_the_summary(dlg, qtbot):
    _run(dlg, qtbot, show_summary=True)
    assert dlg.accepted_calls == 0


def test_dialog_closes_without_the_summary(dlg, qtbot):
    _run(dlg, qtbot, show_summary=False)
    assert dlg.accepted_calls == 1


def test_dialog_stays_open_with_warnings(dlg, qtbot):
    result = ImportResult()
    result.created = 1
    result.warnings.append("3 waypoints without cache")
    _run(dlg, qtbot, show_summary=False, result=result)
    assert dlg.accepted_calls == 0


def test_dialog_stays_open_with_errors(dlg, qtbot):
    result = ImportResult()
    result.created = 1
    result.errors.append("GC1: bad")
    _run(dlg, qtbot, show_summary=False, result=result)
    assert dlg.accepted_calls == 0


def test_dialog_stays_open_when_a_file_failed(dlg, qtbot):
    _run(dlg, qtbot, show_summary=False, file_error=True)
    assert dlg.accepted_calls == 0


def test_dialog_stays_open_when_cancelled(dlg, qtbot):
    _run(dlg, qtbot, show_summary=False, cancelled=True)
    assert dlg.accepted_calls == 0


def test_dialog_stays_open_when_files_could_not_go_to_the_trash(dlg, qtbot):
    dlg._run_paths, dlg._run_rows = [Path("/a.gpx")], [0]
    dlg.add_files([Path("/a.gpx")])
    dlg._run_options = GpxImportOptions(show_summary=False, location_fields=())
    dlg._import_cancel = threading.Event()
    result = ImportResult()
    result.created = 1
    dlg._on_file_finished(0, result)
    dlg._on_files_trashed([], ["a.gpx: access denied"])
    dlg._on_all_done()
    qtbot.wait(20)
    assert dlg.accepted_calls == 0


@pytest.mark.parametrize("errors, cancelled, closes", [
    (0, False, True), (1, False, False), (0, True, False),
])
def test_dialog_after_the_location_lookup(dlg, qtbot, errors, cancelled, closes):
    dlg._run_options = GpxImportOptions(show_summary=False)
    dlg._had_problems = False
    dlg._on_geocode_done(SimpleNamespace(updated=1, skipped=0, errors=errors,
                                         cancelled=cancelled))
    qtbot.wait(20)
    assert dlg.accepted_calls == (1 if closes else 0)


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
def active(monkeypatch, tmp_path):
    import tempfile
    from opensak.db.manager import get_db_manager
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    manager = get_db_manager()
    manager.ensure_active_initialised()
    return manager.active


def _setting(tmp_path, show_summary: bool) -> None:
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("Nightly", GpxImportSettings(
        files=[str(gpx)], options=GpxImportOptions(show_summary=show_summary))).save(
        tmp_path / "import_settings")


def test_lua_prints_the_summary_by_default(active, tmp_path):
    _setting(tmp_path, True)
    assert _lua('opensak.import_gpx("Nightly")', tmp_path)


def test_lua_setting_without_the_summary_is_quiet(active, tmp_path):
    _setting(tmp_path, False)
    assert _lua('opensak.import_gpx("Nightly")', tmp_path) == []


def test_lua_quiet_false_replaces_the_setting(active, tmp_path):
    _setting(tmp_path, False)
    assert _lua('opensak.import_gpx("Nightly", { quiet = false })', tmp_path)


def test_lua_file_import_prints_the_summary(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    assert _lua('opensak.import_gpx("a.gpx")', tmp_path)
