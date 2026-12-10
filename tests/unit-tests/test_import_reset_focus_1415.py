"""tests/unit-tests/test_import_reset_focus_1415.py — issue #1415, steps 13
and 14 in the GPX import dialog:

- "Reset to defaults" (GSAK's "Use defaults"): every option goes back to
  its default; the database and the file list stay.
- "Keep the selected cache" (GSAK's "Keep current cache focus", default
  off): after an import that changed the list, the main window selects
  the cache it showed before (the reload clears the selection).
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, write_gpx


# ── Settings ────────────────────────────────────────────────────────────────

def test_keep_focus_default_off_and_round_trip(tmp_path):
    assert GpxImportOptions().keep_focus is False
    assert GpxImportSettings.from_dict({"files": []}).options.keep_focus is False
    settings = GpxImportSettings(options=GpxImportOptions(keep_focus=True))
    GpxImportProfile("F", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "F.json").settings == settings


# ── Dialog ──────────────────────────────────────────────────────────────────

@pytest.fixture
def dlg(qtbot, monkeypatch):
    pytest.importorskip("pytestqt")
    from opensak.gui.dialogs.import_dialog import ImportDialog
    mgr = SimpleNamespace(active_path=Path("/active.db"), databases=[
        SimpleNamespace(name="Active", path=Path("/active.db")),
        SimpleNamespace(name="Other", path=Path("/other.db"))])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    d = ImportDialog()
    qtbot.addWidget(d)
    return d


NOT_DEFAULT = GpxImportOptions(
    set_user_flag=True, user_flag_only_matched=True, clear_user_flags=True,
    delete_files=True, location_fields=("county",), location_only_empty=False,
    update_mode="newer", locked_fields=("name", "hint"), found_status="always",
    additional_waypoints="exclude", show_summary=False, clear_database=True,
    post_macro="C:/macros/after.lua", decode_html=True, found_symbol="Found It",
    update_symbol=False, keep_focus=True,
)


def test_every_option_differs_from_the_default():
    # Keeps NOT_DEFAULT honest when options are added.
    defaults = GpxImportOptions().to_dict()
    assert all(NOT_DEFAULT.to_dict()[k] != v for k, v in defaults.items())


def test_reset_sets_every_option_back(dlg):
    dlg._apply_options(NOT_DEFAULT)
    assert dlg._collect_options() == NOT_DEFAULT
    dlg._reset_btn.click()
    assert dlg._collect_options() == GpxImportOptions()
    assert not dlg._chk_flag_only_matched.isEnabled()


def test_reset_keeps_database_and_files(dlg, tmp_path):
    gpx = write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    dlg._apply_settings(GpxImportSettings(database=str(Path("/other.db")), files=[str(gpx)],
                                          folders=[str(tmp_path)], options=NOT_DEFAULT))
    dlg._reset_btn.click()
    settings = dlg._collect_settings()
    assert (settings.database, settings.files, settings.folders) == (
        str(Path("/other.db")), [str(gpx)], [str(tmp_path)])


def test_keep_focus_check_box(dlg):
    assert not dlg._chk_keep_focus.isChecked()
    dlg._apply_options(GpxImportOptions(keep_focus=True))
    assert dlg._collect_options().keep_focus is True


@pytest.mark.parametrize("keep, success, expected", [
    (True, True, True), (True, False, False), (False, True, False),
])
def test_keep_focus_only_after_an_import_that_changed_something(dlg, keep, success, expected):
    dlg._run_options = GpxImportOptions(keep_focus=keep)
    dlg._any_success = success
    assert dlg.keep_focus is expected


def test_keep_focus_off_before_an_import(dlg):
    dlg._apply_options(GpxImportOptions(keep_focus=True))
    assert dlg.keep_focus is False


# ── Main window ─────────────────────────────────────────────────────────────

def _window(shown: str | None):
    selected: list[str] = []
    window = SimpleNamespace(
        _detail_panel=SimpleNamespace(_current_gc_code=shown),
        select_cache=selected.append,
    )
    return window, selected


def test_main_window_reselects_the_cache():
    from opensak.gui.mainwindow import MainWindow
    window, selected = _window("GC12345")
    code = MainWindow._focused_gc_code(window)
    MainWindow._restore_focus_after_import(window, SimpleNamespace(keep_focus=True), code)
    assert selected == ["GC12345"]


def test_main_window_leaves_the_selection_without_the_option():
    from opensak.gui.mainwindow import MainWindow
    window, selected = _window("GC12345")
    MainWindow._restore_focus_after_import(window, SimpleNamespace(keep_focus=False),
                                           "GC12345")
    assert selected == []


def test_main_window_nothing_shown_nothing_selected():
    from opensak.gui.mainwindow import MainWindow
    window, selected = _window(None)
    code = MainWindow._focused_gc_code(window)
    assert code is None
    MainWindow._restore_focus_after_import(window, SimpleNamespace(keep_focus=True), code)
    assert selected == []
