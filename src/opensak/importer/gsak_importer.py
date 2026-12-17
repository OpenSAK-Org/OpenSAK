"""
src/opensak/importer/gsak_importer.py — GSAK direct database importer (issue #469).

Reads a GSAK ``sqlite.db3`` file directly (confirmed genuine SQLite 3,
``PRAGMA user_version = 27`` on two independent real-world installations —
see #469 investigation) and upserts caches straight into OpenSAK's own
SQLAlchemy models, without going via GPX.

── Session 1 (core cache data) ───────────────────────────────────────────────
    - Caches + CacheMemo   -> Cache (scalar fields, incl. the #469 schema
      additions: gc_note, url, elevation, color, guid, watch, gc_cache_id)
    - Corrected            -> UserNote.corrected_lat/lon/is_corrected
    - Waypoints + WayMemo  -> Waypoint (incl. wp_code, url, wp_date,
      created_by_user, wp_flag)
    - Attributes           -> Attribute (names resolved via OpenSAK's own
      Groundspeak attribute table + English strings, since GSAK's Attributes
      table only stores aId/aInc, unlike GPX's inline <gs:attribute> text)

── Session 2 (this addition) ─────────────────────────────────────────────────
    - Logs + LogMemo -> Log (full history, not capped like GPX/PQ exports).
      ``log_id`` is built as ``f"{lParent}_{lLogId}"`` rather than using
      GSAK's ``lLogId`` alone: verified against a real 1.1M-row database that
      the same ``lLogId`` can appear on up to 45 *different* caches (e.g. a
      single day's "Team Position Police" power-trail run) — GSAK's log ID
      is not globally unique the way a real GC.com log GUID is, but
      ``(lParent, lLogId)`` together always is (verified 1,123,992 rows =
      1,123,992 distinct pairs). ``lEncoded`` maps straight to
      ``text_encoded`` (same concept as GPX's ``<gs:text encoded="..">``).
      ``lIsowner`` -> ``logged_by_owner`` (#469 schema addition).
      ``log_count``/``last_log_date`` on Cache are (re)computed from the
      imported logs, mirroring GPX import (#87/#186).

── Session 3 (this addition, issue #472) ─────────────────────────────────────
    - CacheMemo.UserNote -> UserNote.note (personal note text). Embedded
      local ``file:///`` image references (from GSAK's own "GrabImages"
      macro) are replaced with ``[image: filename.ext]`` placeholders —
      verified against a real 12,600-cache database: 154 notes / 312 <img>
      tags, all matching one consistent pattern. ``scan_gsak_notes_for_
      embedded_images()`` lets the (future, session 4) import dialog show a
      one-time count before the user commits to importing.
      UserNote is now created/updated whenever there is corrected coords
      OR note text (previously only on corrected coords — a real GSAK
      database showed 2,348 of 2,446 notes have text but no corrected
      coords, so the narrower condition silently dropped almost all real
      note text). Like Waypoints/Attributes/Logs, the note is unconditionally
      overwritten on every import — no "protect existing note" merge logic,
      per Allan's call that this is mostly a one-time GSAK-to-OpenSAK
      migration rather than a repeated two-way sync.

── Session 4 (this addition, issue #538) ─────────────────────────────────────
    - CacheMemo.TravelBugs -> Trackable (name, ref, tracking_code). GSAK
      stores one line per trackable in a single text field, format
      ``<Name> (id = <TrackableID>, ref = <Trackable Reference>)`` (one
      trackable per line — confirmed by #538 reporter's example:
      ``Best TB ever (id = 1234567, ref = TBAB12CD)``). Parsed with
      ``_parse_gsak_trackables()``; a line that doesn't match the pattern is
      skipped rather than aborting the whole cache (GSAK's own free-text
      "Custom" trackable entries, if any, would not match and are silently
      dropped rather than imported as garbage).
      Like Waypoints/Attributes/Logs, Trackables are now unconditionally
      rebuilt (delete + recreate) on every import of a given cache — this is
      a deliberate change from the previous "leave Trackables completely
      untouched" behaviour (see git history), made consistent with the rest
      of the importer's one-time-migration philosophy (#472). One
      consequence worth knowing: re-importing a GSAK database now overwrites
      any Trackables a cache already had from an earlier *GPX* import with
      whatever GSAK currently has for that cache.

── Issue #1139 (#1028 step 2) ────────────────────────────────────────────────
    - Caches.LastUserDate/MacroFlag/MacroSort/IsOwner/Symbol -> the new
      Cache.last_user_update/macro_flag/macro_sort/is_owner/symbol columns.
    - Corrected.kType -> UserNote.corrected_source (gui -> "user",
      macro -> "macro", api -> "import").
    - GSAK's own dates are kept instead of the time of this import:
      Created -> imported_at, LastGPXDate -> last_gpx_update, UserNoteDate
      -> UserNote.updated_at. GSAK writes them in the computer's local time;
      they are stored as naive UTC like every timestamp OpenSAK records
      (#1097), and a date without a time is taken as local midnight.
    All of these columns are read only when present, so a GSAK database
    (or test fixture) without them imports as before.

── Issue #1349 ───────────────────────────────────────────────────────────────
    - GSAK writes 1970-01-01 00:00:00 (the Unix epoch) as "no date". Every
      date field is imported as NULL then, so a new import doesn't bring
      back the dates the database Repair cleared (#1051).

Deliberately NOT imported yet (later sessions per #469 plan):
    - Custom/CustomLocal, Ignore (out of scope / #473)
    - Cache.find_count (issue #517 prep column) — GSAK's own FoundCount
      turned out (verified against a real 12,600-cache database) to be
      identical to Found (0/1, "found by me"), not a true community find
      count, so there is no honest GSAK source for it yet. A count of
      "Found it" logs per cache (now available, see session 2 above) is
      the closest approximation — still deliberately not wired up to
      find_count, since it would not match the real GC.com number for
      caches with partial/capped log history, and it's better to make that
      a conscious choice with Allan than a silent approximation.

This is still a *partial*-scope import (Custom fields / Ignore list remain
out of scope, see #473) — but as of session 4, Waypoints, Attributes, Logs
and Trackables are all rebuilt (delete + recreate) on every re-import here,
same as the GPX importer's ``_upsert_cache``.
"""

from __future__ import annotations

import gc
import logging
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, Optional, cast

from sqlalchemy import Table, bindparam, select, text
from sqlalchemy.orm import Session

from opensak.db.models import Attribute, Cache, Log, Trackable, UserNote, Waypoint
from opensak.importer import (
    ImportResult,
    _db_error,
    _enter_bulk_import_pragmas,
    _exit_bulk_import_pragmas,
    _load_existing_gc_map,
)
from opensak.utils.constants import ATTRIBUTES
from opensak.utils.constants import FOUND_LOG_TYPES
from opensak.lang import tr
from opensak.utils import flags
from opensak.utils.timestamps import local_to_utc, utc_now

if TYPE_CHECKING:
    from opensak.importer.gsak_custom_fields import CustomFieldImportResult

logger = logging.getLogger(__name__)


# ── GSAK CacheType single-letter code -> OpenSAK cache_type string ──────────
# Confirmed against GSAK's own documentation (gsak.net/help/hs10300.htm,
# %typ1 special tag: "T=traditional, M=multi, B=letterbox hybrid, C=CITO,
# E=event, L=locationless, V=virtual, W=webcam, O=Other, G=Benchmark,
# R=Earth, I=Wherigo and U=mystery/Unknown") and cross-checked against the
# real distribution in both test databases (Sommerhus.zip: T/U/R only;
# GSAK_Database_Backup.zip: all 12 codes below, matching real-world type
# frequency — e.g. T=9984, U=1575, M=512, R=111 out of 12,600 caches).
#
# Issue #532: the 13 codes above don't cover GSAK's full $d_CacheType list
# (gsak.net/help/hs21040.htm), which also documents A/D/F/H/J/P/Q/X/Y/Z.
# Any code missing from this map falls through to the "Unknown Cache"
# default in _row_to_cache_data() — which silently turned every imported
# Adventure Lab cache (code Q) into a Mystery cache, reported independently
# by two users (Véé X Péé on Facebook, and visible in C3GPS's #530 GSAK
# import log: LB-prefixed Lab caches showing cache_type "Unknown Cache").
#
# Added below: six more codes with an unambiguous, already-existing
# OpenSAK CACHE_TYPES equivalent (utils/constants.py). Deliberately NOT
# added at the time: D ("Groundspeak Lost and Found Celebration") and F
# ("Lost and Found Event") — two distinct legacy event variants with no
# clear 1:1 match to our single "Community Celebration Event" entry —
# and Y (Waymark), which has no OpenSAK equivalent at all.
#
# Issue #756: F resolved. A real-world geocaching.com GPX export (88
# Community Celebration Event caches) confirms geocaching.com's own
# machine-readable type string for these is literally "Lost and Found
# Event Caches" — i.e. GSAK's code F. F now maps to "Community
# Celebration Event". D ("Groundspeak Lost and Found Celebration") is a
# separate, distinct legacy Groundspeak program and stays unmapped
# (falls back to "Unknown Cache") pending confirming evidence — as does
# Y (Waymark), which still has no OpenSAK equivalent at all.
GSAK_CACHE_TYPE_MAP: dict[str, str] = {
    "T": "Traditional Cache",
    "M": "Multi-cache",
    "U": "Unknown Cache",
    "B": "Letterbox Hybrid",
    "W": "Webcam Cache",
    "V": "Virtual Cache",
    "E": "Event Cache",
    "C": "Cache In Trash Out Event",
    "R": "Earthcache",
    "I": "Wherigo Cache",
    "L": "Locationless (Reverse) Cache",
    "O": "Other",
    "G": "Benchmark",
    "Q": "Lab Cache",
    "A": "Project A.P.E. Cache",
    "H": "Geocaching HQ Cache",
    "J": "Giga-Event Cache",
    "P": "Geocaching HQ Block Party",
    "X": "GPS Adventures Maze",
    "Z": "Mega-Event Cache",
    "F": "Community Celebration Event",
}

# GSAK's Container field already matches OpenSAK's CONTAINER_SIZES strings
# verbatim (Micro/Small/Regular/Large/Other/Virtual/Not chosen), except for
# GSAK's "Unknown", which maps to OpenSAK's "Not chosen". "Virtual" is a real
# geocaching.com size that GPX files carry too, so it is kept as it is (#1372).
GSAK_CONTAINER_MAP: dict[str, str] = {
    "Unknown": "Not chosen",
}

# GSAK Status: 'A' = Active, 'T' = Temporarily disabled, 'X' = Archived.
# Verified 1:1 against the Archived/TempDisabled columns on the 12,600-cache
# database (A,0,0 / T,0,1 / X,1,0 — no other combination occurs).
_STATUS_ARCHIVED = "X"
_STATUS_AVAILABLE = "A"

# ── Issue #803: description HTML-flag detection ──────────────────────────────
# GSAK's own Caches.LongHtm/ShortHtm columns hold geocaching.com's authoritative
# html=true/false flag for each description — read those directly (see
# _row_to_cache_data() below) rather than guessing. This regex is only a
# fallback for older/partial GSAK exports that lack those columns entirely:
# it's a strictly better guess than the previous "'<' in text" check (which
# misfired on any plain-text listing containing a literal '<', e.g. "N < 5
# caches"), matching real opening/closing tags, comments and DOCTYPE — not
# just any '<' character.
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?=[\s/>]|$)|<!--|<!\s*DOCTYPE", re.I)


def _looks_like_html(text: str) -> bool:
    """Fallback heuristic used only when GSAK's LongHtm/ShortHtm columns are absent."""
    return bool(_HTML_TAG_RE.search(text))


# ── Issue #472: embedded local image references in UserNote ─────────────────
# GSAK's own "GrabImages" macro downloads images referenced in a cache's
# online content and embeds them into CacheMemo.UserNote as HTML <img> tags
# pointing at a local file:/// path on the GSAK user's *old* computer, e.g.:
#   <img src="file:///C:\Users\Bob\...\GeocacheImages\GC3KMD2-null.jpg"
#        width=600 alt="null" title="null">
# These paths are meaningless on a different machine (or even the same
# machine, once GSAK itself is uninstalled), and OpenSAK's Notes tab is a
# plain QPlainTextEdit — it can't render HTML/images either way. Verified
# against a real 12,600-cache database: 154 notes / 312 individual <img>
# tags, all following this exact pattern (0 anomalies against the regex
# below). Each tag is replaced with a plain-text placeholder holding just
# the image's base filename — not the full local path, which could reveal
# the source computer's username/folder structure.
_EMBEDDED_IMG_PATTERN = re.compile(r'<img src="file:///([^"]+)"[^>]*>')


# ── Issue #538: CacheMemo.TravelBugs (one line per trackable) ───────────────
# Format confirmed by the #538 reporter (nagisml): one trackable per line,
# ``<Name> (id = <TrackableID>, ref = <Trackable Reference>)``, e.g.
# ``Best TB ever (id = 1234567, ref = TBAB12CD)``. The name itself may
# legitimately contain parentheses, so the pattern anchors on the specific
# ``(id = ..., ref = ...)`` suffix rather than a bare ``(...)`` group, and
# takes everything before it as the name.
_TRAVELBUG_LINE_PATTERN = re.compile(
    r"^(?P<name>.*?)\s*\(id\s*=\s*(?P<id>\d+)\s*,\s*ref\s*=\s*(?P<ref>[A-Za-z0-9]+)\)\s*$"
)

# Issue #1331: GSAK starts every TravelBugs line with an HTML line break
# (``<BR>Best TB ever (id = ...)``). It is formatting, not part of the name.
# Strip any number of leading ``<br>`` / ``<br/>`` / ``<br />``, any case.
_LEADING_BR_PATTERN = re.compile(r"^(?:<br\s*/?>\s*)+", re.IGNORECASE)


def strip_leading_br(text: str) -> str:
    """*text* without GSAK's leading ``<br>`` tags (#1331). Also used by
    migration 29 to clean trackable names imported before the fix."""
    return _LEADING_BR_PATTERN.sub("", text)


def _parse_gsak_trackables(raw: Optional[str]) -> list[dict]:
    """Parse GSAK's ``CacheMemo.TravelBugs`` free-text field into a list of
    ``{"name", "ref", "tracking_code"}`` dicts, one per matched line.

    A line that doesn't match the expected pattern is skipped rather than
    aborting the whole cache import — better to import the trackables we
    can parse than to drop them all over one unexpected line.
    """
    if not raw:
        return []
    trackables: list[dict] = []
    for line in raw.splitlines():
        line = strip_leading_br(line.strip())
        if not line:
            continue
        m = _TRAVELBUG_LINE_PATTERN.match(line)
        if m is None:
            continue
        trackables.append({
            "name":           _s(m.group("name")),
            "ref":            _s(m.group("ref")),
            "tracking_code":  _s(m.group("id")),
        })
    return trackables


def _replace_embedded_images_with_placeholders(note_text: str) -> tuple[str, int]:
    """Replace every ``<img src="file:///...">`` tag in *note_text* with a
    ``[image: filename.ext]`` placeholder. Returns (new_text, images_replaced).

    Everything else in the note (captions, GSAK's ``~~GeocacheImages~~``
    section markers, etc.) is left exactly as-is — this only targets the
    specific un-renderable image tags, not a general HTML/text cleanup.
    """
    count = 0

    def _sub(m: re.Match) -> str:
        nonlocal count
        count += 1
        local_path = m.group(1)
        filename = local_path.replace("\\", "/").rsplit("/", 1)[-1]
        return f"[image: {filename}]"

    return _EMBEDDED_IMG_PATTERN.sub(_sub, note_text), count


def scan_gsak_notes_for_embedded_images(db_path: Path) -> dict:
    """
    Pre-scan a GSAK database for personal notes containing embedded local
    images, *without* importing anything — for the import dialog (session 4)
    to show a one-time warning before the user commits to importing.

    Returns ``{"affected_notes": int, "total_images": int}``.
    """
    conn = _open_readonly(Path(db_path))
    try:
        affected_notes = 0
        total_images = 0
        cur = conn.execute("SELECT UserNote FROM CacheMemo WHERE UserNote LIKE '%file:///%'")
        for row in cur.fetchall():
            n = len(_EMBEDDED_IMG_PATTERN.findall(row["UserNote"] or ""))
            if n:
                affected_notes += 1
                total_images += n
        return {"affected_notes": affected_notes, "total_images": total_images}
    finally:
        conn.close()


def _s(value) -> Optional[str]:
    """Normalise a GSAK text field: '' or None -> None, else stripped string."""
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _f(value) -> Optional[float]:
    """Parse a GSAK numeric-as-text field ('' or None -> None)."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _b(value) -> bool:
    """GSAK booleans are stored as 0/1 integers (or None for old rows)."""
    return bool(value)


# GSAK's "no date": it writes the Unix epoch into a date field that has no
# value (for example Waypoints.cDate). Imported as None (#1349), the same
# value the database Repair clears (#1051).
_GSAK_NO_DATE = datetime(1970, 1, 1)


def _d(value) -> Optional[datetime]:
    """Parse a GSAK date string ('YYYY-MM-DD', optionally followed by a time
    after a space or 'T', with or without fractional seconds). '', a value
    that does not parse and GSAK's 1970-01-01 "no date" give None."""
    parsed = _parse_gsak_date(value)
    return None if parsed == _GSAK_NO_DATE else parsed


# Issue #1464: GSAK stores some dates in ISO form with a 'T' and milliseconds
# (Adventure Labs: '2026-09-11T06:37:31.847'). Date, then an optional time
# 'HH:MM[:SS[.fraction]]' after a space or 'T'. No time zone suffix: GSAK
# dates are local times, and an aware datetime can't be mixed with the naive
# ones. The pattern also keeps out the other forms fromisoformat() accepts
# (ISO week dates such as '2020-W01-1', basic format '20200105').
_GSAK_DATE_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?"
)

# A value that doesn't parse is logged, but only the first few per import:
# a whole database in an unknown format would otherwise log every row.
_UNPARSED_DATE_LOG_LIMIT = 10
_unparsed_dates_logged = 0


def _parse_gsak_date(value) -> Optional[datetime]:
    global _unparsed_dates_logged
    raw = _s(value)
    if raw is None:
        return None
    # Issue #1231: fromisoformat() is ~10x faster than strptime().
    if _GSAK_DATE_RE.fullmatch(raw):
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    # Not zero-padded ('2020-1-5'): strptime still accepts it.
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    if _unparsed_dates_logged < _UNPARSED_DATE_LOG_LIMIT:
        _unparsed_dates_logged += 1
        logger.warning("GSAK import: date %r not recognised, imported as empty", raw)
    return None


def _col(row: sqlite3.Row, name: str):
    """Value of column *name*, or None when this GSAK database has no such
    column (older or partial databases, and the test fixtures)."""
    return row[name] if name in row.keys() else None


def _utc(value) -> Optional[datetime]:
    """A GSAK date/time (local time on the user's computer) as naive UTC."""
    return local_to_utc(_d(value))


# GSAK's Corrected.kType -> UserNote.corrected_source (#1139). Anything else
# (blank, or a value a later GSAK version adds) stays None, "unknown".
_CORRECTED_SOURCE_MAP = {"gui": "user", "macro": "macro", "api": "import"}


def _attribute_name_lookup() -> dict[int, str]:
    """
    Build an ``{attribute_id: English display name}`` map.

    GSAK's ``Attributes`` table only stores ``aId``/``aInc`` — no name text
    (unlike GPX's inline ``<gs:attribute id="..">Name</gs:attribute>``). We
    reuse OpenSAK's own Groundspeak attribute table (``ATTRIBUTES`` in
    ``utils/constants.py``, already the single source of truth used by the
    filter dialog) plus the English language file, rather than hardcoding a
    second copy of the ~70-entry Groundspeak attribute list here.
    """
    from opensak.lang.en import STRINGS as _en_strings

    return {
        attr_id: _en_strings.get(attr_key, str(attr_id))
        for attr_id, attr_key in ATTRIBUTES
    }


class GsakImportResult(ImportResult):
    """ImportResult plus GSAK-specific counters (attributes, corrected coords, logs, notes)."""

    def __init__(self):
        super().__init__()
        self.attributes: int = 0
        self.corrected: int = 0
        self.logs: int = 0
        self.notes: int = 0
        self.note_images_replaced: int = 0
        self.trackables: int = 0
        self.encoding_fallbacks: int = 0
        # Custom fields (#1028), when the companion database is on; else None.
        self.custom_fields: Optional["CustomFieldImportResult"] = None
        # GC codes of the caches written, in GSAK's order.
        self.codes: list[str] = []
        # Overwrite import (#1231): caches the target held before.
        self.cleared: Optional[int] = None

    def __str__(self) -> str:
        base = super().__str__()
        return (base + f"\n  Attributes     : {self.attributes}"
                f"\n  Corrected coords: {self.corrected}"
                f"\n  Logs           : {self.logs}"
                f"\n  Notes          : {self.notes}"
                f"\n  Note images -> placeholders: {self.note_images_replaced}"
                f"\n  Trackables     : {self.trackables}"
                f"\n  Encoding fallbacks (non-UTF-8 fields): {self.encoding_fallbacks}")


def find_gsak_db3_in_zip(path: Path) -> Path:
    """If *path* is a .zip, extract it to a temp dir and locate the
    ``sqlite.db3`` inside (GSAK backups store it in a named subdirectory,
    not at the zip root — e.g. ``Sommerhus/sqlite.db3``). If *path* is
    already a ``.db3``/other file, it's returned unchanged.

    Raises ``ValueError`` if a .zip is given but contains no sqlite.db3.
    Shared by ``scripts/import_gsak.py`` and the GSAK import dialog so both
    behave identically.
    """
    path = Path(path)
    if path.suffix.lower() != ".zip":
        return path

    import tempfile

    entries = list_gsak_backup(path).databases
    if not entries:
        raise ValueError(f"No sqlite.db3 file found inside {path.name}")
    # Only the one database is unpacked — a full GSAK backup easily holds
    # 20+ databases and several GB, which extractall() used to copy to %TEMP%.
    member = entries[0].member
    assert member is not None   # entries listed from a zip always have one
    extract_dir = Path(tempfile.mkdtemp(prefix="gsak_extract_"))
    return extract_gsak_member(path, member, extract_dir)


# ── Multi-database GSAK backups ──────────────────────────────────────────────
#
# A GSAK backup .zip ("File → Backup") holds one folder per GSAK database,
# each with its own ``sqlite.db3`` (e.g. ``Found/sqlite.db3``), plus GSAK's
# settings database ``gsak.db3`` (saved filters etc.) at the root. The folder
# name *is* the GSAK database name, so it doubles as the OpenSAK database
# name the import dialog proposes.

GSAK_CACHE_DB_NAME = "sqlite.db3"
GSAK_SETTINGS_DB_NAME = "gsak.db3"


class GsakBackupDatabase:
    """One GSAK cache database found in a backup (or a single .db3 file)."""

    def __init__(self, name: str, size: int, member: Optional[str] = None,
                 path: Optional[Path] = None):
        self.name = name        # GSAK database name (= folder name)
        self.size = size        # uncompressed size in bytes
        self.member = member    # zip member name, when inside a .zip
        self.path = path        # file on disk, when not inside a .zip

    def __repr__(self) -> str:
        return f"GsakBackupDatabase({self.name!r}, member={self.member!r}, path={self.path!r})"


class GsakBackupContents:
    """What a GSAK backup .zip or a single .db3 file offers for import."""

    def __init__(self, source: Path):
        self.source = source
        self.databases: list[GsakBackupDatabase] = []
        self.settings_member: Optional[str] = None   # gsak.db3 inside the zip
        self.settings_path: Optional[Path] = None    # gsak.db3 on disk

    @property
    def is_zip(self) -> bool:
        return self.source.suffix.lower() == ".zip"

    @property
    def has_settings_db(self) -> bool:
        return self.settings_member is not None or self.settings_path is not None


def _gsak_db_name_for_file(db3_path: Path) -> str:
    """GSAK stores every database as ``<name>/sqlite.db3``: use the folder
    name. Any other file name (a renamed copy) is used as-is, minus suffix."""
    if db3_path.name.lower() == GSAK_CACHE_DB_NAME and db3_path.parent.name:
        return db3_path.parent.name
    return db3_path.stem


def _is_gsak_settings_db(path: Path) -> bool:
    """True when *path* is GSAK's settings database rather than a cache
    database: named gsak.db3, or holding a Settings table but no Caches
    (a renamed copy). Anything unreadable counts as a cache database, so
    the import reports it as before."""
    if path.name.lower() == GSAK_SETTINGS_DB_NAME:
        return True
    if not path.is_file():
        return False
    from contextlib import closing
    try:
        uri = f"file:{path.as_posix()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            tables = {name.lower() for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.Error:
        return False
    return "settings" in tables and "caches" not in tables


def list_gsak_backup(path: Path) -> GsakBackupContents:
    """List the GSAK cache databases (and gsak.db3) in *path* without
    unpacking anything.

    *path* is either a GSAK backup .zip — every ``<folder>/sqlite.db3`` in it
    becomes one entry, named after its folder (a ``sqlite.db3`` at the zip
    root is named after the zip itself) — or a single database file, which
    becomes the only entry. For a single file, a ``gsak.db3`` in the GSAK
    install it belongs to (``<gsak>/data/<name>/sqlite.db3``) is picked up
    too, so its filters can be offered alongside. A single file that is
    gsak.db3 itself lists no databases, only the settings database (#1001).
    """
    path = Path(path)
    contents = GsakBackupContents(path)

    if not contents.is_zip:
        if _is_gsak_settings_db(path):
            # gsak.db3 itself: no caches, only what gsak.db3 offers.
            contents.settings_path = path
            return contents
        size = path.stat().st_size if path.exists() else 0
        contents.databases.append(
            GsakBackupDatabase(_gsak_db_name_for_file(path), size, path=path)
        )
        for candidate in (path.parent.parent / GSAK_SETTINGS_DB_NAME,
                          path.parent.parent.parent / GSAK_SETTINGS_DB_NAME):
            if candidate != path and candidate.is_file():
                contents.settings_path = candidate
                break
        return contents

    import zipfile

    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()

    settings_depth: Optional[int] = None
    for info in infos:
        if info.is_dir():
            continue
        parts = [p for p in info.filename.replace("\\", "/").split("/") if p]
        if not parts:
            continue
        leaf = parts[-1].lower()
        if leaf == GSAK_CACHE_DB_NAME:
            name = parts[-2] if len(parts) > 1 else path.stem
            contents.databases.append(
                GsakBackupDatabase(name, info.file_size, member=info.filename)
            )
        elif leaf == GSAK_SETTINGS_DB_NAME:
            # Prefer the shallowest gsak.db3 — macros never ship one, but a
            # nested copy should never win over the real root one.
            if settings_depth is None or len(parts) < settings_depth:
                contents.settings_member = info.filename
                settings_depth = len(parts)

    contents.databases.sort(key=lambda db: db.name.lower())
    return contents


def list_gsak_folder(path: Path) -> GsakBackupContents:
    """List the GSAK cache databases (and gsak.db3) of a GSAK folder on disk.

    *path* is either a GSAK install / data location (``gsak.db3`` next to a
    ``data`` folder holding ``<name>/sqlite.db3`` — e.g. ``%AppData%\\gsak``),
    its ``data`` folder itself, or the folder of a single database (one
    ``sqlite.db3`` in it). Only those levels are searched, never deeper, so a
    stray copy in some subfolder is not picked up.
    """
    path = Path(path)
    contents = GsakBackupContents(path)
    data_dir = path / "data"
    if (path / GSAK_CACHE_DB_NAME).is_file():
        db_files = [path / GSAK_CACHE_DB_NAME]
        settings_candidates = [path.parent.parent / GSAK_SETTINGS_DB_NAME,
                               path.parent / GSAK_SETTINGS_DB_NAME]
    else:
        base = data_dir if data_dir.is_dir() else path
        db_files = [d / GSAK_CACHE_DB_NAME for d in base.iterdir()
                    if d.is_dir() and (d / GSAK_CACHE_DB_NAME).is_file()]
        settings_candidates = [path / GSAK_SETTINGS_DB_NAME,
                               path.parent / GSAK_SETTINGS_DB_NAME]
    for db3 in db_files:
        contents.databases.append(
            GsakBackupDatabase(db3.parent.name, db3.stat().st_size, path=db3)
        )
    contents.settings_path = next(
        (c for c in settings_candidates if c.is_file()), None
    )
    contents.databases.sort(key=lambda db: db.name.lower())
    return contents


def extract_gsak_member(zip_path: Path, member: str, dest_dir: Path,
                        progress_cb=None) -> Path:
    """Unpack the single zip *member* into *dest_dir* and return its path.

    The file keeps its own base name (``sqlite.db3`` / ``gsak.db3``) and is
    written straight into *dest_dir* — never to a path taken from the zip —
    so a crafted member name can't escape the directory. ``progress_cb`` is
    called with the number of bytes written so far after every chunk.
    """
    import zipfile

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / Path(member.replace("\\", "/")).name
    written = 0
    with zipfile.ZipFile(zip_path) as zf, zf.open(member) as src, open(target, "wb") as dst:
        while chunk := src.read(1024 * 1024):
            dst.write(chunk)
            written += len(chunk)
            if progress_cb is not None:
                progress_cb(written)
    return target


def clear_opensak_cache_data(session: Session) -> int:
    """Delete every cache (and everything hanging off it) from *session*'s
    database — used when the user chose to *overwrite* an existing OpenSAK
    database with a GSAK import rather than merge into it.

    Returns the number of caches removed. Children go first: the foreign
    keys don't cascade on delete.
    """
    from sqlalchemy import delete, func, select

    removed = session.execute(select(func.count()).select_from(Cache)).scalar_one()
    for model in (UserNote, Trackable, Attribute, Log, Waypoint, Cache):
        session.execute(delete(model))
    session.commit()
    return int(removed)


def _open_readonly(
    db_path: Path, fallback_counter: Optional[list[int]] = None
) -> sqlite3.Connection:
    """Open the GSAK database strictly read-only (we never write to it).

    GSAK databases are Windows desktop files and aren't guaranteed to store
    text as UTF-8 — older or rarely-touched fields (e.g. ``SmartName``, part
    of GSAK's "Smart Names" macro feature) may still hold whatever system
    codepage the row was written under, commonly Windows-1252 for Western
    European installs. Python's sqlite3 default text_factory assumes strict
    UTF-8 and raises ``OperationalError`` the moment it hits a byte sequence
    that isn't valid UTF-8 — aborting the *entire* import over a single
    unrelated field OpenSAK doesn't even use, swept in by ``SELECT c.*``
    (issue #529 follow-up, reported by Thomas Bang Christensen).

    We try UTF-8 first (the common, correct case), fall back to cp1252, and
    finally fall back to a replacement-character decode so one oddly-encoded
    legacy field can never abort an otherwise-healthy import.
    """
    def _lenient_text_factory(data: bytes) -> str:
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            if fallback_counter is not None:
                fallback_counter[0] += 1
            try:
                return data.decode("cp1252")
            except UnicodeDecodeError:
                return data.decode("utf-8", errors="replace")

    uri = f"file:{Path(db_path).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.text_factory = _lenient_text_factory
    conn.row_factory = sqlite3.Row
    return conn


def _load_waypoints_by_parent(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """Return ``{parent_gc_code: [waypoint dict, ...]}`` for every child waypoint.

    LEFT JOINs WayMemo since the two tables can drift by a few rows in
    practice (seen on the 12,600-cache sample: 3592 Waypoints vs 3587
    WayMemo rows) — a missing WayMemo row must not drop the waypoint itself.
    """
    cur = conn.execute("""
        SELECT w.cParent, w.cCode, w.cPrefix, w.cName, w.cType,
               w.cLat, w.cLon, w.cByuser, w.cDate, w.cFlag,
               m.cComment, m.cUrl
        FROM Waypoints w
        LEFT JOIN WayMemo m ON w.cParent = m.cParent AND w.cCode = m.cCode
        ORDER BY w.cParent, w.cCode
    """)
    by_parent: dict[str, list[dict]] = {}
    for row in cur.fetchall():
        by_parent.setdefault(row["cParent"], []).append({
            "wp_code":         _s(row["cCode"]),
            "prefix":          _s(row["cPrefix"]) or "",
            "name":            _s(row["cName"]),
            "wp_type":         _s(row["cType"]) or "Waypoint",
            "latitude":        _f(row["cLat"]),
            "longitude":       _f(row["cLon"]),
            "created_by_user": _b(row["cByuser"]),
            "wp_date":         _d(row["cDate"]),
            "wp_flag":         _b(row["cFlag"]),
            "comment":         _s(row["cComment"]),
            "url":             _s(row["cUrl"]),
        })
    return by_parent


def _combine_date_time(date_val, time_val) -> Optional[datetime]:
    """Combine GSAK's separate lDate ('YYYY-MM-DD') and lTime ('HH:MM:SS')
    columns into one datetime. Falls back to midnight if lTime is missing."""
    base = _d(date_val)
    if base is None:
        return None
    raw_time = _s(time_val)
    if raw_time is None:
        return base
    try:
        h, m, sec = (int(p) for p in raw_time.split(":"))
        return base + timedelta(hours=h, minutes=m, seconds=sec)
    except (ValueError, TypeError):
        return base


def _load_logs_by_parent(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """Return ``{parent_gc_code: [log dict, ...]}`` for every log entry.

    LEFT JOINs LogMemo since the two tables can drift by a row or two in
    practice (seen on the 12,600-cache sample: 1,123,992 Logs vs 1,123,991
    LogMemo rows) — a missing LogMemo row must not drop the log itself.
    """
    cur = conn.execute("""
        SELECT l.lParent, l.lLogId, l.lType, l.lBy, l.lDate, l.lTime,
               l.lLat, l.lLon, l.lEncoded, l.lownerid, l.lIsowner,
               m.lText
        FROM Logs l
        LEFT JOIN LogMemo m ON l.lParent = m.lParent AND l.lLogId = m.lLogId
    """)
    by_parent: dict[str, list[dict]] = {}
    for row in cur.fetchall():
        parent = row["lParent"]
        # GSAK's lLogId is only unique *per cache*, not globally (verified:
        # the same lLogId can appear on dozens of different caches — see
        # module docstring). (lParent, lLogId) together is always unique,
        # so that's what we build our globally-unique log_id from.
        by_parent.setdefault(parent, []).append({
            "log_id":       f"{parent}_{row['lLogId']}",
            "log_type":     _s(row["lType"]) or "Note",
            "log_date":     _combine_date_time(row["lDate"], row["lTime"]),
            "finder":       _s(row["lBy"]),
            "finder_id":    _s(row["lownerid"]),
            "latitude":     _f(row["lLat"]),
            "longitude":    _f(row["lLon"]),
            "text_encoded": _b(row["lEncoded"]),
            "logged_by_owner": _b(row["lIsowner"]),
            "text":         _s(row["lText"]),
        })
    return by_parent


def _load_attributes_by_code(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """Return ``{gc_code: [{attribute_id, is_on}, ...]}`` for every cache."""
    cur = conn.execute("SELECT aCode, aId, aInc FROM Attributes")
    by_code: dict[str, list[dict]] = {}
    for row in cur.fetchall():
        by_code.setdefault(row["aCode"], []).append({
            "attribute_id": row["aId"],
            "is_on":        _b(row["aInc"]),
        })
    return by_code


def _load_corrected_by_code(conn: sqlite3.Connection) -> dict[str, dict]:
    """Return ``{gc_code: {corrected_lat, corrected_lon, original_lat, original_lon}}``
    for solved caches.

    Issue #614: GSAK's own ``Caches.Latitude``/``Longitude`` reflect the
    *corrected* position once a cache has been solved — the true original/
    posted coordinates are only preserved in the ``Corrected`` table's
    ``kBeforeLat``/``kBeforeLon`` columns. We deliberately do NOT use
    ``Caches.LatOriginal``/``LonOriginal`` for this even though GSAK's own
    docs describe them as kept "in sync" with kBefore*: a real GSAK test
    database (two solved caches) showed LatOriginal/LonOriginal correctly
    in sync for one cache but left equal to the corrected Latitude/Longitude
    for the other. kBeforeLat/kBeforeLon were correct in both cases (and
    matched the cache's own GSAK-exported GPX for the same cache), so the
    Corrected table is the more reliable source.
    """
    # Issue #1139: kType (how the correction was made) is read when present.
    has_ktype = any(
        r[1] == "kType" for r in conn.execute("PRAGMA table_info(Corrected)")
    )
    cur = conn.execute(f"""
        SELECT kCode, kBeforeLat, kBeforeLon, kAfterLat, kAfterLon
               {", kType" if has_ktype else ""}
        FROM Corrected
    """)
    by_code: dict[str, dict] = {}
    for row in cur.fetchall():
        after_lat, after_lon = _f(row["kAfterLat"]), _f(row["kAfterLon"])
        if after_lat is None or after_lon is None:
            continue
        entry: dict = {"corrected_lat": after_lat, "corrected_lon": after_lon}
        ktype = (_s(row["kType"]) or "").lower() if has_ktype else ""
        entry["corrected_source"] = _CORRECTED_SOURCE_MAP.get(ktype)
        before_lat, before_lon = _f(row["kBeforeLat"]), _f(row["kBeforeLon"])
        if before_lat is not None and before_lon is not None:
            entry["original_lat"] = before_lat
            entry["original_lon"] = before_lon
        by_code[row["kCode"]] = entry
    return by_code


def _row_to_cache_data(row: sqlite3.Row) -> Optional[dict]:
    """Map one joined Caches+CacheMemo row to a Cache-model-shaped dict."""
    gc_code = _s(row["Code"])
    lat, lon = _f(row["Latitude"]), _f(row["Longitude"])
    if not gc_code or lat is None or lon is None:
        return None

    status = _s(row["Status"])
    container = _s(row["Container"]) or "Not chosen"
    container = GSAK_CONTAINER_MAP.get(container, container)

    elevation = _f(row["Elevation"])
    # Issue #794: GSAK's Elevation column is a REAL field that's always
    # numeric (0.0 before an elevation macro has run, or for a genuine
    # sea-level cache) — the two cases were indistinguishable from the
    # value alone, so we were blindly nulling every 0.0 elevation,
    # including real ones. GSAK actually signals "no elevation assigned"
    # via a blank (not NULL) Resolution column instead: Resolution holds
    # either the elevation source's spatial resolution in metres, or the
    # literal text "USER" for a manually entered value, and is left blank
    # when no elevation has been computed. Confirmed against real GSAK
    # data by Mike Wood (lignumaqua), GSAK's own maintainer, in #794.
    if "Resolution" in row.keys():
        resolution = _s(row["Resolution"])
        if elevation is not None and resolution is None:
            elevation = None
    # else: an older/partial GSAK export without a Resolution column at
    # all — we have no signal to distinguish "unset" from a genuine 0.0m
    # elevation, so pass the raw value through unchanged rather than
    # guessing (same don't-guess philosophy as #803).

    raw_type = _s(row["CacheType"]) or ""

    # Issue #803: prefer GSAK's own authoritative ShortHtm/LongHtm flags
    # over guessing from the description text. Fall back to the (improved)
    # tag-detection heuristic only when those columns are entirely absent
    # (older/partial GSAK export) — see _looks_like_html() above.
    short_desc = _s(row["ShortDescription"]) or ""
    long_desc  = _s(row["LongDescription"]) or ""
    if "ShortHtm" in row.keys():
        short_desc_html = _b(row["ShortHtm"])
    else:
        short_desc_html = _looks_like_html(short_desc)
    if "LongHtm" in row.keys():
        long_desc_html = _b(row["LongHtm"])
    else:
        long_desc_html = _looks_like_html(long_desc)

    # ── Issue #472: personal note text, with embedded-image placeholders ────
    raw_note = _s(row["UserNote"])
    note_text: Optional[str] = None
    note_images_replaced = 0
    if raw_note is not None:
        note_text, note_images_replaced = _replace_embedded_images_with_placeholders(raw_note)

    # ── Issue #538: trackables ────────────────────────────────────────────
    trackables = _parse_gsak_trackables(row["TravelBugs"])

    return {
        "gc_code":     gc_code,
        "name":        _s(row["Name"]) or gc_code,
        "cache_type":  GSAK_CACHE_TYPE_MAP.get(raw_type, "Unknown Cache"),
        "container":   container,
        "latitude":    lat,
        "longitude":   lon,
        "difficulty":  _f(row["Difficulty"]),
        "terrain":     _f(row["Terrain"]),
        "placed_by":   _s(row["PlacedBy"]),
        "owner_name":  _s(row["OwnerName"]),
        "owner_id":    _s(row["OwnerId"]),
        "hidden_date": _d(row["PlacedDate"]),
        "last_updated": _d(row["Changed"]),
        "available":   status == _STATUS_AVAILABLE,
        "archived":    status == _STATUS_ARCHIVED or _b(row["Archived"]),
        "country":     _s(row["Country"]),
        "state":       _s(row["State"]),
        "county":      _s(row["County"]),
        "short_description": _s(row["ShortDescription"]),
        "short_desc_html":   short_desc_html,
        "long_description":  _s(row["LongDescription"]),
        "long_desc_html":    long_desc_html,
        # GSAK stores hints already decoded (plain text) — passed straight
        # through. OpenSAK's split_hint() heuristic already auto-detects
        # plain-vs-ROT13 for display, so no re-encoding is needed here.
        "encoded_hints": _s(row["Hints"]),
        "url":           _s(row["Url"]),

        # Personal / status fields GSAK tracks directly on Caches, so no
        # log history is needed to derive them (unlike GPX import).
        "found":          _b(row["Found"]),
        "found_date":     _d(row["FoundByMeDate"]),
        "dnf":            _b(row["DNF"]),
        "dnf_date":       _d(row["DNFDate"]),
        "first_to_find":  _b(row["FTF"]),
        "user_flag":      _b(row["UserFlag"]),
        # Issue #541: GSAK's own $d_IsPremium column ("Geocaching.com member
        # only cache status") was never read here — the GPX importer already
        # handled the equivalent gsak:IsPremium extension element, but the
        # direct-DB path silently dropped it, so every GSAK-DB-imported
        # cache came in as non-premium regardless of the source data.
        "premium_only":   _b(row["IsPremium"]),
        # Issue #830: GSAK does not allow a UserSort value of 0 — when the
        # field is blank in GSAK's UI, the underlying column actually holds
        # 0, not NULL. Treat 0 the same as None/"" so it round-trips as
        # blank instead of surfacing as a literal "0" in OpenSAK.
        "user_sort":      row["UserSort"] if row["UserSort"] not in (None, "", 0) else None,
        "user_data_1":    _s(row["UserData"]),
        "user_data_2":    _s(row["User2"]),
        "user_data_3":    _s(row["User3"]),
        "user_data_4":    _s(row["User4"]),
        "favorite_points": row["FavPoints"] if row["FavPoints"] is not None else None,

        # ── Issue #469 schema additions ──────────────────────────────────
        "gc_note":     _s(row["GcNote"]),
        "elevation":   elevation,
        "color":       _s(row["Color"]),
        "guid":        _s(row["Guid"]),
        "watch":       _b(row["Watch"]),
        "gc_cache_id": _s(row["CacheId"]),

        # GSAK's own "Lock" flag — same concept as our own `locked` (skip
        # overwriting scalar fields on re-import). Only honoured for
        # brand-new caches; an existing OpenSAK-locked cache keeps its own
        # lock regardless of what the source GSAK database says.
        "_gsak_lock": _b(row["Lock"]),

        # ── Issue #472 ────────────────────────────────────────────────────
        "note_text":            note_text,
        "note_images_replaced": note_images_replaced,

        # ── Issue #538 ────────────────────────────────────────────────────
        "trackables": trackables,

        # ── Issue #1139 (#1028 step 2): small columns ──────────────────────
        "last_user_update": _utc(_col(row, "LastUserDate")),
        "macro_flag":       _b(_col(row, "MacroFlag")),
        "macro_sort":       _s(_col(row, "MacroSort")),
        "is_owner":         _b(_col(row, "IsOwner")),
        "symbol":           _s(_col(row, "Symbol")),
        # GSAK's own dates, used instead of the time of this import.
        "_gsak_created":        _utc(_col(row, "Created")),
        "_gsak_last_gpx":       _utc(_col(row, "LastGPXDate")),
        "_gsak_user_note_date": _utc(_col(row, "UserNoteDate")),
    }


_CACHE_JOIN_SQL = """
    SELECT c.*, m.LongDescription, m.ShortDescription, m.Url, m.Hints, m.UserNote,
           m.TravelBugs
    FROM Caches c
    LEFT JOIN CacheMemo m ON c.Code = m.Code
"""


# Scalar listing fields — left untouched on a locked cache (#202).
_LISTING_FIELDS = (
    "name", "cache_type", "container", "latitude", "longitude",
    "difficulty", "terrain", "placed_by", "owner_name", "owner_id",
    "hidden_date", "last_updated", "available", "archived",
    "country", "state", "county",
    "short_description", "short_desc_html",
    "long_description", "long_desc_html",
    "encoded_hints", "url",
    "gc_note", "elevation", "color", "guid", "watch", "gc_cache_id",
)

# Personal/status fields are not subject to the lock — mirrors GPX import
# behaviour, where a re-import can still bring in a newer found/DNF/
# favourite-points state without unlocking the listing data.
_PERSONAL_FIELDS = (
    "found", "found_date", "dnf", "dnf_date", "first_to_find",
    "user_flag", "user_sort", "premium_only",
    "user_data_1", "user_data_2", "user_data_3", "user_data_4",
    "favorite_points",
    # Issue #1139: also the user's / their macros' own data.
    "last_user_update", "macro_flag", "macro_sort", "is_owner", "symbol",
)

_NOTE_FIELDS = ("note", "corrected_lat", "corrected_lon", "is_corrected", "corrected_source", "updated_at")

# One cache of a batch: (data, attr_rows, wpt_rows, log_rows, corrected).
_GsakBatchItem = tuple[dict, list[dict], list[dict], list[dict], Optional[dict]]


def _table(model) -> Table:
    """The Core table of *model* (declarative ``__table__`` is typed as FromClause)."""
    return cast(Table, model.__table__)


class _WrittenCache(NamedTuple):
    """What _write_gsak_batch() stored for one cache, for the result counters."""
    gc_code: str
    cache_id: int
    created: bool
    waypoints: int
    attributes: int
    logs: int
    trackables: int
    corrected: bool
    note: bool
    note_images: int


def _update_by_id(session: Session, table: Table, rows: list[dict]) -> None:
    """UPDATE *table* by primary key, one executemany per distinct set of
    columns. Each row holds ``_id`` plus the columns to set."""
    groups: dict[tuple[str, ...], list[dict]] = {}
    for row in rows:
        groups.setdefault(tuple(sorted(row)), []).append(row)
    for group in groups.values():
        session.execute(table.update().where(table.c.id == bindparam("_id")), group)


def _note_values(data: dict, corrected: Optional[dict]) -> dict:
    """The UserNote columns this import sets for a cache (#469 + #472)."""
    values: dict = {}
    if corrected is not None:
        values["corrected_lat"] = corrected["corrected_lat"]
        values["corrected_lon"] = corrected["corrected_lon"]
        values["is_corrected"] = True
        values["corrected_source"] = corrected.get("corrected_source")
    # Issue #1139: GSAK's UserNoteDate instead of the time of this import.
    if data.get("_gsak_user_note_date") is not None:
        values["updated_at"] = data["_gsak_user_note_date"]
    if data.get("note_text") is not None:
        values["note"] = data["note_text"]
    return values


def _write_gsak_batch(
    session: Session,
    batch: list[_GsakBatchItem],
    attr_names: dict[int, str],
    source_file: str,
    existing_ids: dict[str, int],
    user: tuple[str, str],
    warnings: list[str],
) -> list[_WrittenCache]:
    """
    Insert or update the caches of *batch* from parsed GSAK data.

    Same as the GPX importer's ``_upsert_cache``: Waypoints, Attributes,
    Logs and (as of #538) Trackables are all rebuilt (delete + recreate) on
    every re-import of a given cache.

    Issue #1231: written as a few Core statements per batch (one DELETE per
    child table, one executemany per table) instead of ORM objects flushed
    per cache. On a 150k-cache database the ORM unit of work was 55–60 % of
    the import, and attributes alone went in as a million single-row INSERTs.
    No ORM objects are created here, so nothing lands in the identity map.
    """
    from opensak.utils.utils import count_own_found_logs

    finder_id, username = user
    caches = _table(Cache)

    # ── Existing caches: their lock / imported_at / note, then clear children
    known = [existing_ids[item[0]["gc_code"]] for item in batch
             if item[0]["gc_code"] in existing_ids]
    old_caches: dict[int, Any] = {}
    old_notes: dict[int, Any] = {}
    if known:
        old_caches = {r.id: r for r in session.execute(
            select(caches.c.id, caches.c.locked, caches.c.imported_at)
            .where(caches.c.id.in_(known)))}
    if old_caches:
        ids = list(old_caches)
        for model in (Waypoint, Attribute, Log, Trackable):
            table = _table(model)
            session.execute(table.delete().where(table.c.cache_id.in_(ids)))
        notes = _table(UserNote)
        old_notes = {r.cache_id: r for r in session.execute(
            select(notes.c.id, notes.c.cache_id, *(notes.c[f] for f in _NOTE_FIELDS))
            .where(notes.c.cache_id.in_(ids)))}

    # ── Cache rows + everything derived from the child rows ──────────────────
    new_rows: list[dict] = []
    update_rows: list[dict] = []
    planned: list[tuple] = []
    for data, attr_rows, wpt_rows, log_rows, corrected in batch:
        gc_code = data["gc_code"]
        cid = existing_ids.get(gc_code)
        old = old_caches.get(cid) if cid is not None else None
        row: dict = {}

        # ── Issue #202: Lock a cache ──────────────────────────────────────
        # A locked cache (set in OpenSAK itself, or inherited from GSAK's own
        # Lock flag on first import) keeps its scalar fields untouched.
        if old is None or not old.locked:
            for field in _LISTING_FIELDS:
                row[field] = data.get(field)

            # Issue #614: Caches.Latitude/Longitude reflect the *corrected*
            # position for a solved cache — replace with the true original/
            # posted coordinates from the Corrected table so the primary
            # cache.latitude/longitude always matches the cache's listed
            # location, mirroring how the GPX importer handles GSAK's own
            # LatBeforeCorrect/LonBeforeCorrect extension fields.
            if corrected is not None:
                orig_lat = corrected.get("original_lat")
                orig_lon = corrected.get("original_lon")
                if orig_lat is not None and orig_lon is not None:
                    row["latitude"] = orig_lat
                    row["longitude"] = orig_lon

        for field in _PERSONAL_FIELDS:
            row[field] = data.get(field)
        row["source_file"] = source_file

        # Waypoints
        # Issue #536: dedup by wp_code (GSAK's own per-cache waypoint code,
        # cCode), matching the uq_waypoint_cache_wp_code constraint — not by
        # prefix+name, which real GSAK databases can legitimately repeat across
        # distinct waypoints on the same cache (e.g. several stages a user
        # happened to name identically). A waypoint with no wp_code is never
        # treated as a duplicate of another (mirrors SQL's own NULL-is-distinct
        # behaviour for the unique index) — only a genuine repeated non-empty
        # wp_code is dropped here (query is ORDER BY cCode, so this is
        # deterministic) rather than failing the whole cache's import.
        seen_wpt_codes: set[str] = set()
        waypoints: list[dict] = []
        for w in wpt_rows:
            code = w["wp_code"]
            if code is not None:
                if code in seen_wpt_codes:
                    warnings.append(
                        f"{gc_code}: dropped duplicate waypoint {code!r} "
                        f"(wp_code already used by another waypoint on this cache)"
                    )
                    continue
                seen_wpt_codes.add(code)
            waypoints.append({
                "prefix":          w["prefix"],
                "wp_type":         w["wp_type"],
                "name":            w["name"],
                "comment":         w["comment"],
                "latitude":        w["latitude"],
                "longitude":       w["longitude"],
                "parent_gc_code":  gc_code,
                "wp_code":         w["wp_code"],
                "url":             w["url"],
                "wp_date":         w["wp_date"],
                "created_by_user": w["created_by_user"],
                "wp_flag":         w["wp_flag"],
            })
        row["waypoint_count"] = len(waypoints)

        # ── Issue #538: Trackables ────────────────────────────────────────
        trackables = data.get("trackables", [])
        row["trackable_count"] = len(trackables)

        # Logs
        # log_id is built as f"{gc_code}_{lLogId}" in _load_logs_by_parent,
        # which is verified unique per (parent, lLogId) pair — but guard with a
        # seen-set anyway (defence in depth, e.g. if a future GSAK version's
        # data doesn't hold that invariant) so a collision drops the duplicate
        # instead of crashing the whole cache via the logs.log_id UNIQUE
        # constraint.
        seen_log_ids: set[str] = set()
        log_dates: list[datetime] = []
        logs: list[dict] = []
        for lg in log_rows:
            log_id = lg["log_id"]
            if log_id in seen_log_ids:
                warnings.append(tr("gsak_warn_duplicate_log", gc_code=gc_code, log_id=log_id))
                continue
            seen_log_ids.add(log_id)
            logs.append({
                "log_id":          log_id,
                "log_type":        lg["log_type"],
                "log_date":        lg["log_date"],
                "finder":          lg["finder"],
                "finder_id":       lg["finder_id"],
                "text":            lg["text"],
                "text_encoded":    lg["text_encoded"],
                "latitude":        lg["latitude"],
                "longitude":       lg["longitude"],
                "logged_by_owner": lg["logged_by_owner"],
            })
            if lg["log_date"] is not None:
                log_dates.append(lg["log_date"])

        # ── Issue #87/#186: cached log_count / last_log_date for fast UI display
        row["log_count"] = len(seen_log_ids)
        row["last_log_date"] = max(log_dates) if log_dates else None

        # ── Issue #716: last_found_date (most recent found-type log by ANY
        # finder, unlike found_date which is the current user's own log). GSAK
        # databases carry full log history and log_rows is fully rebuilt each
        # import (not merged like the GPX importer), so this reads directly
        # from log_rows rather than a merged existing_logs set. ─────────────
        found_log_dates = [
            lg["log_date"] for lg in log_rows
            if lg["log_type"] in FOUND_LOG_TYPES and lg["log_date"] is not None
        ]
        row["last_found_date"] = max(found_log_dates) if found_log_dates else None

        # ── Issue #716: last_four_logs (cached summary — logs relationship is
        # not loaded in the grid, same reasoning as last_log_date above) ──────
        _recent = sorted(
            (lg for lg in log_rows if lg["log_date"] is not None),
            key=lambda lg: lg["log_date"], reverse=True,
        )[:4]
        row["last_four_logs"] = "\n".join(
            f"{lg['log_date'].strftime('%Y-%m-%dT%H:%M:%S')}\t{lg['log_type']}\t{lg['finder'] or ''}"
            for lg in _recent
        ) or None

        # ── Issue #716: last_gpx_update — set unconditionally (even for locked
        # caches — it reflects import activity, not listing content, same as
        # source_file above). Issue #1139: GSAK's own LastGPXDate when it has
        # one, so "not refreshed since …" keeps meaning the last real refresh;
        # otherwise the time of this import. Naive UTC either way (#1097). ──
        row["last_gpx_update"] = data.get("_gsak_last_gpx") or utc_now()

        # ── Issue #552: cached count of the user's own found-type logs ──────
        # GSAK databases hold the full log history (unlike a PQ's 5-log
        # window), so this is the most reliable source for the "found N
        # times" count on relocatable/multi-visit caches. See
        # count_own_found_logs() for the finder_id/username matching rules
        # (mirrors found_date/FTF derivation).
        row["found_log_count"] = count_own_found_logs(log_rows, finder_id, username)

        # ── Issue #1139: GSAK's Created is when the cache was first seen. Keep
        # the earlier of it and an existing imported_at, so a cache that was
        # already in OpenSAK before never looks newer than it is. ───────────
        gsak_created = data.get("_gsak_created")
        if old is None:
            row["gc_code"] = gc_code
            # New cache: honour GSAK's own Lock flag as our `locked`.
            row["locked"] = data["_gsak_lock"]
            row["imported_at"] = gsak_created if gsak_created is not None else utc_now()
            new_rows.append(row)
        else:
            row["_id"] = old.id
            if gsak_created is not None:
                current = old.imported_at.replace(tzinfo=None) if old.imported_at else None
                if current is None or gsak_created < current:
                    row["imported_at"] = gsak_created
            update_rows.append(row)

        if data.get("note_images_replaced"):
            warnings.append(
                f"{gc_code}: replaced {data['note_images_replaced']} embedded "
                f"image reference(s) in the personal note with placeholders"
            )
        planned.append((data, old, attr_rows, waypoints, trackables, logs, corrected))

    # ── Write the caches; new ones get their ids back by gc_code ────────────
    # Matched by the unique gc_code rather than by parameter order: SQLite
    # can't guarantee RETURNING order for a multi-row INSERT, so
    # sort_by_parameter_order would make SQLAlchemy insert one row at a time.
    new_ids: dict[str, int] = {}
    if new_rows:
        new_ids = {code: cid for cid, code in session.execute(
            caches.insert().returning(caches.c.id, caches.c.gc_code), new_rows,
        )}
    if update_rows:
        _update_by_id(session, caches, update_rows)

    # ── Children, user notes and the per-cache result ───────────────────────
    attributes: list[dict] = []
    waypoint_rows: list[dict] = []
    trackable_rows: list[dict] = []
    log_rows_all: list[dict] = []
    note_inserts: list[dict] = []
    note_updates: list[dict] = []
    written: list[_WrittenCache] = []
    for data, old, attr_rows, waypoints, trackables, logs, corrected in planned:
        cache_id = old.id if old is not None else new_ids[data["gc_code"]]
        attributes.extend({
            "cache_id":     cache_id,
            "attribute_id": a["attribute_id"],
            "name":         attr_names.get(a["attribute_id"]),
            "is_on":        a["is_on"],
        } for a in attr_rows)
        for w in waypoints:
            w["cache_id"] = cache_id
        waypoint_rows.extend(waypoints)
        trackable_rows.extend({
            "cache_id":      cache_id,
            "name":          t["name"],
            "ref":           t["ref"],
            "tracking_code": t["tracking_code"],
        } for t in trackables)
        for lg in logs:
            lg["cache_id"] = cache_id
        log_rows_all.extend(logs)

        # UserNote: corrected coordinates + personal note text (#469 + #472).
        # Always overwritten on import — same rebuild-every-time policy as
        # Waypoints/Attributes/Logs, per Allan's call that a merge/protect-
        # existing-note strategy isn't worth the complexity for what's mostly a
        # one-time GSAK-to-OpenSAK migration, not a repeated two-way sync.
        has_note = data.get("note_text") is not None
        if corrected is not None or has_note:
            values = _note_values(data, corrected)
            old_note = old_notes.get(cache_id) if old is not None else None
            if old_note is None:
                note_inserts.append({
                    "cache_id":         cache_id,
                    "note":             values.get("note"),
                    "corrected_lat":    values.get("corrected_lat"),
                    "corrected_lon":    values.get("corrected_lon"),
                    "is_corrected":     values.get("is_corrected", False),
                    "corrected_source": values.get("corrected_source"),
                    "updated_at":       values.get("updated_at") or utc_now(),
                })
            else:
                # Only what really changed, as the ORM did: an unchanged note
                # keeps its updated_at; a changed one without a GSAK date
                # gets the time of this import (the column's onupdate).
                changed = {k: v for k, v in values.items() if getattr(old_note, k) != v}
                if changed:
                    changed.setdefault("updated_at", utc_now())
                    changed["_id"] = old_note.id
                    note_updates.append(changed)

        written.append(_WrittenCache(
            gc_code=data["gc_code"], cache_id=cache_id, created=old is None,
            waypoints=len(waypoints), attributes=len(attr_rows), logs=len(logs),
            trackables=len(trackables), corrected=corrected is not None,
            note=has_note, note_images=data.get("note_images_replaced", 0),
        ))

    for model, rows in ((Attribute, attributes), (Waypoint, waypoint_rows),
                        (Trackable, trackable_rows), (Log, log_rows_all)):
        if rows:
            session.execute(_table(model).insert(), rows)
    if note_inserts:
        session.execute(_table(UserNote).insert(), note_inserts)
    if note_updates:
        _update_by_id(session, _table(UserNote), note_updates)

    _restore_last_user_update(
        session, [(w.cache_id, item[0].get("last_user_update")) for w, item in zip(written, batch)]
    )
    return written


def _restore_last_user_update(session: Session, caches: list[tuple[int, Optional[datetime]]]) -> None:
    """Put GSAK's LastUserDate back after the batch is written (#1140).

    Writing the user fields and notes fires the database's last_user_update
    triggers, which stamp "now" — right for an edit, wrong for an import
    that carries the user's own date (or none). Set explicitly afterwards;
    last_user_update is not a column the triggers watch, so this sticks.
    ``caches`` holds ``(cache id, GSAK's LastUserDate)`` pairs."""
    if not caches:
        return
    table = _table(Cache)
    session.execute(
        table.update().where(table.c.id == bindparam("_id")),
        [{"_id": cid, "last_user_update": value} for cid, value in caches],
    )


def _count_written(result: GsakImportResult, written: list[_WrittenCache],
                   existing_ids: dict[str, int]) -> None:
    for w in written:
        if w.created:
            result.created += 1
            existing_ids[w.gc_code] = w.cache_id
        else:
            result.updated += 1
        result.waypoints += w.waypoints
        result.attributes += w.attributes
        result.logs += w.logs
        result.trackables += w.trackables
        if w.corrected:
            result.corrected += 1
        if w.note:
            result.notes += 1
        result.note_images_replaced += w.note_images


def _flush_gsak_batch(
    session: Session,
    batch: list[_GsakBatchItem],
    attr_names: dict[int, str],
    source: str,
    existing_ids: dict[str, int],
    result: GsakImportResult,
    user: tuple[str, str] = ("", ""),
) -> None:
    """Persist a batch under one SAVEPOINT, falling back to per-cache isolation
    on failure — mirrors the GPX importer's ``_flush_cache_batch``. Warnings
    of a batch are only kept once it is written, so a replayed batch doesn't
    report them twice."""
    if not batch:
        return

    sp = session.begin_nested()
    warnings: list[str] = []
    try:
        written = _write_gsak_batch(session, batch, attr_names, source, existing_ids,
                                    user, warnings)
        sp.commit()
    except Exception:
        sp.rollback()
        _flush_gsak_batch_isolated(session, batch, attr_names, source, existing_ids,
                                   result, user)
        return
    result.warnings.extend(warnings)
    _count_written(result, written, existing_ids)


def _flush_gsak_batch_isolated(
    session: Session,
    batch: list[_GsakBatchItem],
    attr_names: dict[int, str],
    source: str,
    existing_ids: dict[str, int],
    result: GsakImportResult,
    user: tuple[str, str] = ("", ""),
) -> None:
    """Replay a batch one cache at a time so a single bad cache only skips itself."""
    for item in batch:
        cell = session.begin_nested()
        warnings: list[str] = []
        try:
            written = _write_gsak_batch(session, [item], attr_names, source, existing_ids,
                                        user, warnings)
            cell.commit()
        except Exception as e:
            cell.rollback()
            result.errors.append(_db_error(item[0], source, e))
            result.skipped += 1
            continue
        result.warnings.extend(warnings)
        _count_written(result, written, existing_ids)


def import_gsak_db(
    db_path: Path,
    session: Session,
    progress_cb=None,
    batch_size: int = 200,
    settings_db: Optional[Path] = None,
    scratch: bool = False,
    custom_fields: bool = True,
) -> GsakImportResult:
    """
    Import a GSAK ``sqlite.db3`` file directly into OpenSAK (scope:
    Caches/CacheMemo/Corrected/Waypoints/WayMemo/Attributes/Logs/Trackables).

    Parameters
    ----------
    db_path : Path
        Path to the GSAK ``sqlite.db3`` file (opened strictly read-only).
    session : Session
        OpenSAK's own SQLAlchemy session to import into.
    progress_cb : callable, optional
        Called as ``progress_cb(done, total)`` after each batch.
    batch_size : int
        Caches per SAVEPOINT batch (see :func:`_flush_gsak_batch`).
    settings_db : Path, optional
        GSAK's ``gsak.db3``, for the definitions of global custom fields.
        Custom fields are imported only while the ``companion-db`` feature
        flag is on (importer/gsak_custom_fields.py).
    scratch : bool
        The target is a new file that is thrown away if the import fails
        (importer/gsak_replace.py): no durability while writing it.
    custom_fields : bool
        False leaves the custom fields to the caller (gsak_replace.py imports
        them only once the new file is in place).
    """
    global _unparsed_dates_logged
    _unparsed_dates_logged = 0
    result = GsakImportResult()
    db_path = Path(db_path)

    if not db_path.exists():
        result.errors.append(tr("gsak_err_db_not_found", path=db_path))
        return result

    try:
        fallback_counter = [0]
        conn = _open_readonly(db_path, fallback_counter)
    except sqlite3.Error as e:
        result.errors.append(tr("gsak_err_cannot_open", error=e))
        return result

    # Issue #1231: the GSAK tables are loaded into millions of dicts that stay
    # alive until the end, and every full garbage collection walked them all
    # again for nothing (~60 s on a 150k-cache database). So no collection
    # while loading, then the loaded data is frozen (never scanned again) and
    # collection resumes for what each batch leaves behind — switching it
    # off for the whole import let that pile up (+1.7 GB peak memory).
    gc_was_enabled = gc.isenabled()
    gc.disable()
    frozen = False
    try:
        from opensak.gui.settings import get_settings
        _sett = get_settings()
        user = (_sett.gc_finder_id, _sett.gc_username)

        total = conn.execute("SELECT COUNT(*) FROM Caches").fetchone()[0]
        wpts_by_parent = _load_waypoints_by_parent(conn)
        attrs_by_code = _load_attributes_by_code(conn)
        corrected_by_code = _load_corrected_by_code(conn)
        logs_by_parent = _load_logs_by_parent(conn)
        attr_names = _attribute_name_lookup()

        existing_ids = _load_existing_gc_map(session)
        gc.freeze()
        frozen = True
        if gc_was_enabled:
            gc.enable()
        _enter_bulk_import_pragmas(session)
        if scratch:
            # Journal in memory (savepoint rollbacks still work, unlike
            # journal_mode=OFF) and no fsync: a crash only loses a file that
            # gets deleted anyway. _exit_bulk_import_pragmas restores
            # synchronous; the connection is disposed with its engine.
            session.execute(text("PRAGMA journal_mode=MEMORY"))
            session.execute(text("PRAGMA synchronous=OFF"))
            session.commit()

        batch: list[_GsakBatchItem] = []
        codes: list[str] = []
        done = 0
        source = str(db_path)

        cur = conn.execute(_CACHE_JOIN_SQL)
        for row in cur:
            data = _row_to_cache_data(row)
            done += 1
            if data is None:
                result.skipped += 1
                result.warnings.append(tr("gsak_warn_skipped_row", row=done))
            else:
                gc_code = data["gc_code"]
                codes.append(gc_code)
                batch.append((
                    data,
                    attrs_by_code.get(gc_code, []),
                    wpts_by_parent.get(gc_code, []),
                    logs_by_parent.get(gc_code, []),
                    corrected_by_code.get(gc_code),
                ))
                if len(batch) >= batch_size:
                    _flush_gsak_batch(session, batch, attr_names, source, existing_ids, result,
                                      user)
                    session.commit()
                    batch = []

            if progress_cb is not None and (done % 50 == 0 or done == total):
                progress_cb(done, total)

        if batch:
            _flush_gsak_batch(session, batch, attr_names, source, existing_ids, result, user)
            session.commit()

        result.codes = codes
        if flags.companion_db and custom_fields:
            target = session.get_bind().engine.url.database
            if target:
                _import_custom_fields(conn, Path(target), codes, settings_db, result)

    finally:
        _exit_bulk_import_pragmas(session)
        conn.close()
        if frozen:
            gc.unfreeze()
        if gc_was_enabled:
            gc.enable()

    result.encoding_fallbacks = fallback_counter[0]
    return result


def _import_custom_fields(conn: sqlite3.Connection, target: Path, codes: list[str],
                          settings_db: Optional[Path], result: GsakImportResult) -> None:
    """Custom fields into the target's companion database, after the caches
    are committed. A failure is reported; the caches stay imported."""
    from opensak.db.companion import CompanionError
    from opensak.db.custom_fields import CustomFieldError
    from opensak.importer.gsak_custom_fields import import_custom_fields

    try:
        result.custom_fields = import_custom_fields(conn, target, codes, settings_db)
    except (sqlite3.Error, OSError, CompanionError, CustomFieldError) as exc:
        logger.warning("GSAK import: custom fields not imported", exc_info=True)
        result.errors.append(f"Custom fields not imported: {exc}")
        return
    result.warnings.extend(result.custom_fields.messages)
