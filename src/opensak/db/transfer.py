"""
src/opensak/db/transfer.py — move or copy caches between two databases.

Qt-free, so both the Move/Copy Caches dialog (in a worker thread) and Lua
macros (opensak.move_caches / copy_caches) use it. Both databases get
private sessions (session_for): the app-wide engine is never swapped, so
the GUI keeps reading the active database while a transfer runs.

Rows of the caches in the source's companion database (#1034) go along:
they are copied to the target's companion after the caches are committed
there, and (when moving) deleted from the source with the caches.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from sqlalchemy import update

from opensak.db import companion
from opensak.utils import flags
from opensak.utils.utils import copy_code, listing_code

# What to do when a cache already exists in the target database (#1499):
# replace it, keep it, replace it if the source copy was imported later,
# only set its user flag, or add the source's as a copy ("GC1234-COPY1").
IF_EXISTS = ("replace", "skip", "newer", "flag", "duplicate")
# What to do when it doesn't exist there yet.
IF_MISSING = ("add", "skip")
# What to do when the source has custom fields the target lacks, or has with
# another type: create them there, copy only the values of the fields the
# target has, or stop before anything is written.
CUSTOM_FIELDS = ("sync", "ignore", "error")
# Caches per step — each step is loaded, written to the target and (when
# moving) deleted from the source before the next one, so memory stays
# bounded and SQLite's bound-parameter limit is never reached.
CHUNK_SIZE = 200


def _snapshot_cache(cache) -> dict:
    """Extract all cache data into a plain dict while the session is open."""
    snap: dict = {}

    # Scalar columns (skip id and relationships)
    for col in cache.__table__.columns:
        if col.name == "id":
            continue
        snap[col.name] = getattr(cache, col.name)

    # Child records
    snap["_logs"] = []
    for log in (cache.logs or []):
        d = {}
        for col in log.__table__.columns:
            if col.name in ("id", "cache_id"):
                continue
            d[col.name] = getattr(log, col.name)
        snap["_logs"].append(d)

    snap["_attributes"] = []
    for attr in (cache.attributes or []):
        d = {}
        for col in attr.__table__.columns:
            if col.name in ("id", "cache_id"):
                continue
            d[col.name] = getattr(attr, col.name)
        snap["_attributes"].append(d)

    snap["_trackables"] = []
    for tb in (cache.trackables or []):
        d = {}
        for col in tb.__table__.columns:
            if col.name in ("id", "cache_id"):
                continue
            d[col.name] = getattr(tb, col.name)
        snap["_trackables"].append(d)

    snap["_waypoints"] = []
    for wp in (cache.waypoints or []):
        d = {}
        for col in wp.__table__.columns:
            if col.name in ("id", "cache_id"):
                continue
            d[col.name] = getattr(wp, col.name)
        snap["_waypoints"].append(d)

    snap["_user_note"] = None
    if cache.user_note:
        d = {}
        for col in cache.user_note.__table__.columns:
            if col.name in ("id", "cache_id"):
                continue
            d[col.name] = getattr(cache.user_note, col.name)
        snap["_user_note"] = d

    return snap


def _log_ids_in_use(session, log_ids: list) -> set:
    """#1418: which of *log_ids* the target database already has."""
    from opensak.db.models import Log

    wanted = list({lid for lid in log_ids if lid})
    taken: set = set()
    # Slices keep the query under SQLite's bound-parameter limit, however
    # many logs one cache has.
    for start in range(0, len(wanted), 500):
        part = wanted[start:start + 500]
        taken.update(
            lid for (lid,) in session.query(Log.log_id).filter(Log.log_id.in_(part))
        )
    return taken


def _insert_snapshot(session, snap: dict) -> None:
    """Insert a snapshot dict into the current session's database.

    If a cache with the same gc_code already exists in the target, it is
    replaced (all child records are deleted first).
    """
    from opensak.db.models import (
        Cache, Log, Attribute, Trackable, Waypoint, UserNote,
    )

    gc_code = snap["gc_code"]

    # Remove existing cache with same gc_code (if any)
    existing = session.query(Cache).filter_by(gc_code=gc_code).first()
    if existing:
        session.delete(existing)
        session.flush()

    # Build new Cache from scalar columns
    cache_data = {k: v for k, v in snap.items() if not k.startswith("_")}
    new_cache = Cache(**cache_data)
    session.add(new_cache)
    session.flush()  # assigns new_cache.id

    # Child records
    # #1418: a log keeps its own log_id — the importer matches logs by it on
    # the next import (without it every log was added a second time), and
    # macros and exports read it. The cache's old rows in the target were
    # deleted above, so its ids are free again; only an id that another
    # cache in the target already uses (dummy ids such as "-2" from some
    # GPX files) is cleared, since logs.log_id is UNIQUE.
    taken = _log_ids_in_use(session, [lg.get("log_id") for lg in snap["_logs"]])
    for log_data in snap["_logs"]:
        log_data_copy = dict(log_data)
        if log_data_copy.get("log_id") in taken:
            log_data_copy["log_id"] = None
        session.add(Log(cache_id=new_cache.id, **log_data_copy))

    for attr_data in snap["_attributes"]:
        session.add(Attribute(cache_id=new_cache.id, **attr_data))

    for tb_data in snap["_trackables"]:
        session.add(Trackable(cache_id=new_cache.id, **tb_data))

    for wp_data in snap["_waypoints"]:
        session.add(Waypoint(cache_id=new_cache.id, **wp_data))

    if snap["_user_note"]:
        session.add(UserNote(cache_id=new_cache.id, **snap["_user_note"]))
        # #1140: inserting the note fires the last_user_update trigger, which
        # stamps "now" — a copy keeps the source's date instead.
        session.flush()
        session.execute(
            update(Cache).where(Cache.id == new_cache.id)
            .values(last_user_update=snap.get("last_user_update"))
            .execution_options(synchronize_session=False)
        )


def _import_time(last_gpx_update: Optional[datetime], imported_at: Optional[datetime]):
    """When the cache data was last imported — what "newer" compares."""
    return last_gpx_update or imported_at


def _should_write(if_exists: str, source_time, target_time) -> bool:
    """For a cache that exists in the target already."""
    if if_exists == "replace":
        return True
    if if_exists == "skip":
        return False
    # "newer": the source copy was imported later than the target copy
    if target_time is None:
        return source_time is not None
    return source_time is not None and source_time > target_time


@dataclass
class TransferOptions:
    """How run_transfer() treats the caches (#1499)."""

    if_exists: str = "replace"      # one of IF_EXISTS
    if_missing: str = "add"         # one of IF_MISSING
    # When a cache is replaced: keep the logs / waypoints only the target has.
    merge_logs: bool = False
    merge_waypoints: bool = False
    # Set the user flag in the target of the caches that were there already
    # (replaced, or added as a copy) / of the new ones.
    flag_existing: bool = False
    flag_new: bool = False
    custom_fields: str = "sync"     # one of CUSTOM_FIELDS

    def validate(self) -> None:
        for name, choices in (
            ("if_exists", IF_EXISTS),
            ("if_missing", IF_MISSING),
            ("custom_fields", CUSTOM_FIELDS),
        ):
            value = getattr(self, name)
            if value not in choices:
                raise ValueError(f"{name} must be one of {', '.join(choices)}, got {value!r}")


@dataclass
class TransferResult:
    """What run_transfer() did, in numbers of caches."""

    added: int = 0
    replaced: int = 0
    duplicated: int = 0     # added as a copy under a new code
    flagged: int = 0        # only the user flag set in the target
    skipped: int = 0        # nothing done in the target

    @property
    def written(self) -> int:
        """Caches written to the target (when moving: deleted from the source)."""
        return self.added + self.replaced + self.duplicated


class CustomFieldsDiffer(Exception):
    """The target's custom fields differ (custom_fields="error"); nothing
    was transferred."""

    def __init__(self, names: list[str]):
        super().__init__(
            "the custom fields of the databases differ: " + ", ".join(names))
        self.names = names


def count_existing(db_path: Path, gc_codes: list[str]) -> Optional[int]:
    """How many of *gc_codes* are in the database *db_path*; None if it can't
    be read. Read-only: the database is not migrated."""
    codes = list(dict.fromkeys(gc_codes))
    try:
        conn = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)
        try:
            total = 0
            for start in range(0, len(codes), 500):
                part = codes[start:start + 500]
                marks = ", ".join("?" * len(part))
                total += conn.execute(
                    f"SELECT COUNT(*) FROM caches WHERE gc_code IN ({marks})", part
                ).fetchone()[0]
            return total
        finally:
            conn.close()
    except sqlite3.Error:
        return None


# ── Merging into a cache that is replaced ─────────────────────────────────────

def _text(value: Any) -> str:
    return (value or "").strip().casefold()


def _real_log_id(log: dict) -> Optional[str]:
    """The log's id, None for none or a dummy id ("-2" in some GPX files)."""
    log_id = log.get("log_id")
    return log_id if log_id and not str(log_id).startswith("-") else None


def _log_content(log: dict) -> tuple:
    date = log.get("log_date")
    return (_text(log.get("log_type")), date.date() if date else None,
            _text(log.get("finder")), (log.get("text") or "").strip())


def _extra_logs(source: list[dict], target: list[dict]) -> list[dict]:
    """The logs of *target* that *source* doesn't have: compared by id, or
    by type, date, finder and text when one of the two has no real id."""
    ids = {_real_log_id(log) for log in source} - {None}
    contents = {_log_content(log) for log in source}
    without_id = {_log_content(log) for log in source if _real_log_id(log) is None}
    used = {log.get("log_id") for log in source}
    extra = []
    for log in target:
        log_id = _real_log_id(log)
        if log_id in ids or _log_content(log) in (contents if log_id is None else without_id):
            continue
        # logs.log_id is UNIQUE: a dummy id may be used by another log.
        extra.append({**log, "log_id": None} if log.get("log_id") in used else log)
    return extra


def _extra_waypoints(source: list[dict], target: list[dict]) -> list[dict]:
    """The waypoints of *target* that *source* doesn't have: compared by
    wp_code, or by prefix and name when one of the two has no code."""
    def content(wp: dict) -> tuple:
        return _text(wp.get("prefix")), _text(wp.get("name"))

    codes = {wp.get("wp_code") for wp in source} - {None, ""}
    contents = {content(wp) for wp in source}
    without_code = {content(wp) for wp in source if not wp.get("wp_code")}
    return [
        wp for wp in target
        if wp.get("wp_code") not in codes
        and content(wp) not in (without_code if wp.get("wp_code") else contents)
    ]


def _merge_from_target(session, snap: dict, opts: TransferOptions) -> set[str]:
    """Add to *snap* what only the target's copy of the cache has. Returns
    what was added, as the kinds of cache_write.refresh_derived()."""
    from opensak.db.models import Cache

    cache = session.query(Cache).filter_by(gc_code=snap["gc_code"]).first()
    if cache is None:
        return set()
    old = _snapshot_cache(cache)
    kinds: set[str] = set()
    if opts.merge_logs:
        logs = _extra_logs(snap["_logs"], old["_logs"])
        if logs:
            snap["_logs"] += logs
            kinds.add("logs")
    if opts.merge_waypoints:
        waypoints = _extra_waypoints(snap["_waypoints"], old["_waypoints"])
        if waypoints:
            snap["_waypoints"] += waypoints
            kinds.add("waypoints")
    return kinds


def _refresh_merged(session, kinds_by_code: dict[str, set[str]]) -> None:
    """The counts and log dates of caches that got merged rows."""
    if not kinds_by_code:
        return
    from opensak.db.models import Cache
    from opensak.macro.cache_write import _session_executor, refresh_derived

    session.flush()
    refresh_derived(_session_executor(session), {
        cache_id: kinds_by_code[code]
        for cache_id, code in session.query(Cache.id, Cache.gc_code)
        .filter(Cache.gc_code.in_(list(kinds_by_code)))
    })


# ── Copies under a new code ───────────────────────────────────────────────────

def _free_copy_code(session, code: str, reserved: set[str]) -> str:
    """The first free of "<code>-COPY1", "<code>-COPY2" … in the target. A
    copy of a copy counts on from the original ("GC1-COPY1" → "GC1-COPY2").
    *reserved* are codes this transfer needs itself."""
    from opensak.db.models import Cache

    base = listing_code(code)
    taken = {
        c for (c,) in session.query(Cache.gc_code)
        .filter(Cache.gc_code.startswith(copy_code(base, None), autoescape=True))
    }
    number = 1
    while copy_code(base, number) in taken or copy_code(base, number) in reserved:
        number += 1
    return copy_code(base, number)


def _rename_snapshot(snap: dict, code: str) -> None:
    old = snap["gc_code"]
    snap["gc_code"] = code
    for wp in snap["_waypoints"]:
        if wp.get("parent_gc_code") == old:
            wp["parent_gc_code"] = code


# ── The transfer ──────────────────────────────────────────────────────────────

def transfer_caches(
    gc_codes: list[str],
    source_db_path: Path,
    target_db_path: Path,
    copy_only: bool = False,
    if_exists: str = "replace",
    should_cancel: Optional[Callable[[], bool]] = None,
) -> int:
    """run_transfer() with only *if_exists*; returns the number of caches
    written to the target."""
    return run_transfer(
        gc_codes, source_db_path, target_db_path, copy_only,
        TransferOptions(if_exists=if_exists), should_cancel,
    ).written


def run_transfer(
    gc_codes: list[str],
    source_db_path: Path,
    target_db_path: Path,
    copy_only: bool = False,
    options: Optional[TransferOptions] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> TransferResult:
    """Copy (or move) *gc_codes* from the source to the target database.

    *options* says what happens to caches that are in the target already and
    to those that aren't. When moving, only the caches actually written to
    the target are deleted from the source — one that was skipped or only
    flagged there stays where it is.

    *should_cancel* (#1265) is asked before each chunk, never inside one:
    a chunk written to the target is always deleted from the source too, so
    cancelling a move never leaves caches in both databases.

    Raises CustomFieldsDiffer before anything is written if the options ask
    for it.
    """
    from opensak.db.cache_delete import delete_caches
    from opensak.db.database import optimize_database, session_for
    from opensak.db.models import Cache
    from sqlalchemy.orm import joinedload, selectinload

    opts = options or TransferOptions()
    opts.validate()
    if opts.custom_fields == "error" and flags.companion_db:
        from opensak.db import custom_fields
        differing = custom_fields.missing_or_different(source_db_path, target_db_path)
        if differing:
            raise CustomFieldsDiffer(differing)

    result = TransferResult()
    codes = list(dict.fromkeys(gc_codes))
    reserved = set(codes)
    for start in range(0, len(codes), CHUNK_SIZE):
        if should_cancel is not None and should_cancel():
            break
        chunk = codes[start:start + CHUNK_SIZE]

        # ── 1. Load full caches from source DB ────────────────────────────
        with session_for(source_db_path) as session:
            caches = (
                session.query(Cache)
                .options(
                    selectinload(Cache.logs),
                    selectinload(Cache.attributes),
                    selectinload(Cache.waypoints),
                    selectinload(Cache.trackables),
                    joinedload(Cache.user_note),
                )
                .filter(Cache.gc_code.in_(chunk))
                .all()
            )
            # Snapshot all data while session is open
            snapshots = [_snapshot_cache(c) for c in caches]
        if not snapshots:
            continue

        # ── 2. Insert into target DB ──────────────────────────────────────
        written: list[str] = []             # codes in the source
        renamed: dict[str, str] = {}        # code in the source → in the target
        to_flag: list[str] = []
        merged: dict[str, set[str]] = {}
        with session_for(target_db_path) as session:
            existing = {
                code: _import_time(gpx, imported)
                for code, gpx, imported in session.query(
                    Cache.gc_code, Cache.last_gpx_update, Cache.imported_at
                ).filter(Cache.gc_code.in_(chunk))
            }
            for snap in snapshots:
                code = snap["gc_code"]
                if code not in existing:
                    if opts.if_missing == "skip":
                        result.skipped += 1
                        continue
                    if opts.flag_new:
                        snap["user_flag"] = True
                    result.added += 1
                elif opts.if_exists == "flag":
                    to_flag.append(code)
                    result.flagged += 1
                    continue
                elif opts.if_exists == "duplicate":
                    renamed[code] = _free_copy_code(session, code, reserved)
                    _rename_snapshot(snap, renamed[code])
                    if opts.flag_existing:
                        snap["user_flag"] = True
                    result.duplicated += 1
                elif _should_write(
                    opts.if_exists,
                    _import_time(snap.get("last_gpx_update"), snap.get("imported_at")),
                    existing[code],
                ):
                    if opts.merge_logs or opts.merge_waypoints:
                        kinds = _merge_from_target(session, snap, opts)
                        if kinds:
                            merged[code] = kinds
                    if opts.flag_existing:
                        snap["user_flag"] = True
                    result.replaced += 1
                else:
                    result.skipped += 1
                    continue
                _insert_snapshot(session, snap)
                written.append(code)
            _refresh_merged(session, merged)
            if to_flag:
                session.execute(
                    update(Cache).where(Cache.gc_code.in_(to_flag))
                    .values(user_flag=True)
                    .execution_options(synchronize_session=False)
                )

        # ── 2b. Their rows in the companion database (#1034) ──────────────
        # After the target's commit, so a crash leaves at most rows missing
        # in the target, never rows without their cache; the source still
        # has them until step 3.
        if written and flags.companion_db:
            companion.copy_rows(source_db_path, target_db_path, written, renamed,
                                create_fields=opts.custom_fields != "ignore")

        # ── 3. Delete from source DB (move only) ──────────────────────────
        if not copy_only and written:
            with session_for(source_db_path) as session:
                delete_caches(session, written)

    if result.written:
        # #1048: fresh planner statistics after a bulk change.
        optimize_database(target_db_path)
        if not copy_only:
            optimize_database(source_db_path)
    return result
