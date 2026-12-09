"""tests/unit-tests/test_import_post_macro_1415.py — issue #1415, step 10:
GSAK's "Post load macro" for the GPX import.

The import dialog can name a Lua macro. After an import that went through
(something imported, not cancelled) into the open database, the dialog
remembers it (post_macro_to_run), and the main window runs it when the
dialog closes, as the macro toolbar does. Lua macros and the command line
don't run it.
"""

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from opensak.importer import ImportResult
from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings,
)


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_is_no_macro():
    assert GpxImportOptions().post_macro == ""
    assert GpxImportSettings.from_dict({"files": []}).options.post_macro == ""


def test_round_trip(tmp_path):
    settings = GpxImportSettings(options=GpxImportOptions(post_macro="C:/m/after.lua"))
    GpxImportProfile("M", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "M.json").settings == settings


@pytest.mark.parametrize("value", [None, 3, ["a.lua"]])
def test_invalid_value_is_no_macro(value):
    assert GpxImportOptions.from_dict({"post_macro": value}).post_macro == ""


def test_last_used_keeps_it(tmp_path):
    settings = GpxImportSettings(options=GpxImportOptions(post_macro="after.lua"))
    GpxImportProfile.save_last_used(settings, tmp_path)
    assert GpxImportProfile.load_last_used(tmp_path).options.post_macro == "after.lua"


# ── Dialog ──────────────────────────────────────────────────────────────────

ACTIVE = Path("/active.db").resolve()


@pytest.fixture
def macro(tmp_path) -> Path:
    path = tmp_path / "after.lua"
    path.write_text('print("done")', encoding="utf-8")
    return path


@pytest.fixture
def dlg(qtbot, monkeypatch):
    pytest.importorskip("pytestqt")
    from opensak.gui.dialogs.import_dialog import ImportDialog
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    mgr = SimpleNamespace(active_path=ACTIVE, databases=[
        SimpleNamespace(name="Active", path=ACTIVE)])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    d = ImportDialog()
    qtbot.addWidget(d)
    monkeypatch.setattr(d, "accept", lambda: None)
    return d


def _run(dlg, qtbot, post_macro: str, *, created: int = 2, cancelled: bool = False,
         target: Path | None = ACTIVE, show_summary: bool = True) -> None:
    dlg._run_paths, dlg._run_rows = [Path("/a.gpx")], [0]
    dlg.add_files([Path("/a.gpx")])
    dlg._run_options = GpxImportOptions(post_macro=post_macro, location_fields=(),
                                        show_summary=show_summary)
    dlg._target_db_path = target
    dlg._any_success = False
    dlg.post_macro_to_run = None
    cancel = threading.Event()
    if cancelled:
        cancel.set()
    dlg._import_cancel = cancel
    result = ImportResult()
    result.created = created
    dlg._on_file_finished(0, result)
    dlg._on_all_done()
    qtbot.wait(10)


def test_dialog_choose_and_clear(dlg, macro, monkeypatch):
    from opensak.gui.dialogs import import_dialog
    from opensak.lang import tr
    assert dlg._post_macro_label.text() == tr("import_lock_none")
    assert not dlg._post_macro_clear.isEnabled()
    monkeypatch.setattr(import_dialog.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(macro), "Lua (*.lua)")))
    dlg._choose_post_macro()
    assert dlg._collect_options().post_macro == str(macro)
    assert dlg._post_macro_label.text() == "after.lua"
    assert dlg._post_macro_clear.isEnabled()
    dlg._post_macro_clear.click()
    assert dlg._collect_options().post_macro == ""


def test_dialog_choose_cancelled_keeps_the_macro(dlg, macro, monkeypatch):
    from opensak.gui.dialogs import import_dialog
    dlg._set_post_macro(str(macro))
    monkeypatch.setattr(import_dialog.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: ("", "")))
    dlg._choose_post_macro()
    assert dlg._collect_options().post_macro == str(macro)


def test_dialog_applies_a_setting(dlg, macro):
    dlg._apply_settings(GpxImportSettings(options=GpxImportOptions(post_macro=str(macro))))
    assert dlg._collect_options().post_macro == str(macro)


def test_queued_after_an_import(dlg, qtbot, macro):
    from opensak.lang import tr
    _run(dlg, qtbot, str(macro))
    assert dlg.post_macro_to_run == macro
    assert tr("import_post_macro_queued", name="after.lua") in dlg._log.toPlainText()


def test_queued_into_the_active_database_by_default(dlg, qtbot, macro):
    _run(dlg, qtbot, str(macro), target=None)
    assert dlg.post_macro_to_run == macro


def test_not_queued_without_a_macro(dlg, qtbot):
    _run(dlg, qtbot, "")
    assert dlg.post_macro_to_run is None


def test_not_queued_when_nothing_was_imported(dlg, qtbot, macro):
    _run(dlg, qtbot, str(macro), created=0)
    assert dlg.post_macro_to_run is None


def test_not_queued_when_cancelled(dlg, qtbot, macro):
    _run(dlg, qtbot, str(macro), cancelled=True)
    assert dlg.post_macro_to_run is None


def test_not_queued_after_an_import_into_another_database(dlg, qtbot, macro, tmp_path):
    from opensak.lang import tr
    _run(dlg, qtbot, str(macro), target=tmp_path / "other.db")
    assert dlg.post_macro_to_run is None
    assert tr("import_post_macro_other_db", name="after.lua") in dlg._log.toPlainText()


def test_missing_macro_is_reported_and_keeps_the_dialog_open(dlg, qtbot, tmp_path, monkeypatch):
    from opensak.lang import tr
    closed: list = []
    monkeypatch.setattr(dlg, "accept", lambda: closed.append(1))
    missing = str(tmp_path / "gone.lua")
    _run(dlg, qtbot, missing, show_summary=False)
    assert dlg.post_macro_to_run is None
    assert tr("import_post_macro_missing", path=missing) in dlg._log.toPlainText()
    assert closed == []


def test_quiet_import_closes_and_queues(dlg, qtbot, macro, monkeypatch):
    closed: list = []
    monkeypatch.setattr(dlg, "accept", lambda: closed.append(1))
    _run(dlg, qtbot, str(macro), show_summary=False)
    assert dlg.post_macro_to_run == macro
    assert closed == [1]


def test_queued_after_the_location_lookup(dlg, qtbot, macro):
    dlg._run_options = GpxImportOptions(post_macro=str(macro))
    dlg._any_success = True
    dlg._import_cancel = threading.Event()
    dlg._target_db_path = ACTIVE
    dlg._on_geocode_done(SimpleNamespace(updated=1, skipped=0, errors=0, cancelled=False))
    assert dlg.post_macro_to_run == macro


def test_a_new_import_forgets_the_last_macro(dlg, qtbot, macro, monkeypatch):
    _run(dlg, qtbot, str(macro))
    assert dlg.post_macro_to_run is not None
    monkeypatch.setattr("opensak.gui.dialogs.import_dialog.ImportWorker",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")))
    monkeypatch.setattr("opensak.gui.dialogs.import_dialog.GpxImportProfile.save_last_used",
                        classmethod(lambda cls, s, d=None: None))
    dlg._selected_paths = [macro.parent]
    dlg._folders = {macro.parent}
    monkeypatch.setattr(dlg, "_update_run", lambda: setattr(dlg, "_run_paths", [Path("/a.gpx")]))
    with pytest.raises(RuntimeError):
        dlg._start_import()
    assert dlg.post_macro_to_run is None


# ── Main window ─────────────────────────────────────────────────────────────

def test_main_window_runs_the_queued_macro(macro):
    from opensak.gui.mainwindow import MainWindow
    ran: list = []
    window = SimpleNamespace(_run_macro_shortcut=lambda path: ran.append(path))
    MainWindow._run_post_import_macro(window, SimpleNamespace(post_macro_to_run=macro))
    MainWindow._run_post_import_macro(window, SimpleNamespace(post_macro_to_run=None))
    assert ran == [macro]


# ── Lua ─────────────────────────────────────────────────────────────────────

def test_lua_does_not_run_a_settings_macro(tmp_path, monkeypatch):
    import tempfile
    from typing import Any
    from opensak.db.manager import get_db_manager
    from opensak.macro import FolderPermission, MacroRuntime
    from opensak.utils import flags
    from tests.data import SAMPLE_GPX, write_gpx
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    get_db_manager().ensure_active_initialised()
    marker = tmp_path / "ran.txt"
    after = tmp_path / "after.lua"
    after.write_text(f'error("the post macro must not run: {marker.name}")', encoding="utf-8")
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    GpxImportProfile("WithMacro", GpxImportSettings(
        files=[str(gpx)], options=GpxImportOptions(post_macro=str(after)))).save(
        tmp_path / "import_settings")

    class Host:
        def database_name(self):
            return "Default"

        def clear_filter(self):
            pass

        def cache_count(self):
            return 0

        def caches_changed(self, codes, added):
            pass

        def approve_macro_write(self, macro, change=None, editing=False):
            from opensak.macro import WriteApproval
            return WriteApproval.SESSION

        def approve_folder(self, target, folder, write, macro=None):
            from opensak.macro.runtime import FolderApproval
            return FolderApproval.ONCE

        def end_macro(self):
            pass

    out: list[str] = []
    host: Any = Host()
    MacroRuntime(host, output=out.append,
                 folder_permissions=[FolderPermission(str(tmp_path), read=True, write=False)],
                 import_settings_dir=tmp_path / "import_settings").run(
        'local r = opensak.import_gpx("WithMacro", { quiet = true }) print(r.created)',
        chunk_name="m.lua", base_dir=tmp_path)
    assert out == ["2"]
