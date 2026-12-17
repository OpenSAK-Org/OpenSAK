"""
src/opensak/db/log_purge.py — delete old logs to shrink a database (#1310).

In large databases the logs are usually the biggest part of the file, and
most users never read other cachers' old logs. A purge deletes them by one
of two rules, for the whole database or for some caches:

* keep the newest N logs of each cache (a Pocket Query brings 5), or
* delete the logs dated before a day. Logs without a date are kept.

Some logs are always kept, whatever the rule says:

* the user's own logs (is_own_log(), the account in Settings). Without an
  account they can't be told apart, so a purge refuses to run.
* optionally logs with coordinates (``keep_coords``) and logs by the
  cache owner (``keep_owner``: the log's owner flag from GSAK, or the
  finder matches the cache's owner as in ownership.owner_matches()).
* optionally the logs before the user's first find (FTF research): all of
  them (``before_find_all``), or only the last N found logs of others
  (``before_find_found``), to see how long a cache went without a find
  before the user's.

Logs are ordered by date, and logs of the same date by their log id, a
lower id being older, as GSAK and the GPX export do (log_id_number(),
#1385); logs without a usable id count as the oldest of their date. "Before
my first find" compares the day, since log times are often missing, and on
the day of the find the log id: a log with a lower id is before it. When
the user's find has no usable id, every log of that day counts as before.

A kept log does not take one of the N places of "keep the newest N": those
go to the newest logs, the others are kept on top.

Afterwards the cache's totals are recalculated from the remaining logs, as
every import and macro does and Repair checks (repair_totals.py): log_count,
last_log_date, last_found_date and last_four_logs mean "what is in the
database". found_log_count is not touched (the user's own logs stay) and
find_count is never derived from the logs.

preview() and purge() decide with the same code, so the preview's count is
what purge() deletes. Logs are read in one pass ordered by cache, so memory
stays flat apart from the ids to delete. The space only comes back to the
file system after a VACUUM (maintenance.py); the estimate here is the
logs' text plus a fixed amount per row for the other columns and indexes.

The functions work on a sqlite3 connection; preview_file() and
purge_file() open their own, like maintenance.py and repair.py. A macro
runs purge() on the active database's connection (opensak.purge_logs).

estimate_size() and should_suggest() decide when to suggest a cleanup:
when the logs take at least half of a file of SUGGEST_MIN_FILE_BYTES or more.
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from opensak.db.ownership import account_configured, owner_matches
from opensak.export.gpx_content import log_id_number
from opensak.utils.constants import FOUND_LOG_TYPES
from opensak.utils.log_dates import is_own_log

# (finder id, username) from Settings, as in repair_totals.
Account = tuple[Optional[str], Optional[str]]

# Bytes a log row takes besides its text: log_id, type, date, finder,
# flags, and its entries in the log_id, log_date and cache_id indexes.
ROW_OVERHEAD_BYTES = 160

# Rows per DELETE / INSERT statement.
CHUNK_SIZE = 500

# The cleanup suggestion (#1310): only for files of this size and more …
SUGGEST_MIN_FILE_BYTES = 200 * 1024 * 1024
# … where the logs take at least this share of the file.
SUGGEST_MIN_LOG_FRACTION = 0.5
# Logs read to estimate the average size of a log.
_SAMPLE_SIZE = 2000

# db_settings key: the user turned the suggestion off for this database.
SUGGEST_OFF_KEY = "log_purge_suggest_off"


class PurgeError(ValueError):
    """The rules can't be used, or the account is missing."""


@dataclass(frozen=True)
class PurgeRules:
    """What a purge deletes and keeps. Set exactly one of *keep_newest*
    and *older_than*."""

    keep_newest: Optional[int] = None       # keep the N newest logs per cache
    older_than: Optional[date] = None       # delete logs dated before this day
    keep_coords: bool = False               # keep logs with coordinates
    keep_owner: bool = False                # keep logs by the cache owner
    before_find_all: bool = False           # keep every log up to my first find
    before_find_found: int = 0              # … or the last N found logs up to it

    def validate(self) -> None:
        if (self.keep_newest is None) == (self.older_than is None):
            raise PurgeError("set either keep_newest or older_than")
        if self.keep_newest is not None and self.keep_newest < 0:
            raise PurgeError("keep_newest must be 0 or more")
        if self.before_find_found < 0:
            raise PurgeError("before_find_found must be 0 or more")


@dataclass(frozen=True)
class LogRow:
    """One log as the rules see it. *day*: "YYYY-MM-DD", or None without a
    readable date; *date*: the full stored date, for ordering; *number*:
    the log id as a number (log_id_number()), -1 without a usable one."""

    id: int
    date: Optional[str]
    log_type: str
    finder: Optional[str]
    finder_id: Optional[str]
    has_coords: bool
    by_owner: bool
    text_bytes: int = 0
    number: int = -1

    @property
    def day(self) -> Optional[str]:
        return self.date[:10] if self.date else None

    @property
    def order(self) -> tuple[str, int, int]:
        """Sort key, oldest first: date, then log id, then row."""
        return self.date or "", self.number, self.id


@dataclass
class PurgePlan:
    """What a purge would do (preview) or did (purge)."""

    caches: int = 0             # caches in the scope
    logs: int = 0               # their logs
    delete_ids: list[int] | None = None
    affected_codes: list[str] = field(default_factory=list)  # caches that lose logs
    bytes: int = 0              # rough size of the deleted logs

    @property
    def affected_caches(self) -> int:
        return len(self.affected_codes)

    @property
    def delete_count(self) -> int:
        return len(self.delete_ids or ())


# ── The rules ─────────────────────────────────────────────────────────────────

def logs_to_delete(logs: list[LogRow], rules: PurgeRules, account: Account,
                   owner_id: Optional[str] = None,
                   owner_name: Optional[str] = None) -> list[LogRow]:
    """The logs of one cache that *rules* delete. *owner_id*/*owner_name*:
    the cache's owner, for ``keep_owner``."""
    finder_id, username = account
    own = {lg.id for lg in logs if is_own_log(lg.finder_id, lg.finder, finder_id, username)}
    keep = set(own)
    if rules.keep_coords:
        keep.update(lg.id for lg in logs if lg.has_coords)
    if rules.keep_owner:
        keep.update(lg.id for lg in logs if lg.by_owner
                    or owner_matches(owner_id, owner_name, lg.finder_id, lg.finder))
    keep.update(_before_find(logs, own, rules))

    if rules.keep_newest is not None:
        # Newest first; logs without a date last.
        ordered = sorted(logs, key=lambda lg: (lg.date is not None, lg.order), reverse=True)
        keep.update(lg.id for lg in ordered[:rules.keep_newest])
        return [lg for lg in logs if lg.id not in keep]
    assert rules.older_than is not None
    cutoff = rules.older_than.isoformat()
    return [lg for lg in logs
            if lg.id not in keep and lg.day is not None and lg.day < cutoff]


def _before_find(logs: list[LogRow], own: set[int], rules: PurgeRules) -> set[int]:
    """The logs kept for the "before my find" options: those before the
    user's first dated found log, by day and on its day by log id."""
    if not (rules.before_find_all or rules.before_find_found):
        return set()
    finds = [lg for lg in logs if lg.id in own and lg.log_type in FOUND_LOG_TYPES and lg.day]
    if not finds:
        return set()
    # The first find: earliest day, then lowest log id (one without an id last).
    first = min(finds, key=lambda lg: (lg.day or "", lg.number < 0, lg.number, lg.id))
    first_day = first.day or ""

    def is_before(lg: LogRow) -> bool:
        if lg.day is None or lg.day > first_day:
            return False
        return lg.day < first_day or first.number < 0 or lg.number < first.number

    before = [lg for lg in logs if lg.id not in own and is_before(lg)]
    if rules.before_find_all:
        return {lg.id for lg in before}
    found = sorted((lg for lg in before if lg.log_type in FOUND_LOG_TYPES),
                   key=lambda lg: lg.order, reverse=True)
    return {lg.id for lg in found[:rules.before_find_found]}


# ── On a database ─────────────────────────────────────────────────────────────

def _check(rules: PurgeRules, account: Optional[Account]) -> Account:
    rules.validate()
    if account is None or not account_configured(*account):
        # Without an account the user's own logs can't be recognised.
        raise PurgeError("no geocaching.com account in Settings: own logs can't be kept")
    return account


def _scope_table(conn: sqlite3.Connection, gc_codes: Optional[Iterable[str]]) -> Optional[str]:
    """A temp table of the cache ids of *gc_codes*; None for all caches."""
    if gc_codes is None:
        return None
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS purge_scope (id INTEGER PRIMARY KEY)")
    conn.execute("DELETE FROM temp.purge_scope")
    codes = list(dict.fromkeys(c.strip().upper() for c in gc_codes if c and c.strip()))
    for start in range(0, len(codes), CHUNK_SIZE):
        chunk = codes[start:start + CHUNK_SIZE]
        conn.execute(
            "INSERT OR IGNORE INTO temp.purge_scope (id) SELECT id FROM caches "
            f"WHERE gc_code IN ({', '.join('?' * len(chunk))})", chunk)
    return "temp.purge_scope"


def _caches(conn: sqlite3.Connection, scope: Optional[str]) -> sqlite3.Cursor:
    where = f"WHERE id IN (SELECT id FROM {scope})" if scope else ""
    return conn.cursor().execute(
        f"SELECT id, gc_code, owner_id, owner_name FROM caches {where} ORDER BY id")


def _logs(conn: sqlite3.Connection, scope: Optional[str]) -> sqlite3.Cursor:
    where = f"WHERE cache_id IN (SELECT id FROM {scope})" if scope else ""
    return conn.cursor().execute(
        "SELECT cache_id, id, log_id, log_date, log_type, finder, finder_id, "
        "latitude IS NOT NULL AND longitude IS NOT NULL, logged_by_owner, "
        "coalesce(length(CAST(text AS BLOB)), 0) "
        f"FROM logs {where} ORDER BY cache_id")


def plan(conn: sqlite3.Connection, rules: PurgeRules, account: Optional[Account],
         gc_codes: Optional[Iterable[str]] = None) -> PurgePlan:
    """What *rules* delete in the database on *conn*: in the caches
    *gc_codes*, or all caches when None. Changes nothing but a temp table."""
    from opensak.db.repair_totals import log_date

    account = _check(rules, account)
    scope = _scope_table(conn, gc_codes)
    result = PurgePlan(delete_ids=[])
    assert result.delete_ids is not None
    logs = _logs(conn, scope)
    pending = logs.fetchone()
    for cache_id, gc_code, owner_id, owner_name in _caches(conn, scope):
        result.caches += 1
        rows = []
        while pending is not None and pending[0] < cache_id:
            pending = logs.fetchone()           # a log without a cache
        while pending is not None and pending[0] == cache_id:
            (_cid, row_id, gc_log_id, raw_date, log_type, finder, finder_id, coords, owner,
             size) = pending
            rows.append(LogRow(row_id, log_date(raw_date), log_type or "", finder, finder_id,
                               bool(coords), bool(owner), size or 0,
                               log_id_number(gc_log_id)))
            pending = logs.fetchone()
        result.logs += len(rows)
        doomed = logs_to_delete(rows, rules, account, owner_id, owner_name)
        if doomed:
            result.affected_codes.append(gc_code)
            result.delete_ids.extend(lg.id for lg in doomed)
            result.bytes += sum(lg.text_bytes + ROW_OVERHEAD_BYTES for lg in doomed)
    return result


def purge(conn: sqlite3.Connection, rules: PurgeRules, account: Optional[Account],
          gc_codes: Optional[Iterable[str]] = None) -> PurgePlan:
    """Delete what plan() finds and recalculate the totals of the caches
    that lost logs, on *conn* without committing: the caller commits (or
    the macro's transaction does)."""
    result = plan(conn, rules, account, gc_codes)
    ids = result.delete_ids or []
    if not ids:
        return result
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS purge_ids (id INTEGER PRIMARY KEY)")
    conn.execute("DELETE FROM temp.purge_ids")
    conn.executemany("INSERT INTO temp.purge_ids (id) VALUES (?)", ((i,) for i in ids))
    cache_ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT cache_id FROM logs WHERE id IN (SELECT id FROM temp.purge_ids)")]
    conn.execute("DELETE FROM logs WHERE id IN (SELECT id FROM temp.purge_ids)")
    conn.execute("DELETE FROM temp.purge_ids")
    refresh_totals(conn, cache_ids)
    return result


def refresh_totals(conn: sqlite3.Connection, cache_ids: Iterable[int]) -> None:
    """log_count, last_log_date, last_found_date and last_four_logs of
    *cache_ids* from their logs, as macros recalculate them
    (cache_write.LOG_TOTALS_SQL)."""
    from opensak.macro.cache_write import LOG_TOTALS_SQL

    ids = sorted(set(cache_ids))
    for start in range(0, len(ids), CHUNK_SIZE):
        chunk = ids[start:start + CHUNK_SIZE]
        names = [f"i{n}" for n in range(len(chunk))]
        conn.execute(LOG_TOTALS_SQL.format(ids=", ".join(f":{n}" for n in names)),
                     dict(zip(names, chunk)))


def preview_file(db_path: Path, rules: PurgeRules, account: Optional[Account],
                 gc_codes: Optional[Iterable[str]] = None) -> PurgePlan:
    """plan() on its own connection to *db_path*."""
    conn = _connect(db_path)
    try:
        return plan(conn, rules, account, gc_codes)
    finally:
        conn.close()


def purge_file(db_path: Path, rules: PurgeRules, account: Optional[Account],
               gc_codes: Optional[Iterable[str]] = None) -> PurgePlan:
    """purge() on its own connection to *db_path*, in one transaction."""
    conn = _connect(db_path)
    try:
        with conn:
            return purge(conn, rules, account, gc_codes)
    finally:
        conn.close()


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    if not db_path.is_file():
        raise sqlite3.OperationalError(f"unable to open database file: {db_path}")
    return sqlite3.connect(str(db_path), timeout=30)


# ── When to suggest a cleanup ─────────────────────────────────────────────────

@dataclass(frozen=True)
class SizeEstimate:
    file_bytes: int
    log_count: int
    log_bytes: int              # rough size of all logs

    @property
    def log_fraction(self) -> float:
        return self.log_bytes / self.file_bytes if self.file_bytes else 0.0


def estimate_size(db_path: Path) -> SizeEstimate:
    """How much of *db_path* the logs take, from the average size of up to
    _SAMPLE_SIZE logs picked at random by id, so it stays fast on a file of
    gigabytes. Raises sqlite3.Error."""
    db_path = Path(db_path)
    file_bytes = db_path.stat().st_size
    conn = _connect(db_path)
    try:
        count = conn.execute("SELECT count(*) FROM logs").fetchone()[0]
        if not count:
            return SizeEstimate(file_bytes, 0, 0)
        low, high = conn.execute("SELECT min(id), max(id) FROM logs").fetchone()
        ids = random.sample(range(low, high + 1), min(_SAMPLE_SIZE, high - low + 1))
        sizes: list[int] = []
        for start in range(0, len(ids), CHUNK_SIZE):
            chunk = ids[start:start + CHUNK_SIZE]
            sizes += [r[0] for r in conn.execute(
                "SELECT coalesce(length(CAST(text AS BLOB)), 0) FROM logs "
                f"WHERE id IN ({', '.join('?' * len(chunk))})", chunk)]
    finally:
        conn.close()
    average = (sum(sizes) / len(sizes) if sizes else 0) + ROW_OVERHEAD_BYTES
    return SizeEstimate(file_bytes, count, int(average * count))


def should_suggest(estimate: SizeEstimate) -> bool:
    """True when a cleanup is worth suggesting for a file like *estimate*."""
    return (estimate.file_bytes >= SUGGEST_MIN_FILE_BYTES
            and estimate.log_fraction >= SUGGEST_MIN_LOG_FRACTION)
