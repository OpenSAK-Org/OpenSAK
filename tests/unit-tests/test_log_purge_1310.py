"""
tests/unit-tests/test_log_purge_1310.py — Log cleanup (#1310): the rules of
db/log_purge.py, the preview matching the purge, the filter scope, the
totals afterwards and the cleanup suggestion.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from opensak.db import log_purge
from opensak.db.database import dispose_engine, get_session, init_db
from opensak.db.log_purge import LogRow, PurgeError, PurgeRules
from opensak.db.models import Cache, Log

ME = ("4711", "Me")
NO_ACCOUNT = (None, None)


@pytest.fixture(autouse=True)
def _dispose():
    yield
    dispose_engine()


def _day(n: int) -> datetime:
    """Day *n* of 2020, at noon."""
    return datetime(2020, 1, 1, 12) + timedelta(days=n)


def _database(path: Path) -> Path:
    """
    GC1 (owner "Owner", id 77), ten logs on days 1..10:
      day 1  Found it  First        (first to find)
      day 2  Found it  Second
      day 3  Note      Owner        (owner by name, no flag)
      day 4  Found it  Me           (my find)
      day 5  Found it  Coords       (log with coordinates)
      day 6  Write note Gsak        (owner flag from GSAK)
      day 7..10 Found it Later7..10
    GC2: three logs by others on days 1..3, and one without a date.
    GC3: no logs.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    init_db(db_path=path)
    with get_session() as s:
        gc1 = Cache(gc_code="GC1", name="One", cache_type="Traditional Cache",
                    latitude=47.0, longitude=8.0, owner_name="Owner", owner_id="77",
                    log_count=10, found_log_count=1, find_count=500,
                    found=True, found_date=datetime(2020, 1, 5))
        gc2 = Cache(gc_code="GC2", name="Two", cache_type="Traditional Cache",
                    latitude=47.1, longitude=8.1, log_count=4)
        gc3 = Cache(gc_code="GC3", name="Three", cache_type="Traditional Cache",
                    latitude=47.2, longitude=8.2)
        s.add_all([gc1, gc2, gc3])
        s.flush()
        rows = [
            (1, "Found it", "First", "1"),
            (2, "Found it", "Second", "2"),
            (3, "Write note", "Owner", ""),
            (4, "Found it", "Me", "4711"),
            (5, "Found it", "Coords", "5"),
            (6, "Write note", "Gsak", "6"),
        ] + [(n, "Found it", f"Later{n}", str(n)) for n in range(7, 11)]
        for day, kind, finder, fid in rows:
            s.add(Log(cache_id=gc1.id, log_id=f"a{day}", log_type=kind, finder=finder,
                      finder_id=fid, log_date=_day(day), text="x" * 100,
                      latitude=47.0 if finder == "Coords" else None,
                      longitude=8.0 if finder == "Coords" else None,
                      logged_by_owner=finder == "Gsak"))
        for day in (1, 2, 3):
            s.add(Log(cache_id=gc2.id, log_id=f"b{day}", log_type="Found it",
                      finder=f"B{day}", finder_id=f"b{day}", log_date=_day(day)))
        s.add(Log(cache_id=gc2.id, log_id="b0", log_type="Note", finder="B0", finder_id="b0"))
    dispose_engine(path)
    # The totals as an import leaves them.
    conn = sqlite3.connect(str(path))
    with conn:
        log_purge.refresh_totals(conn, [1, 2, 3])
    conn.close()
    return path


def _finders(path: Path, code: str) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {r[0] for r in conn.execute(
            "SELECT finder FROM logs JOIN caches ON caches.id = logs.cache_id "
            "WHERE gc_code = ?", (code,))}
    finally:
        conn.close()


@pytest.fixture
def db(tmp_path) -> Path:
    return _database(tmp_path / "purge.db")


# ── Rules ─────────────────────────────────────────────────────────────────────

def test_rules_need_exactly_one_main_rule():
    with pytest.raises(PurgeError):
        PurgeRules().validate()
    with pytest.raises(PurgeError):
        PurgeRules(keep_newest=5, older_than=date(2020, 1, 1)).validate()
    with pytest.raises(PurgeError):
        PurgeRules(keep_newest=-1).validate()
    PurgeRules(keep_newest=0).validate()


def test_no_account_refuses(db):
    # Without an account the own logs can't be recognised: nothing happens.
    with pytest.raises(PurgeError):
        log_purge.purge_file(db, PurgeRules(keep_newest=1), NO_ACCOUNT)
    assert len(_finders(db, "GC1")) == 10


def test_keep_newest_keeps_own_logs(db):
    log_purge.purge_file(db, PurgeRules(keep_newest=2), ME)
    assert _finders(db, "GC1") == {"Later9", "Later10", "Me"}
    # Undated logs rank last.
    assert _finders(db, "GC2") == {"B2", "B3"}
    assert _finders(db, "GC3") == set()


def test_keep_newest_zero_keeps_only_own_logs(db):
    log_purge.purge_file(db, PurgeRules(keep_newest=0), ME)
    assert _finders(db, "GC1") == {"Me"}
    assert _finders(db, "GC2") == set()


def test_older_than_keeps_undated_logs(db):
    # day 3 is 2020-01-04: logs of days 1..2 are older.
    log_purge.purge_file(db, PurgeRules(older_than=date(2020, 1, 4)), ME)
    assert "First" not in _finders(db, "GC1") and "Second" not in _finders(db, "GC1")
    assert "Owner" in _finders(db, "GC1")
    assert _finders(db, "GC2") == {"B3", "B0"}


def test_keep_coords_and_owner(db):
    log_purge.purge_file(db, PurgeRules(keep_newest=1, keep_coords=True, keep_owner=True), ME)
    # Owner by name (no flag), owner by GSAK's flag, coordinates, own, newest.
    assert _finders(db, "GC1") == {"Owner", "Gsak", "Coords", "Me", "Later10"}


def test_before_find_all_keeps_logs_up_to_my_find(db):
    log_purge.purge_file(db, PurgeRules(keep_newest=1, before_find_all=True), ME)
    assert _finders(db, "GC1") == {"First", "Second", "Owner", "Me", "Later10"}
    # No find of mine on GC2: the option changes nothing there.
    assert _finders(db, "GC2") == {"B3"}


def test_before_find_found_keeps_the_last_finds_before_mine(db):
    # The last found log before mine is "Second" (the owner's note isn't a find).
    log_purge.purge_file(db, PurgeRules(keep_newest=1, before_find_found=1), ME)
    assert _finders(db, "GC1") == {"Second", "Me", "Later10"}


DAY = "2020-01-05 00:00:00.000000"


def _log(row: int, finder: str, number: int, date: str = DAY,
         log_type: str = "Found it") -> LogRow:
    fid = "4711" if finder == "Me" else str(row)
    return LogRow(row, date, log_type, finder, fid, False, False, number=number)


def _deleted(logs: list[LogRow], rules: PurgeRules) -> list[str]:
    return sorted(lg.finder or "" for lg in log_purge.logs_to_delete(logs, rules, ME))


def test_same_day_lower_log_id_is_before_my_find():
    # Log times are often missing: on the day of my find the log id decides.
    logs = [_log(1, "Me", 500), _log(2, "Earlier", 400), _log(3, "Later", 600),
            _log(4, "NoId", -1), _log(5, "NextDay", 100, "2020-01-06 00:00:00.000000")]
    assert _deleted(logs, PurgeRules(keep_newest=0, before_find_all=True)) == [
        "Later", "NextDay"]


def test_same_day_without_id_of_my_find_keeps_the_whole_day():
    logs = [_log(1, "Me", -1), _log(2, "Earlier", 400), _log(3, "Later", 600),
            _log(4, "NextDay", 100, "2020-01-06 00:00:00.000000")]
    assert _deleted(logs, PurgeRules(keep_newest=0, before_find_all=True)) == ["NextDay"]


def test_last_found_logs_before_my_find_by_log_id():
    # The last find before mine on the same day is the one with the next lower id.
    logs = [_log(1, "Me", 500), _log(2, "Low", 300), _log(3, "High", 450),
            _log(4, "Prev", 900, "2020-01-04 00:00:00.000000")]
    assert _deleted(logs, PurgeRules(keep_newest=0, before_find_found=1)) == ["Low", "Prev"]
    assert _deleted(logs, PurgeRules(keep_newest=0, before_find_found=2)) == ["Prev"]


def test_keep_newest_orders_the_same_date_by_log_id():
    # Row order says nothing: the higher log id is the newer log.
    logs = [_log(1, "High", 20), _log(2, "Low", 10), _log(3, "NoId", -1)]
    assert _deleted(logs, PurgeRules(keep_newest=1)) == ["Low", "NoId"]
    assert _deleted(logs, PurgeRules(keep_newest=2)) == ["NoId"]


def test_log_ids_are_read_from_the_database(tmp_path):
    # GPX ids and GSAK's "GCxxx_lLogId" both compare as numbers ("999" < "1000").
    path = tmp_path / "ids.db"
    init_db(db_path=path)
    with get_session() as s:
        cache = Cache(gc_code="GC9", name="Nine", cache_type="Traditional Cache",
                      latitude=47.0, longitude=8.0)
        s.add(cache)
        s.flush()
        for log_id, finder in (("1000", "Newer"), ("GC9_999", "Older"), ("gen_GC9_0", "Gen")):
            s.add(Log(cache_id=cache.id, log_id=log_id, log_type="Found it", finder=finder,
                      finder_id=finder, log_date=_day(3)))
    dispose_engine(path)
    log_purge.purge_file(path, PurgeRules(keep_newest=1), ME)
    assert _finders(path, "GC9") == {"Newer"}


# ── Preview, scope, repeat ────────────────────────────────────────────────────

def test_preview_matches_purge_and_changes_nothing(db):
    rules = PurgeRules(keep_newest=2, keep_owner=True)
    preview = log_purge.preview_file(db, rules, ME)
    assert len(_finders(db, "GC1")) == 10           # read only
    assert (preview.caches, preview.logs) == (3, 14)
    done = log_purge.purge_file(db, rules, ME)
    assert done.delete_count == preview.delete_count == 14 - 7
    assert preview.affected_caches == 2
    assert preview.bytes >= 5 * (100 + log_purge.ROW_OVERHEAD_BYTES)


def test_second_run_deletes_nothing(db):
    rules = PurgeRules(keep_newest=3, keep_coords=True)
    assert log_purge.purge_file(db, rules, ME).delete_count > 0
    assert log_purge.purge_file(db, rules, ME).delete_count == 0
    assert log_purge.preview_file(db, rules, ME).delete_count == 0


def test_filter_scope_only_touches_those_caches(db):
    result = log_purge.purge_file(db, PurgeRules(keep_newest=0), ME, gc_codes=["gc2", "GC9"])
    assert (result.caches, result.delete_count) == (1, 4)
    assert len(_finders(db, "GC1")) == 10
    assert _finders(db, "GC2") == set()


def test_empty_filter_deletes_nothing(db):
    result = log_purge.purge_file(db, PurgeRules(keep_newest=0), ME, gc_codes=[])
    assert (result.caches, result.delete_count) == (0, 0)
    assert len(_finders(db, "GC1")) == 10


# ── Totals ────────────────────────────────────────────────────────────────────

def test_totals_follow_the_remaining_logs(db):
    log_purge.purge_file(db, PurgeRules(older_than=date(2020, 1, 9)), ME)
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT log_count, found_log_count, find_count, last_log_date, last_four_logs "
            "FROM caches WHERE gc_code = 'GC1'").fetchone()
        gc2 = conn.execute(
            "SELECT log_count, last_log_date, last_found_date FROM caches "
            "WHERE gc_code = 'GC2'").fetchone()
    finally:
        conn.close()
    log_count, found_log_count, find_count, last_log_date, four = row
    # Me (day 4) and Later8..10 are left.
    assert log_count == 4
    assert found_log_count == 1 and find_count == 500
    assert last_log_date.startswith("2020-01-11")
    assert four.splitlines()[-1].endswith("\tFound it\tMe")
    # GC2 keeps only its undated log.
    assert gc2 == (1, None, None)


def test_totals_match_repair(db):
    # Repair (#1051) finds nothing to recalculate after a purge.
    from opensak.db import repair_totals

    log_purge.purge_file(db, PurgeRules(keep_newest=1, keep_owner=True), ME)
    conn = sqlite3.connect(str(db))
    try:
        assert list(repair_totals.differences(conn, ME)) == []
    finally:
        conn.close()


# ── Suggestion ────────────────────────────────────────────────────────────────

def test_estimate_size_and_threshold(db):
    estimate = log_purge.estimate_size(db)
    assert estimate.log_count == 14
    assert estimate.log_bytes > 14 * log_purge.ROW_OVERHEAD_BYTES
    # A small file is never worth a suggestion.
    assert not log_purge.should_suggest(estimate)
    big = log_purge.SizeEstimate(log_purge.SUGGEST_MIN_FILE_BYTES, 1, 0)
    assert not log_purge.should_suggest(big)
    assert log_purge.should_suggest(log_purge.SizeEstimate(
        log_purge.SUGGEST_MIN_FILE_BYTES, 1000, log_purge.SUGGEST_MIN_FILE_BYTES // 2))
