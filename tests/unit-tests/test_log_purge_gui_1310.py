"""
tests/unit-tests/test_log_purge_gui_1310.py — Log cleanup (#1310): the Purge
logs… dialog, its button in the Maintenance dialog, the cleanup suggestion
and opensak.purge_logs().
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QDate

from opensak.db import log_purge
from opensak.db.database import dispose_engine, get_session, init_db
from opensak.db.models import Cache, Log
from opensak.gui import log_purge_suggestion as lps
from opensak.gui.dialogs import database_log_purge_dialog as dlp
from opensak.gui.dialogs import database_maintenance_dialog as dmd
from opensak.lang import load_language, tr
from opensak.utils import flags

ME = ("4711", "Me")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    load_language("en")
    monkeypatch.setattr(flags, "companion_db", False)
    monkeypatch.setattr(dlp, "account", lambda: ME)
    yield
    dispose_engine()


def _database(path: Path) -> Path:
    """GC1 and GC2 with six logs each: my find and five by others."""
    path.parent.mkdir(parents=True, exist_ok=True)
    init_db(db_path=path)
    with get_session() as s:
        for code in ("GC1", "GC2"):
            cache = Cache(gc_code=code, name=code, cache_type="Traditional Cache",
                          latitude=47.0, longitude=8.0)
            s.add(cache)
            s.flush()
            s.add(Log(cache_id=cache.id, log_id=f"{code}me", log_type="Found it",
                      finder="Me", finder_id="4711", log_date=_dt(1)))
            for n in range(2, 7):
                s.add(Log(cache_id=cache.id, log_id=f"{code}{n}", log_type="Found it",
                          finder=f"F{n}", finder_id=str(n), log_date=_dt(n)))
    dispose_engine(path)
    return path


def _dt(day: int):
    from datetime import datetime
    return datetime(2020, 1, day, 12)


def _log_count(path: Path, code: str) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(
            "SELECT count(*) FROM logs JOIN caches ON caches.id = logs.cache_id "
            "WHERE gc_code = ?", (code,)).fetchone()[0]
    finally:
        conn.close()


def _dialog(qtbot, db: Path, filter_codes=None) -> dlp.DatabaseLogPurgeDialog:
    dlg = dlp.DatabaseLogPurgeDialog(SimpleNamespace(name=db.stem, path=db),
                                     filter_codes=filter_codes)
    qtbot.addWidget(dlg)
    return dlg


def _preview(qtbot, dlg: dlp.DatabaseLogPurgeDialog) -> log_purge.PurgePlan:
    dlg.preview()
    qtbot.waitUntil(lambda: not dlg.is_running() and dlg.preview_plan is not None,
                    timeout=10000)
    assert dlg.preview_plan is not None
    return dlg.preview_plan


# ── Dialog ────────────────────────────────────────────────────────────────────

class TestDialog:
    def test_rules_from_the_options(self, qtbot, tmp_path):
        dlg = _dialog(qtbot, _database(tmp_path / "a.db"))
        assert dlg.rules() == log_purge.PurgeRules(keep_newest=5, keep_owner=True)
        dlg._rb_older.setChecked(True)
        dlg._older.setDate(QDate(2019, 5, 6))
        dlg._keep_coords.setChecked(True)
        dlg._before.setCurrentIndex(dlg._before.findData(dlp.BEFORE_FOUND))
        dlg._before_count.setValue(2)
        assert dlg.rules() == log_purge.PurgeRules(
            older_than=date(2019, 5, 6), keep_coords=True, keep_owner=True,
            before_find_found=2)
        dlg._before.setCurrentIndex(dlg._before.findData(dlp.BEFORE_ALL))
        assert dlg.rules().before_find_all and not dlg.rules().before_find_found

    def test_preview_then_purge(self, qtbot, tmp_path):
        db = _database(tmp_path / "a.db")
        dlg = _dialog(qtbot, db)
        assert not dlg._btn_purge.isEnabled()
        dlg._newest.setValue(2)
        plan = _preview(qtbot, dlg)
        # Per cache: the two newest and my own log stay, three go.
        assert (plan.delete_count, plan.logs, plan.affected_caches) == (6, 12, 2)
        assert _log_count(db, "GC1") == 6                     # preview is read only
        assert dlg._btn_purge.isEnabled()
        assert "6 of 12" in dlg._summary.text()
        dlg._backup.setChecked(False)
        with qtbot.waitSignal(dlg.purged, timeout=10000):
            dlg.purge_now()
        qtbot.waitUntil(lambda: not dlg.is_running(), timeout=10000)
        assert _log_count(db, "GC1") == 3 and _log_count(db, "GC2") == 3
        assert tr("purge_done", count="6", caches="2") in dlg._results.toPlainText()
        assert not dlg._btn_purge.isEnabled()

    def test_changing_an_option_needs_a_new_preview(self, qtbot, tmp_path):
        dlg = _dialog(qtbot, _database(tmp_path / "a.db"))
        dlg._newest.setValue(2)
        _preview(qtbot, dlg)
        assert dlg._btn_purge.isEnabled()
        dlg._keep_coords.setChecked(True)
        assert dlg.preview_plan is None and not dlg._btn_purge.isEnabled()

    def test_nothing_to_delete(self, qtbot, tmp_path):
        dlg = _dialog(qtbot, _database(tmp_path / "a.db"))
        dlg._newest.setValue(10)
        plan = _preview(qtbot, dlg)
        assert plan.delete_count == 0
        assert not dlg._btn_purge.isEnabled()

    def test_filter_scope(self, qtbot, tmp_path):
        db = _database(tmp_path / "a.db")
        dlg = _dialog(qtbot, db, filter_codes=lambda: ["GC2"])
        assert dlg._scope.count() == 2 and dlg._scope.isEnabled()
        assert dlg.scope_codes() is None
        dlg._scope.setCurrentIndex(1)
        assert dlg.scope_codes() == ["GC2"]
        dlg._newest.setValue(0)
        plan = _preview(qtbot, dlg)
        assert (plan.caches, plan.delete_count) == (1, 5)
        dlg._backup.setChecked(False)
        dlg.purge_now()
        qtbot.waitUntil(lambda: not dlg.is_running(), timeout=10000)
        assert _log_count(db, "GC1") == 6 and _log_count(db, "GC2") == 1

    def test_no_filter_scope_for_another_database(self, qtbot, tmp_path):
        dlg = _dialog(qtbot, _database(tmp_path / "a.db"))
        assert dlg._scope.count() == 1 and not dlg._scope.isEnabled()

    def test_without_account_nothing_can_run(self, qtbot, tmp_path, monkeypatch):
        monkeypatch.setattr(dlp, "account", lambda: (None, ""))
        dlg = _dialog(qtbot, _database(tmp_path / "a.db"))
        assert not dlg._no_account.isHidden()
        assert not dlg._btn_preview.isEnabled() and not dlg._btn_purge.isEnabled()
        assert not dlg._rb_newest.isEnabled()

    def test_backup_first(self, qtbot, tmp_path):
        db = _database(tmp_path / "a.db")
        made = SimpleNamespace(backup_set=SimpleNamespace(path=tmp_path / "set"))
        with patch("opensak.backup.backupset.write_backup_set", return_value=made) as backup:
            outcome = dlp.run_purge(SimpleNamespace(name="a", path=db),
                                    log_purge.PurgeRules(keep_newest=0), None, True,
                                    lambda _s: None)
        backup.assert_called_once()
        assert outcome.backup_path == tmp_path / "set"
        assert outcome.plan.delete_count == 10

    def test_failed_backup_deletes_nothing(self, qtbot, tmp_path):
        db = _database(tmp_path / "a.db")
        with patch("opensak.backup.backupset.write_backup_set", side_effect=OSError("full")):
            with pytest.raises(OSError):
                dlp.run_purge(SimpleNamespace(name="a", path=db),
                              log_purge.PurgeRules(keep_newest=0), None, True, lambda _s: None)
        assert _log_count(db, "GC1") == 6

    def test_compact_after_purge(self, qtbot, tmp_path):
        db = _database(tmp_path / "a.db")
        log_purge.purge_file(db, log_purge.PurgeRules(keep_newest=0), ME)
        result = dlp.run_compact(db, lambda _s: None)
        assert result.ran

    def test_maintenance_dialog_opens_purge(self, qtbot, tmp_path):
        db = _database(tmp_path / "a.db")
        dlg = dmd.DatabaseMaintenanceDialog(SimpleNamespace(name="a", path=db))
        qtbot.addWidget(dlg)
        qtbot.waitUntil(lambda: not dlg.is_running() and dlg._info.main is not None,
                        timeout=10000)
        assert dlg._btn_purge in dlg._action_buttons
        with patch.object(dlp.DatabaseLogPurgeDialog, "exec", return_value=0) as run:
            dlg._btn_purge.click()
        run.assert_called_once()
        qtbot.waitUntil(lambda: not dlg.is_running(), timeout=10000)


# ── Suggestion ────────────────────────────────────────────────────────────────

class TestSuggestion:
    def _suggester(self, qtbot, monkeypatch, db: Path, estimate, off=False):
        from PySide6.QtWidgets import QWidget

        window = QWidget()
        qtbot.addWidget(window)
        active = SimpleNamespace(name="a", path=db)
        monkeypatch.setattr(lps, "_active_db", lambda: active)
        monkeypatch.setattr(lps, "suggestion_off", lambda: off)
        monkeypatch.setattr(log_purge, "estimate_size", lambda _p: estimate)
        suggester = lps.LogPurgeSuggester(window)
        asked: list = []
        monkeypatch.setattr(suggester, "ask", lambda d, e: asked.append((d, e)))
        return suggester, asked

    def _large(self):
        size = log_purge.SUGGEST_MIN_FILE_BYTES
        return log_purge.SizeEstimate(size, 100_000, size // 2)

    def test_asks_once_for_a_large_database(self, qtbot, monkeypatch, tmp_path):
        suggester, asked = self._suggester(qtbot, monkeypatch, tmp_path / "a.db", self._large())
        suggester.check()
        qtbot.waitUntil(lambda: bool(asked), timeout=5000)
        suggester.wait_idle()
        suggester.check()                    # e.g. after an import: not again
        suggester.wait_idle()
        qtbot.wait(50)
        assert len(asked) == 1

    def test_small_database_is_not_asked_about(self, qtbot, monkeypatch, tmp_path):
        small = log_purge.SizeEstimate(10_000_000, 1000, 9_000_000)
        suggester, asked = self._suggester(qtbot, monkeypatch, tmp_path / "a.db", small)
        suggester.check()
        suggester.wait_idle()
        qtbot.wait(50)
        assert asked == []

    def test_turned_off_for_the_database(self, qtbot, monkeypatch, tmp_path):
        suggester, asked = self._suggester(qtbot, monkeypatch, tmp_path / "a.db",
                                           self._large(), off=True)
        suggester.check()
        suggester.wait_idle()
        qtbot.wait(50)
        assert asked == []

    def test_dont_ask_again_is_stored_in_the_database(self, qtbot, monkeypatch, tmp_path):
        stored: dict = {}
        monkeypatch.setattr(lps.db_settings, "set_value",
                            lambda key, legacy, value: stored.update({key: value}))
        from PySide6.QtWidgets import QWidget

        window = QWidget()
        qtbot.addWidget(window)
        suggester = lps.LogPurgeSuggester(window)

        def answer(box):
            box.checkBox().setChecked(True)
            return 0
        with patch.object(lps.QMessageBox, "exec", answer):
            suggester.ask(SimpleNamespace(name="a", path=tmp_path / "a.db"), self._large())
        assert stored == {log_purge.SUGGEST_OFF_KEY: True}


# ── opensak.purge_logs() ──────────────────────────────────────────────────────

class _Host:
    def __init__(self):
        self.changed: list = []

    def database_name(self):
        return "TestDB"

    def clear_filter(self):
        pass

    def cache_count(self):
        return 0

    def approve_macro_write(self, macro, change=None, editing=False):
        from opensak.macro import WriteApproval
        return WriteApproval.SESSION

    def caches_changed(self, codes, added):
        self.changed.append((list(codes), added))

    def caches_removed(self):
        pass

    def end_macro(self):
        pass


class TestMacro:
    @pytest.fixture(autouse=True)
    def _db(self, tmp_path, monkeypatch):
        from opensak.gui.settings import get_settings
        from opensak.macro import db_access

        self.db = _database(tmp_path / "m.db")
        init_db(db_path=self.db)
        settings = get_settings()
        monkeypatch.setattr(type(settings), "gc_finder_id", property(lambda s: "4711"))
        monkeypatch.setattr(type(settings), "gc_username", property(lambda s: "Me"))
        db_access.reset_session()
        yield
        db_access.reset_session()

    def _run(self, source):
        from opensak.macro import MacroRuntime

        out: list[str] = []
        host = _Host()
        MacroRuntime(host, output=out.append).run(source)
        return host, out

    def test_preview_deletes_nothing(self):
        _host, out = self._run(
            "local p = opensak.purge_logs{ keep_newest = 1, preview = true }\n"
            "print(p.deleted, p.logs, p.caches, p.affected)")
        assert out[-1].split() == ["8", "12", "2", "2"]
        assert _log_count(self.db, "GC1") == 6

    def test_purge_with_codes(self):
        host, out = self._run(
            'local p = opensak.purge_logs{ older_than = "2020-01-05", codes = {"GC2"} }\n'
            "print(p.deleted)")
        # GC2: logs of days 2..4 by others go; mine (day 1) stays.
        assert out[-1] == "3"
        assert _log_count(self.db, "GC1") == 6 and _log_count(self.db, "GC2") == 3
        assert host.changed == [(["GC2"], False)]

    def test_purge_in_a_transaction(self):
        self._run("opensak.transaction(function()\n"
                  "  opensak.purge_logs{ keep_newest = 0 }\nend)")
        assert _log_count(self.db, "GC1") == 1 and _log_count(self.db, "GC2") == 1

    @pytest.mark.parametrize("options, message", [
        ("{}", "either keep_newest or older_than"),
        ('{ keep_newest = 1, older_than = "2020-01-01" }', "either keep_newest or older_than"),
        ('{ older_than = "01.02.2020" }', "older_than must be a date"),
        ('{ keep_newest = 1, before_find = "some" }', "before_find must be"),
        ("{ keep_newest = 1.5 }", "keep_newest must be a whole number"),
        ("{ keep_newest = 1, color = 1 }", "unknown option"),
    ])
    def test_bad_options(self, options, message):
        from opensak.macro import MacroError

        with pytest.raises(MacroError, match=message):
            self._run(f"opensak.purge_logs{options}")
        assert _log_count(self.db, "GC1") == 6

    def test_without_account(self, monkeypatch):
        from opensak.gui.settings import get_settings
        from opensak.macro import MacroError

        settings = get_settings()
        monkeypatch.setattr(type(settings), "gc_finder_id", property(lambda s: ""))
        monkeypatch.setattr(type(settings), "gc_username", property(lambda s: ""))
        with pytest.raises(MacroError, match="no geocaching.com account"):
            self._run("opensak.purge_logs{ keep_newest = 0 }")
        assert _log_count(self.db, "GC1") == 6
