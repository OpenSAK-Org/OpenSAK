"""
tests/unit-tests/test_macro_maintenance_1412.py — opensak.maintenance (#1412):
Info, Check, Optimize, Checkpoint and Compact (VACUUM) of the Database
Manager's Maintenance dialog (#1048) for Lua macros — on the active
database together with its companion, or on the macro's own database.

Until now a macro could not give the space of deleted rows back: SQL
`VACUUM` is refused by the authorizer (it attaches a temporary database),
and that stays so. GSAK housekeeping macros purge caches or logs and then
run sqlite("sql", "vacuum").
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from opensak.db import companion, maintenance
from opensak.db.database import session_for
from opensak.db.manager import get_db_manager
from opensak.db.models import Cache
from opensak.export.file_export import active_database_name
from opensak.macro import FolderPermission, MacroError, MacroRuntime, WriteApproval, db_access
from opensak.macro.runtime import API, API_VERSION
from opensak.utils import flags

MB = 1024 * 1024


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(flags, "companion_db", True)
    monkeypatch.setattr(flags, "lua_macro_write", True)
    companion.reset()
    db_access.reset_session()
    yield
    companion.reset()
    db_access.reset_session()


class Host:
    """A MacroHost on the real DatabaseManager and the active database."""

    allow_write = False     # not `opensak run --allow-write`

    def __init__(self, approval=WriteApproval.SESSION):
        self.approval = approval
        self.asked = 0
        self.kept_alive = 0
        self.on_keep_alive = None

    def database_name(self):
        return active_database_name()

    def approve_macro_write(self, macro, change=None, editing=False):
        self.asked += 1
        return self.approval

    def keep_alive(self):
        self.kept_alive += 1
        if self.on_keep_alive is not None:
            self.on_keep_alive()

    def __getattr__(self, name):
        # Bound into the opensak table at every run, not needed here.
        return lambda *args, **kwargs: None


@pytest.fixture
def active():
    """The active database "Active" with GC1..GC3, no companion."""
    manager = get_db_manager()
    db = manager.new_database("Active")
    manager.switch_to(db)
    with session_for(db.path) as s:
        for code in ("GC1", "GC2", "GC3"):
            s.add(Cache(gc_code=code, name=f"{code} name", cache_type="Traditional Cache",
                        latitude=47.0, longitude=8.0))
    return Path(db.path)


def _free_space(path: Path, mb: int) -> None:
    """Leave about *mb* MB of free pages in the SQLite file *path*."""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE filler (x BLOB)")
        conn.executemany("INSERT INTO filler VALUES (randomblob(1024))",
                         [()] * (mb * 1024))
        conn.commit()
        conn.execute("DROP TABLE filler")
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()


def _free_pages(path: Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("PRAGMA freelist_count").fetchone()[0]
    finally:
        conn.close()


def _run(source, folder: Path, host=None, runtime_out=None):
    out: list[str] = []
    host = host or Host()
    rt = MacroRuntime(
        host, output=out.append,
        folder_permissions=[FolderPermission(str(folder), read=True, write=True)],
    )
    if runtime_out is not None:
        runtime_out.append(rt)
    rt.run(source, chunk_name="housekeeping.lua", base_dir=folder)
    return host, out


def _fails(source, folder: Path, host=None) -> str:
    with pytest.raises(MacroError) as info:
        _run(source, folder, host)
    return str(info.value)


# ── The API ───────────────────────────────────────────────────────────────────

def test_the_functions_are_in_api_version_6():
    names = {f.name: f for f in API}
    for name in ("info", "check", "compact", "optimize", "checkpoint"):
        assert names[f"maintenance.{name}"].since == 6 <= API_VERSION


def test_sql_vacuum_stays_refused(active, tmp_path):
    """The authorizer is unchanged: VACUUM attaches a temporary database,
    and macros never ATTACH. sql_write() runs it in a transaction, where
    SQLite refuses it as well."""
    _free_space(active, 1)
    for sql in ('opensak.sql("VACUUM")', 'opensak.macro_db() opensak.sql("VACUUM macro")'):
        assert "authorization denied" in _fails(sql, tmp_path)
    assert "VACUUM" in _fails('opensak.sql_write("VACUUM")', tmp_path)
    assert _free_pages(active) > 0


def test_unknown_target_and_options_are_errors(active, tmp_path):
    assert 'target must be "database" or "macro"' in _fails(
        'opensak.maintenance.info("other")', tmp_path)
    assert "unknown option" in _fails(
        "opensak.maintenance.compact{ quick = true }", tmp_path)
    assert "force must be true or false" in _fails(
        'opensak.maintenance.compact("macro", { force = 1 })', tmp_path)


def test_the_macro_target_needs_macro_db(active, tmp_path):
    assert "call opensak.macro_db() first" in _fails(
        'opensak.maintenance.info("macro")', tmp_path)


# ── Info ──────────────────────────────────────────────────────────────────────

def test_info_of_the_active_database(active, tmp_path):
    _free_space(active, 12)
    _host, out = _run("""
        local i = opensak.maintenance.info()
        print(i.database.path, i.database.rows.caches, i.database.compactable,
              i.database.free >= 12 * 2^20, i.database.free_percent > 0,
              i.companion == nil, i.macro == nil)
    """, tmp_path)
    assert out == [f"{active}\t3\ttrue\ttrue\ttrue\ttrue\ttrue"]


def test_info_lists_the_companion(active, tmp_path):
    companion.create(active)
    _host, out = _run("""
        local i = opensak.maintenance.info()
        print(i.companion.path, i.companion.size > 0, i.companion.rows == nil)
    """, tmp_path)
    assert out == [f"{companion.companion_path(active)}\ttrue\ttrue"]


def test_info_of_the_macro_database(active, tmp_path):
    _host, out = _run("""
        local path = opensak.macro_db()
        opensak.sql("CREATE TABLE IF NOT EXISTS macro.t (x)")
        local i = opensak.maintenance.info("macro")
        print(i.macro.path == path, i.database == nil, i.macro.compactable)
    """, tmp_path)
    assert out[-1] == "true\ttrue\tfalse"


# ── Compact ───────────────────────────────────────────────────────────────────

def test_compact_gives_the_space_of_deleted_rows_back(active, tmp_path):
    _free_space(active, 12)
    before = active.stat().st_size
    host, out = _run("""
        local r = opensak.maintenance.compact()
        print(r.database.status, r.freed > 10 * 2^20, r.database.freed == r.freed)
        print(#opensak.sql("SELECT gc_code FROM caches"))
    """, tmp_path)
    assert out[-2:] == ["done\ttrue\ttrue", "3"]
    assert any("opensak.maintenance.compact: Active" in line for line in out)
    assert active.stat().st_size < before - 10 * MB
    assert _free_pages(active) == 0
    assert host.asked == 1      # the same approval as changing the database


def test_compact_runs_only_when_it_pays_off_unless_forced(active, tmp_path):
    _free_space(active, 1)
    _host, out = _run("""
        print(opensak.maintenance.compact().database.status)
        print(opensak.maintenance.compact{ force = true }.database.status)
    """, tmp_path)
    assert out[0] == "not_worthwhile"
    assert out[-1] == "done"
    assert _free_pages(active) == 0


def test_compact_of_the_active_database_needs_the_write_approval(active, tmp_path):
    _free_space(active, 12)
    message = _fails("opensak.maintenance.compact()", tmp_path,
                     Host(approval=WriteApproval.DENY))
    assert "opensak.maintenance.compact" in message
    assert _free_pages(active) > 0


def test_compact_includes_the_companion(active, tmp_path):
    companion.create(active)
    _free_space(companion.companion_path(active), 12)
    _host, out = _run("""
        local r = opensak.maintenance.compact()
        print(r.database.status, r.companion.status, r.companion.freed > 10 * 2^20)
    """, tmp_path)
    assert out[-1] == "not_worthwhile\tdone\ttrue"
    assert _free_pages(companion.companion_path(active)) == 0


def test_compact_of_the_macro_database_needs_no_approval(active, tmp_path):
    _host, out = _run("opensak.macro_db()", tmp_path)
    macro_db = tmp_path / "housekeeping.db3"
    _free_space(macro_db, 12)
    host, out = _run("""
        opensak.macro_db()
        opensak.sql("CREATE TABLE IF NOT EXISTS macro.seen (code TEXT)")
        opensak.sql("INSERT INTO macro.seen VALUES ('GC1')")
        local r = opensak.maintenance.compact("macro")
        print(r.macro.status, r.database == nil)
        print(opensak.sql("SELECT code FROM macro.seen")[1].code)
    """, tmp_path)
    assert out[-2:] == ["done\ttrue", "GC1"]
    assert host.asked == 0
    assert _free_pages(macro_db) == 0


def test_the_macros_connection_survives_a_compact(active, tmp_path):
    """TEMP tables and the attached macro database stay usable: the VACUUM
    runs on its own connection, as in the Maintenance dialog."""
    _host, out = _run("""
        opensak.macro_db()
        opensak.sql("CREATE TEMP TABLE picked AS SELECT gc_code FROM caches")
        opensak.sql("CREATE TABLE IF NOT EXISTS macro.t (x)")
        opensak.maintenance.compact{ force = true }
        opensak.maintenance.compact("macro", { force = true })
        opensak.sql("INSERT INTO macro.t SELECT gc_code FROM picked")
        print(#opensak.sql("SELECT x FROM macro.t"))
    """, tmp_path)
    assert out[-1] == "3"


def test_compact_is_refused_inside_a_transaction(active, tmp_path):
    for call in ("opensak.maintenance.compact()", "opensak.maintenance.checkpoint()",
                 "opensak.maintenance.optimize()"):
        message = _fails(f"opensak.transaction(function() {call} end)", tmp_path)
        assert "cannot be used inside opensak.transaction()" in message


def test_compact_with_a_backup(active, tmp_path):
    _free_space(active, 12)
    _host, out = _run("""
        local r = opensak.maintenance.compact{ backup = true }
        print(r.database.status, r.backup ~= nil)
        print(r.backup)
    """, tmp_path)
    assert out[-2] == "done\ttrue"
    assert Path(out[-1]).exists()


def test_backup_is_only_for_the_active_database(active, tmp_path):
    assert "backup is only for the active database" in _fails(
        'opensak.macro_db() opensak.maintenance.compact("macro", { backup = true })', tmp_path)


def test_a_failed_vacuum_is_reported_not_raised(active, tmp_path, monkeypatch):
    def failing(path, **kwargs):
        size = Path(path).stat().st_size
        return maintenance.VacuumResult(Path(path), maintenance.FAILED, size, size, 0,
                                        error="disk I/O error")

    monkeypatch.setattr(maintenance, "vacuum_file", failing)
    _host, out = _run("""
        local r = opensak.maintenance.compact{ force = true }
        print(r.database.status, r.database.error, r.freed)
    """, tmp_path)
    assert out[-1] == "failed\tdisk I/O error\t0"


# ── The windows stay alive, Cancel works ─────────────────────────────────────

def test_the_windows_keep_painting_while_compacting(active, tmp_path, monkeypatch):
    real = maintenance.vacuum_file
    gui_thread = threading.get_ident()
    threads = []
    repaints = []
    repainted = threading.Event()

    def slow(path, **kwargs):
        # As long as three repaints take, however slow the machine is.
        threads.append(threading.get_ident())
        repainted.wait(10)
        return real(path, **kwargs)

    def on_keep_alive():
        if threads:
            repaints.append(threading.get_ident())
        if len(repaints) >= 3:
            repainted.set()

    monkeypatch.setattr(maintenance, "vacuum_file", slow)
    host = Host()
    host.on_keep_alive = on_keep_alive
    _run("opensak.maintenance.compact{ force = true }", tmp_path, host)
    assert repainted.is_set()       # three repaints while it was compacting
    assert set(repaints) == {gui_thread}
    assert threads and threads[0] != gui_thread


def test_cancel_ends_the_macro_after_the_step(active, tmp_path, monkeypatch):
    real = maintenance.vacuum_file
    done = []
    cancelled = threading.Event()

    def slow(path, **kwargs):
        cancelled.wait(10)
        result = real(path, **kwargs)
        done.append(result.status)
        return result

    monkeypatch.setattr(maintenance, "vacuum_file", slow)
    host = Host()
    runtimes: list[MacroRuntime] = []

    def on_keep_alive():
        runtimes[0].cancel()
        cancelled.set()

    host.on_keep_alive = on_keep_alive
    with pytest.raises(MacroError, match="cancelled"):
        _run('opensak.maintenance.compact{ force = true } print("after")', tmp_path,
             host, runtimes)
    # The step was waited for: no statement outlives the run.
    assert len(done) == 1


def test_a_tick_interrupts_a_long_check(tmp_path):
    db = tmp_path / "big.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE t (x BLOB)")
    conn.executemany("INSERT INTO t VALUES (randomblob(512))", [()] * 20000)
    conn.commit()
    conn.close()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        maintenance.check_file(db, thorough=True, tick=lambda: True)


# ── Check, Optimize, Checkpoint ───────────────────────────────────────────────

def test_check_of_a_healthy_database(active, tmp_path):
    _host, out = _run("""
        local c = opensak.maintenance.check()
        print(c.ok, c.database.ok, #c.database.problems, c.database.foreign_key_problems)
        print(opensak.maintenance.check{ thorough = true }.ok)
    """, tmp_path)
    assert out == ["true\ttrue\t0\t0", "true"]


def test_check_reports_orphans_in_the_companion(active, tmp_path):
    companion.create(active)
    conn = sqlite3.connect(str(companion.companion_path(active)))
    conn.execute("CREATE TABLE ftf (gc_code TEXT PRIMARY KEY)")
    conn.execute("INSERT INTO ftf VALUES ('GC1'), ('GC404')")
    conn.commit()
    conn.close()
    _host, out = _run("""
        local c = opensak.maintenance.check()
        print(c.ok, c.database.ok, c.companion.ok, c.companion.orphans.ftf)
    """, tmp_path)
    assert out == ["false\ttrue\tfalse\t1"]


def test_check_of_the_macro_database(active, tmp_path):
    _host, out = _run("""
        opensak.macro_db()
        local c = opensak.maintenance.check("macro", { thorough = true })
        print(c.ok, c.macro.ok, c.database == nil)
    """, tmp_path)
    assert out[-1] == "true\ttrue\ttrue"


def test_optimize_writes_planner_statistics(active, tmp_path):
    _host, out = _run("""
        opensak.macro_db()
        opensak.sql("CREATE TABLE IF NOT EXISTS macro.seen (code TEXT)")
        opensak.sql("CREATE INDEX IF NOT EXISTS macro.seen_code ON seen (code)")
        opensak.sql("INSERT INTO macro.seen VALUES ('GC1'), ('GC2')")
        print(opensak.maintenance.optimize("macro"), opensak.maintenance.optimize())
    """, tmp_path)
    assert out[-1] == "true\ttrue"
    conn = sqlite3.connect(str(tmp_path / "housekeeping.db3"))
    try:
        assert conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone()[0] == 1
    finally:
        conn.close()


def test_checkpoint_empties_the_wal(active, tmp_path):
    conn = sqlite3.connect(str(active))
    conn.execute("PRAGMA wal_autocheckpoint = 0")
    conn.execute("CREATE TABLE extra (x)")
    conn.executemany("INSERT INTO extra VALUES (randomblob(1000))", [()] * 500)
    conn.commit()
    conn.close()
    wal = Path(f"{active}-wal")
    assert wal.exists() and wal.stat().st_size > 0
    _host, out = _run("print(opensak.maintenance.checkpoint())", tmp_path)
    assert out == ["true"]
    assert not wal.exists() or wal.stat().st_size == 0
