"""
tests/unit-tests/test_transfer_options_1499.py — what happens to caches that
are / aren't in the target database when moving or copying (#1499): the
engine (db/transfer.py), the saved settings, the dialog and the Lua options.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from opensak.db import companion, custom_fields
from opensak.db.database import dispose_engine, init_db, session_for
from opensak.db.db_settings import ensure_seeded
from opensak.db.manager import get_db_manager
from opensak.db.models import Cache, Log, UserNote, Waypoint
from opensak.db.transfer import (
    CustomFieldsDiffer, TransferOptions, TransferResult, count_existing, run_transfer,
)
from opensak.db.transfer_settings import TransferProfile, TransferSettings
from opensak.lang import load_language, tr
from opensak.utils import flags
from opensak.utils.utils import listing_code

DAY1, DAY2 = datetime(2024, 1, 1), datetime(2025, 1, 1)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    load_language("en")
    monkeypatch.setattr(flags, "companion_db", True)
    companion.reset()
    yield
    dispose_engine()
    companion.reset()


def _add(path: Path, code: str, name: str, imported=DAY1, logs=(), waypoints=(), **values):
    with session_for(path) as s:
        cache = Cache(gc_code=code, name=name, cache_type="Traditional Cache", latitude=47.0,
                      longitude=8.0, last_gpx_update=imported, log_count=len(logs),
                      waypoint_count=len(waypoints), **values)
        s.add(cache)
        s.flush()
        for log_id, date, text in logs:
            s.add(Log(cache_id=cache.id, log_id=log_id, log_type="Found it", finder="me",
                      log_date=date, text=text))
        for prefix, wp_name, wp_code in waypoints:
            s.add(Waypoint(cache_id=cache.id, prefix=prefix, wp_type="Parking Area",
                           name=wp_name, wp_code=wp_code, parent_gc_code=code))


def _caches(path: Path) -> dict[str, str]:
    with session_for(path) as s:
        return {c.gc_code: c.name for c in s.query(Cache)}


def _flags(path: Path) -> dict[str, bool]:
    with session_for(path) as s:
        return {c.gc_code: c.user_flag for c in s.query(Cache)}


@pytest.fixture
def dbs(tmp_path):
    """Source with GC1 and GC2, target with its own GC1."""
    source, target = tmp_path / "Source.db", tmp_path / "Target.db"
    for path in (source, target):
        init_db(db_path=path)
        dispose_engine(path)
        ensure_seeded(path, path.stem)
    _add(source, "GC1", "source", imported=DAY2)
    _add(source, "GC2", "source", imported=DAY2)
    _add(target, "GC1", "target")
    return source, target


def _run(dbs, codes=("GC1", "GC2"), copy_only=True, **options) -> TransferResult:
    source, target = dbs
    return run_transfer(list(codes), source, target, copy_only=copy_only,
                        options=TransferOptions(**options))


# ── Existing and missing caches ───────────────────────────────────────────────

@pytest.mark.parametrize("options, result, target", [
    ({}, TransferResult(added=1, replaced=1), {"GC1": "source", "GC2": "source"}),
    ({"if_exists": "newer"}, TransferResult(added=1, replaced=1),
     {"GC1": "source", "GC2": "source"}),
    ({"if_exists": "skip"}, TransferResult(added=1, skipped=1),
     {"GC1": "target", "GC2": "source"}),
    ({"if_exists": "flag"}, TransferResult(added=1, flagged=1),
     {"GC1": "target", "GC2": "source"}),
    ({"if_exists": "duplicate"}, TransferResult(added=1, duplicated=1),
     {"GC1": "target", "GC1-COPY1": "source", "GC2": "source"}),
    ({"if_missing": "skip"}, TransferResult(replaced=1, skipped=1), {"GC1": "source"}),
])
def test_result_and_target(dbs, options, result, target):
    assert _run(dbs, **options) == result
    assert _caches(dbs[1]) == target


@pytest.mark.parametrize("options, left", [
    ({}, set()),
    ({"if_exists": "skip"}, {"GC1"}),
    ({"if_exists": "flag"}, {"GC1"}),
    ({"if_exists": "duplicate"}, set()),
    ({"if_missing": "skip"}, {"GC2"}),
])
def test_move_keeps_what_was_not_written(dbs, options, left):
    _run(dbs, copy_only=False, **options)
    assert set(_caches(dbs[0])) == left


@pytest.mark.parametrize("options, flagged", [
    ({}, set()),
    ({"flag_existing": True}, {"GC1"}),
    ({"flag_new": True}, {"GC2"}),
    ({"if_exists": "flag"}, {"GC1"}),
    ({"if_exists": "skip", "flag_existing": True}, set()),
    ({"if_exists": "duplicate", "flag_existing": True}, {"GC1-COPY1"}),
])
def test_user_flag(dbs, options, flagged):
    _run(dbs, **options)
    assert {c for c, on in _flags(dbs[1]).items() if on} == flagged
    assert not any(_flags(dbs[0]).values())     # the source stays as it is


@pytest.mark.parametrize("options", [
    {"if_exists": "always"}, {"if_missing": "x"}, {"custom_fields": "x"},
])
def test_invalid_option(dbs, options):
    with pytest.raises(ValueError, match="must be one of"):
        _run(dbs, **options)


# ── Copies ────────────────────────────────────────────────────────────────────

def test_copies_are_numbered(dbs):
    for _ in range(3):
        _run(dbs, codes=["GC1"], if_exists="duplicate")
    assert set(_caches(dbs[1])) == {"GC1", "GC1-COPY1", "GC1-COPY2", "GC1-COPY3"}


def test_copy_of_a_copy_counts_on(dbs):
    source, target = dbs
    _add(source, "GC1-COPY1", "source copy")
    _add(target, "GC1-COPY1", "target copy")
    _run(dbs, codes=["GC1-COPY1"], if_exists="duplicate")
    assert _caches(target)["GC1-COPY2"] == "source copy"
    assert "GC1-COPY1-COPY1" not in _caches(target)


def test_new_code_is_not_one_the_transfer_needs(dbs):
    source, target = dbs
    _add(source, "GC1-COPY1", "source copy")
    _run(dbs, codes=["GC1", "GC1-COPY1"], if_exists="duplicate")
    assert _caches(target) == {
        "GC1": "target", "GC1-COPY1": "source copy", "GC1-COPY2": "source"}


def test_copy_takes_its_children_along(dbs):
    source, target = dbs
    _add(source, "GC3", "source", logs=[("77", DAY1, "TFTC")], waypoints=[("PK", "P", None)])
    _add(target, "GC3", "target", logs=[("77", DAY1, "TFTC")])
    _run(dbs, codes=["GC3"], if_exists="duplicate")
    with session_for(target) as s:
        copy = s.query(Cache).filter_by(gc_code="GC3-COPY1").one()
        # A log id is unique in a database, and the original has it.
        assert [(log.text, log.log_id) for log in copy.logs] == [("TFTC", None)]
        assert [wp.parent_gc_code for wp in copy.waypoints] == ["GC3-COPY1"]
        assert s.query(Log).filter_by(log_id="77").one().cache.gc_code == "GC3"


def test_listing_code():
    assert listing_code("GC1234-COPY12") == "GC1234"
    assert listing_code("GC1234") == "GC1234"


# ── Merging ───────────────────────────────────────────────────────────────────

def _merge_dbs(dbs):
    source, target = dbs
    _add(source, "GC3", "source",
         logs=[("1", DAY1, "both"), (None, DAY1, "no id"), ("-2", DAY1, "dummy")],
         waypoints=[("PK", "Parking", None), ("S1", "Stage", "S1GC3")])
    _add(target, "GC3", "target",
         logs=[("1", DAY1, "both, old text"), ("5", DAY1, "no id"), ("-2", DAY2, "other dummy"),
               ("9", DAY2, "only target")],
         waypoints=[("PK", "Parking", "PKGC3"), ("S1", "Renamed", "S1GC3"),
                    ("FN", "Final", None)])
    return target


def test_merge_keeps_what_only_the_target_has(dbs):
    target = _merge_dbs(dbs)
    _run(dbs, codes=["GC3"], merge_logs=True, merge_waypoints=True)
    with session_for(target) as s:
        cache = s.query(Cache).filter_by(gc_code="GC3").one()
        assert cache.name == "source"
        assert sorted((log.text, log.log_id) for log in cache.logs if log.log_id) == [
            ("both", "1"), ("dummy", "-2"), ("only target", "9")]
        assert sorted(log.text for log in cache.logs if not log.log_id) == [
            "no id", "other dummy"]
        assert sorted(wp.name for wp in cache.waypoints) == ["Final", "Parking", "Stage"]
        assert (cache.log_count, cache.waypoint_count) == (5, 3)
        assert cache.last_log_date == DAY2


def test_without_merge_the_target_is_replaced(dbs):
    target = _merge_dbs(dbs)
    _run(dbs, codes=["GC3"])
    with session_for(target) as s:
        cache = s.query(Cache).filter_by(gc_code="GC3").one()
        assert (len(cache.logs), len(cache.waypoints)) == (3, 2)


# ── Custom fields and other companion rows ────────────────────────────────────

def _fields(dbs):
    source, target = dbs
    custom_fields.define_field(source, "Shared", "string")
    custom_fields.define_field(source, "OnlySource", "string")
    custom_fields.write_values(source, [
        (c, {"Shared": "s", "OnlySource": "o"}) for c in ("GC1", "GC2")])
    custom_fields.define_field(target, "Shared", "string")
    custom_fields.write_values(target, [("GC1", {"Shared": "t"})])


def test_custom_fields_sync(dbs):
    _fields(dbs)
    _run(dbs)
    assert custom_fields.read_values(dbs[1], ["GC1"])["GC1"] == {"Shared": "s", "OnlySource": "o"}


def test_custom_fields_ignore(dbs):
    _fields(dbs)
    _run(dbs, custom_fields="ignore")
    assert custom_fields.read_values(dbs[1], ["GC1", "GC2"]) == {
        "GC1": {"Shared": "s"}, "GC2": {"Shared": "s"}}


def test_custom_fields_ignore_creates_no_companion(dbs):
    source, target = dbs
    custom_fields.define_field(source, "OnlySource", "string")
    custom_fields.write_values(source, [("GC1", {"OnlySource": "o"})])
    _run(dbs, custom_fields="ignore")
    assert not companion.exists(target)


def test_custom_fields_error_writes_nothing(dbs):
    _fields(dbs)
    with pytest.raises(CustomFieldsDiffer) as info:
        _run(dbs, copy_only=False, custom_fields="error")
    assert info.value.names == ["OnlySource"]
    assert _caches(dbs[1]) == {"GC1": "target"}
    assert set(_caches(dbs[0])) == {"GC1", "GC2"}


def test_custom_fields_error_with_another_type(dbs):
    source, target = dbs
    custom_fields.define_field(source, "Rank", "integer")
    custom_fields.define_field(target, "rank", "string")
    with pytest.raises(CustomFieldsDiffer, match="Rank"):
        _run(dbs, custom_fields="error")


def test_custom_fields_error_passes_when_they_match(dbs):
    source, target = dbs
    custom_fields.define_field(source, "Rank", "integer")
    custom_fields.define_field(target, "Rank", "integer")
    custom_fields.define_field(target, "Own", "string")
    assert _run(dbs, custom_fields="error").written == 2


def test_copy_has_its_own_companion_rows(dbs):
    import sqlite3
    source, target = dbs
    _fields(dbs)
    for path, text in ((source, "source"), (target, "target")):
        conn = sqlite3.connect(str(companion.companion_path(path)))
        # A row number of its own, which the copy can't take along.
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, gc_code TEXT, note TEXT)")
        conn.execute("INSERT INTO notes VALUES (1, 'GC1', ?)", (text,))
        conn.commit()
        conn.close()
    _run(dbs, codes=["GC1"], if_exists="duplicate")
    assert custom_fields.read_values(target, ["GC1", "GC1-COPY1"]) == {
        "GC1": {"Shared": "t", "OnlySource": ""},
        "GC1-COPY1": {"Shared": "s", "OnlySource": "o"}}
    conn = sqlite3.connect(str(companion.companion_path(target)))
    rows = conn.execute("SELECT gc_code, note FROM notes ORDER BY id").fetchall()
    conn.close()
    assert rows == [("GC1", "target"), ("GC1-COPY1", "source")]


# ── count_existing ────────────────────────────────────────────────────────────

def test_count_existing(dbs, tmp_path):
    assert count_existing(dbs[1], ["GC1", "GC2", "GC1"]) == 1
    assert count_existing(tmp_path / "missing.db", ["GC1"]) is None
    assert not (tmp_path / "missing.db").exists()


# ── Saved settings ────────────────────────────────────────────────────────────

def test_settings_roundtrip():
    settings = TransferSettings(if_exists="duplicate", if_missing="skip", merge_logs=True,
                                flag_new=True, custom_fields="error", open_target=True)
    assert TransferSettings.from_dict(settings.to_dict()) == settings


def test_invalid_settings_fall_back():
    assert TransferSettings.from_dict(
        {"if_exists": "x", "if_missing": None, "merge_logs": 1, "custom_fields": []}
    ) == TransferSettings()


# ── Dialog ────────────────────────────────────────────────────────────────────

@pytest.fixture
def managed():
    """Active database "Source" (GC1, GC2) and "Target" with its own GC1."""
    manager = get_db_manager()
    source = manager.new_database("Source")
    manager.switch_to(source)
    target = manager.new_database("Target")
    _add(source.path, "GC1", "source", imported=DAY2)
    _add(source.path, "GC2", "source", imported=DAY2)
    _add(target.path, "GC1", "target")
    return source, target


def _dialog(qtbot, target=None, copy_only=True):
    from opensak.gui.dialogs.move_caches_dialog import MoveCachesDialog
    dlg = MoveCachesDialog(None, None, [], ["GC1", "GC2"], copy_only=copy_only)
    qtbot.addWidget(dlg)
    if target is not None:
        dlg._db_combo.setCurrentIndex(
            next(i for i in range(dlg._db_combo.count())
                 if dlg._db_combo.itemData(i) == target.path))
    return dlg


def _choose(dlg, **settings):
    dlg._apply_settings(TransferSettings(**settings))


def _start(dlg, qtbot, monkeypatch, answer="Yes"):
    """Press Move/Copy; returns the question asked and the final message."""
    from PySide6.QtWidgets import QMessageBox
    asked, shown = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: (
        asked.append(a[2]), getattr(QMessageBox.StandardButton, answer))[1])
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append(a[2]))
    dlg._start_move()
    if answer == "Yes":
        qtbot.waitUntil(lambda: bool(shown), timeout=15000)
    return asked[0], (shown or [None])[0]


def test_dialog_defaults_to_replace(qtbot):
    dlg = _dialog(qtbot)
    assert dlg._collect_settings() == TransferSettings()


def test_dialog_enables_what_applies(qtbot):
    dlg = _dialog(qtbot)
    for if_exists, merge, flag in (
        ("replace", True, True), ("newer", True, True), ("skip", False, False),
        ("flag", False, False), ("duplicate", False, True),
    ):
        _choose(dlg, if_exists=if_exists)
        assert dlg._merge_logs.isEnabled() is merge
        assert dlg._merge_waypoints.isEnabled() is merge
        assert dlg._flag_existing.isEnabled() is flag
    _choose(dlg, if_missing="skip")
    assert not dlg._flag_new.isEnabled()


def test_dialog_says_what_happens_and_happened(qtbot, managed, monkeypatch):
    source, target = managed
    dlg = _dialog(qtbot, target, copy_only=False)
    _choose(dlg, if_exists="skip")
    moved = []
    dlg.caches_moved.connect(lambda: moved.append(True))
    asked, shown = _start(dlg, qtbot, monkeypatch)
    assert tr("transfer_confirm_existing", count=1, action=tr("transfer_exists_skip")) in asked
    assert tr("transfer_confirm_move_stay") in asked
    assert tr("transfer_result_added", count=1) in shown
    assert tr("transfer_result_skipped", count=1) in shown
    assert moved and dlg.open_target_path is None
    assert set(_caches(source.path)) == {"GC1"}
    # Remembered for the next time, in the Copy dialog too.
    assert _dialog(qtbot)._collect_settings().if_exists == "skip"


def test_dialog_no_changes_nothing(qtbot, managed, monkeypatch):
    _, target = managed
    dlg = _dialog(qtbot, target)
    _choose(dlg, if_exists="skip")
    _start(dlg, qtbot, monkeypatch, answer="No")
    assert _caches(target.path) == {"GC1": "target"}
    assert TransferProfile.load_last_used() == TransferSettings()


def test_dialog_opens_the_target(qtbot, managed, monkeypatch):
    _, target = managed
    dlg = _dialog(qtbot, target)
    _choose(dlg, open_target=True)
    moved = []
    dlg.caches_moved.connect(lambda: moved.append(True))
    _start(dlg, qtbot, monkeypatch)
    assert dlg.open_target_path == target.path
    assert not moved        # the main window opens the target instead


def test_dialog_translates_differing_fields(managed):
    from opensak.gui.dialogs.move_caches_dialog import _MoveWorker
    source, target = managed
    custom_fields.define_field(source.path, "Rank", "integer")
    worker = _MoveWorker(["GC1"], source.path, target.path, True,
                         TransferOptions(custom_fields="error"))
    errors: list[str] = []
    worker.error.connect(errors.append)
    worker.run()
    assert errors == [tr("transfer_custom_fields_differ", names="Rank")]


def test_main_window_opens_the_target(managed):
    """Without a main window: the two methods on a stand-in."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from opensak.gui.mainwindow import MainWindow
    _, target = managed
    window = SimpleNamespace(_switch_to_database=MagicMock(return_value=True),
                             _on_caches_moved=MagicMock())
    MainWindow._open_transfer_target(window, target.path)  # type: ignore[arg-type]
    assert window._switch_to_database.call_args.args[0].path == target.path
    window._on_caches_moved.assert_not_called()
    window._switch_to_database.return_value = False
    MainWindow._open_transfer_target(window, target.path)  # type: ignore[arg-type]
    window._on_caches_moved.assert_called_once()


# ── Lua ───────────────────────────────────────────────────────────────────────

def _lua(source: str) -> list[str]:
    from unittest.mock import MagicMock
    from opensak.macro import MacroRuntime, WriteApproval
    host = MagicMock()
    host.approve_macro_write.return_value = WriteApproval.SESSION
    out: list[str] = []
    MacroRuntime(host, output=out.append).run(source)
    return out


def test_lua_options(managed):
    _, target = managed
    assert _lua("""print(opensak.copy_caches("Target", {
        codes = {"GC1", "GC2"}, if_exists = "duplicate", flag_existing = true }))""") == ["2"]
    assert _flags(target.path) == {"GC1": False, "GC1-COPY1": True, "GC2": False}
    # Skipped and only flagged caches are not counted.
    assert _lua("""print(opensak.move_caches("Target", {
        codes = {"GC1", "GC2"}, if_exists = "flag" }))""") == ["0"]
    assert _flags(target.path) == {"GC1": True, "GC1-COPY1": True, "GC2": True}


@pytest.mark.parametrize("options, message", [
    ('if_missing = "never"', "if_missing must be one of add, skip"),
    ('custom_fields = true', "custom_fields must be one of"),
    ('merge_logs = "yes"', "merge_logs must be true or false"),
    ('merge = true', "unknown option"),
])
def test_lua_rejects_bad_options(managed, options, message):
    from opensak.macro import MacroError
    with pytest.raises(MacroError, match=message):
        _lua(f'opensak.copy_caches("Target", {{ codes = {{"GC1"}}, {options} }})')
    assert _caches(managed[1].path) == {"GC1": "target"}


def test_lua_custom_fields_error(managed):
    from opensak.macro import MacroError
    custom_fields.define_field(managed[0].path, "Rank", "integer")
    with pytest.raises(MacroError, match="custom fields of the databases differ: Rank"):
        _lua('opensak.copy_caches("Target", { codes = {"GC2"}, custom_fields = "error" })')
    assert _caches(managed[1].path) == {"GC1": "target"}
