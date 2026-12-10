"""
src/opensak/geo/reverse_geocode.py — offline reverse geocoding of caches.

Fills country / state / county from the boundary polygon engine
(TerritoryResolver) and writes the four provenance columns. Qt-free, so the
same code runs in the Update locations dialog, after a GPX import in the
GUI and after a headless import (#937): ReverseGeocodeWorker only runs
reverse_geocode() on a QThread and turns its callbacks into signals.

#1415: an import chooses which of the three fields it looks up and whether
only empty ones are filled (GSAK's County/State update of Load GPX); see
rows_for_codes() and the *fields* / *only_empty* arguments.
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

from opensak.lang import tr

log = logging.getLogger(__name__)

# The fields a lookup can fill, in the order they are shown.
LOCATION_FIELDS = ("country", "state", "county")


def is_empty_location(value: Optional[str]) -> bool:
    """#1415: a location field counts as empty without a value, or with
    "nil" / "none" in it (any case), as in GSAK."""
    return value is None or value.strip().lower() in ("", "nil", "none")


class CacheRow:
    """One cache to resolve: the coordinates used and which ones they are."""

    __slots__ = ("gc_code", "lat", "lon", "basis", "keep")

    def __init__(self, gc_code: str, lat: float, lon: float, basis: str = "posted",
                 keep: frozenset[str] = frozenset()) -> None:
        self.gc_code = gc_code
        self.lat = lat
        self.lon = lon
        self.basis = basis
        # #1415: location fields reverse_geocode(fields=...) must not write
        # for this cache (locked by the import).
        self.keep = keep


@dataclass
class UpdateLocationResult:
    updated: int = 0
    skipped: int = 0
    errors:  int = 0
    error_msgs: list[str] = field(default_factory=list)
    cancelled: bool = False


def rows_for_codes(
    codes: Iterable[str],
    db_path: Optional[Path] = None,
    *,
    fields: Iterable[str] = LOCATION_FIELDS,
    only_empty: bool = True,
    locked: Iterable[str] = (),
    new_codes: Iterable[str] = (),
) -> list[CacheRow]:
    """#1415: the caches *codes* of *db_path* (default: the active
    database) to look up after an import: with *only_empty* those with at
    least one of *fields* empty (see is_empty_location), otherwise all of
    them. Corrected coordinates are used where a cache has them.

    *locked* (#1415, "Lock fields"): fields that are not looked up for the
    caches that were in the database before the import, i.e. those not in
    *new_codes*; a cache with nothing left to look up is left out.

    Replaces rows_missing_location(), which took every cache of the
    database that missed any of the three fields."""
    from sqlalchemy.orm import joinedload

    from opensak.db.database import session_on
    from opensak.db.models import Cache

    wanted = [f for f in LOCATION_FIELDS if f in set(fields)]
    keep_old = frozenset(locked) & frozenset(wanted)
    new = set(new_codes)
    codes = list(dict.fromkeys(codes))
    rows: list[CacheRow] = []
    if not wanted or not codes:
        return rows
    with session_on(db_path) as session:
        for i in range(0, len(codes), 500):
            query = session.query(Cache).options(joinedload(Cache.user_note)).filter(
                Cache.gc_code.in_(codes[i:i + 500]))
            for cache in query.all():
                keep = frozenset() if cache.gc_code in new else keep_old
                todo = [f for f in wanted if f not in keep]
                if not todo:
                    continue
                if only_empty and not any(
                        is_empty_location(getattr(cache, f)) for f in todo):
                    continue
                lat, lon = cache.latitude, cache.longitude
                basis = "posted"
                if cache.user_note and cache.user_note.is_corrected:
                    clat = cache.user_note.corrected_lat
                    clon = cache.user_note.corrected_lon
                    if clat is not None and clon is not None:
                        lat, lon = clat, clon
                        basis = "corrected"
                if lat is not None and lon is not None:
                    rows.append(CacheRow(gc_code=cache.gc_code, lat=lat, lon=lon,
                                         basis=basis, keep=keep))
    return rows


def reverse_geocode(
    rows: list[CacheRow],
    db_path: Optional[Path] = None,
    *,
    on_row: Optional[Callable[[str, str], None]] = None,
    is_cancelled: Callable[[], bool] = lambda: False,
    fields: Optional[Iterable[str]] = None,
    only_empty: bool = False,
) -> UpdateLocationResult:
    """Resolve *rows* and write the result to *db_path* (default: the
    active database).

    *fields* (#1415, after an import): only these of country / state /
    county are written, each on its own — with *only_empty* only where it
    is empty (is_empty_location) — and a lookup without a value never
    clears one. A row's ``keep`` fields (#1415) are never written. A cache counts as updated when a field changed, otherwise
    as skipped. None (Update locations dialog): all three are written as
    resolved, as before.

    *on_row(gc_code, log_line)* reports each resolved cache, and the
    county-pack download with an empty gc_code. *is_cancelled()* is checked
    between rows; a cancelled run writes nothing and returns with
    ``cancelled`` set.

    Two phases:
      1. Parallel resolve — ThreadPoolExecutor, one BoundaryStore per thread.
      2. Bulk write — single IN query loads all caches; one transaction commits all.
    """
    from opensak.db.database import session_on
    from opensak.db.models import Cache
    from opensak.geo.boundaries import TerritoryResolver
    from opensak.geo.store import BoundaryStore, ensure_baseline_seeded

    def emit(gc_code: str, line: str) -> None:
        if on_row is not None:
            on_row(gc_code, line)

    result = UpdateLocationResult()

    if is_cancelled():
        result.cancelled = True
        return result

    # First-run baseline seed (copy from the PyInstaller bundle, or download
    # from OpenSAK-Data if nothing's bundled) happens here rather than at app
    # startup — the callers run this off the GUI thread, per this feature's
    # own "long work never blocks the main thread" rule, and the fallback
    # download path can take a while over the network.
    ensure_baseline_seeded()

    check = BoundaryStore()
    if not check.available():
        result.errors += 1
        emit("", tr("update_loc_no_boundaries"))
        return result

    dataset = check.dataset_version()
    check.close()
    now = datetime.now(timezone.utc)

    # Phase 0 — pre-fetch phase (#722): collect every distinct county pack
    # this batch will need (via the same R-Tree bbox candidates the resolver
    # itself uses) and download them all in parallel, with real progress,
    # before the per-row resolve starts. Without this, a county pack missing
    # locally but needed by many caches in the batch would otherwise retry a
    # slow on-demand fetch (up to packs.DOWNLOAD_TIMEOUT seconds) inside
    # _resolve_layer for every single cache that needs it — the original
    # #722 hang. This is a best-effort optimization: any failure here just
    # falls back to the existing on-demand fetch in store.py, so it's wrapped
    # defensively rather than aborting the whole geocode run over it.
    try:
        from opensak.geo import packs as _packs_mod

        probe = BoundaryStore()
        needed_packs: set[str] = set()
        for row in rows:
            if is_cancelled():
                break
            for region_id in probe.candidates("county", row.lat, row.lon):
                region = probe.region("county", region_id)
                if region is not None:
                    needed_packs.add(region.pack)
        counties_dir = probe.data_dir / "counties"
        probe.close()

        if needed_packs and not is_cancelled():
            def _prefetch_progress(done: int, total: int) -> None:
                if total:
                    emit("", tr("update_loc_prefetch_progress", done=done, total=total))

            _packs_mod.fetch_packs(
                sorted(needed_packs), counties_dir, progress_cb=_prefetch_progress
            )
    except Exception as exc:
        log.debug("county pre-fetch phase failed, falling back to on-demand fetch: %s", exc)

    if is_cancelled():
        result.cancelled = True
        return result

    # Phase 1 — parallel resolve.
    # _shared_packs is injected into every thread's BoundaryStore so GeoJSON
    # packs are loaded from disk at most once across all threads. Each thread
    # still gets its own SQLite connection (not thread-safe to share). Dict
    # writes under the GIL are atomic; the only race is two threads loading
    # the same missing pack simultaneously — harmless, second write wins.
    _shared_packs: dict = {}
    _tls = threading.local()

    def _resolve_one(row: CacheRow):
        if is_cancelled():
            return None
        if not hasattr(_tls, "resolver"):
            s = BoundaryStore()
            s._packs = _shared_packs
            _tls.store = s
            _tls.resolver = TerritoryResolver(s)
        loc = _tls.resolver.resolve(row.lat, row.lon)
        return row, loc

    workers = min(4, os.cpu_count() or 1)
    resolved = []
    cancelled = False

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_resolve_one, row): row for row in rows}
        for future in as_completed(futures):
            if is_cancelled():
                cancelled = True
                break
            pair = future.result()
            if pair is None:
                continue
            row, loc = pair
            emit(row.gc_code, tr(
                "update_loc_row",
                gc_code=row.gc_code,
                country=loc.country or "–",
                state=loc.state or "–",
                county=loc.county or "–",
            ))
            resolved.append((row, loc))

    if cancelled or is_cancelled():
        result.cancelled = True
        return result

    # Phase 2 — bulk write in one transaction, no per-row SELECT. The IN query
    # is chunked to stay under SQLite's bound-parameter limit (large DBs).
    resolved_map = {row.gc_code: (row, loc) for row, loc in resolved}
    gc_codes = list(resolved_map)
    chosen = None if fields is None else [f for f in LOCATION_FIELDS if f in set(fields)]
    try:
        with session_on(db_path) as session:
            for i in range(0, len(gc_codes), 500):
                chunk = gc_codes[i:i + 500]
                caches = (
                    session.query(Cache)
                    .filter(Cache.gc_code.in_(chunk))
                    .all()
                )
                for cache in caches:
                    row, loc = resolved_map[cache.gc_code]
                    if chosen is None:
                        cache.country = loc.country
                        cache.state   = loc.state
                        cache.county  = loc.county
                    else:
                        changed = False
                        for name in chosen:
                            if name in row.keep:
                                continue
                            new, old = getattr(loc, name), getattr(cache, name)
                            if not new or new == old:
                                continue
                            if only_empty and not is_empty_location(old):
                                continue
                            setattr(cache, name, new)
                            changed = True
                        if not changed:
                            result.skipped += 1
                            continue
                    cache.location_source  = "boundary"
                    cache.location_basis   = row.basis
                    cache.location_updated = now
                    cache.location_dataset = dataset
                    result.updated += 1
    except Exception as exc:
        result.errors += 1
        emit("", tr("update_loc_row_error", gc_code="batch", msg=str(exc)))

    if is_cancelled():
        result.cancelled = True
    return result
