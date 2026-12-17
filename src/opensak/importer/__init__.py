"""
src/opensak/importer/__init__.py — GPX + LOC importer for OpenSAK.

Supports:
- Single .gpx files (Groundspeak/Pocket Query format, GPX 1.0)
- Pocket Query .zip files (main GPX + companion -wpts.gpx file)
- .loc files (basic geocaching format with coordinates only)
- Duplicate handling: upserts existing caches by gc_code
- Windows \r\n line endings handled transparently by lxml
"""

from __future__ import annotations

import logging
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from lxml import etree
from sqlalchemy.orm import Session
import tempfile

from opensak.db.models import Attribute, Cache, Log, Trackable, UserNote, Waypoint
from opensak.utils.log_dates import is_own_log, log_calendar_midnight
from opensak.export.gpx_content import (
    is_corrected_final_wp, is_extra_info_log, is_user_note_log, normalize_note,
)
from opensak.importer.gpx_import_settings import FOUND_SYMBOL

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection, Engine

    from opensak.importer.gpx_import_settings import GpxImportOptions

logger = logging.getLogger(__name__)


# ── XML namespace map used by Groundspeak Pocket Queries ─────────────────────
# Primary namespace map — uses /1/0/1 (newer PQ files)
NS = {
    "gpx": "http://www.topografix.com/GPX/1/0",
    "gs":  "http://www.groundspeak.com/cache/1/0/1",
}

# Older PQ files (including My Finds) use /1/0 without the trailing /1
_GS_NAMESPACES = [
    "http://www.groundspeak.com/cache/1/0/1",
    "http://www.groundspeak.com/cache/1/0",
]

# GSAK custom namespace — used in GPX files exported from GSAK
_GSAK_NAMESPACES = [
    "http://www.gsak.net/xmlv1/6",
    "http://www.gsak.net/xmlv1/5",
    "http://www.gsak.net/xmlv1/4",
]


def _make_ns(gs_uri: str) -> dict:
    """Return a namespace dict with the given Groundspeak URI."""
    return {"gpx": "http://www.topografix.com/GPX/1/0", "gs": gs_uri}


def _text(element, xpath: str, ns: dict = NS) -> Optional[str]:
    """Return stripped text of first XPath match, or None."""
    if element is None:
        return None
    nodes = element.xpath(xpath, namespaces=ns)
    if nodes:
        val = nodes[0] if isinstance(nodes[0], str) else nodes[0].text
        return val.strip() if val and val.strip() else None
    return None


def _float(element, xpath: str, ns: dict = NS) -> Optional[float]:
    """Return float of first XPath match, or None."""
    val = _text(element, xpath, ns)
    try:
        return float(val) if val is not None else None
    except ValueError:
        return None


def _bool_attr(element, xpath: str, ns: dict = NS) -> bool:
    """Return bool from an attribute value like 'True'/'False'."""
    if element is None:
        return False
    nodes = element.xpath(xpath, namespaces=ns)
    if nodes:
        return str(nodes[0]).strip().lower() == "true"
    return False


def _parse_gsak_date(raw: Optional[str]) -> Optional[datetime]:
    """Parse a GSAK extension date such as <gsak:UserFound>2026-06-04</...>
    (date only, GSAK's own calendar date). Returned as a naive midnight
    datetime, as the GSAK database importer stores FoundByMeDate. Empty or
    unparseable text gives None."""
    raw = (raw or "").strip()
    if len(raw) < 10:
        return None
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _parse_datetime(raw: Optional[str]) -> Optional[datetime]:
    """Parse ISO 8601 datetime strings from GPX files into UTC datetimes.

    Geocaching.com's own GPX exports use a bare or 'Z'-suffixed timestamp
    ("2026-03-16T00:00:00Z"), which the old strptime-only version below
    handled fine. Third-party generators such as Project-GC instead emit an
    explicit numeric UTC offset ("2026-03-16T00:00:00+00:00") — none of the
    strptime patterns match that, so the whole field silently came back as
    None (issue #617, e.g. hidden_date and log dates disappearing on
    import). Try the offset-aware ISO 8601 parse first and convert properly
    to UTC; fall back to the older strptime patterns for anything else.
    """
    if not raw:
        return None
    raw = raw.strip()

    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc)
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass

    raw = raw.rstrip("Z")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


# ── Illegal-character sanitizing reader ───────────────────────────────────────

# XML 1.0 forbids some characters even as character references, but GPX
# generators emit them anyway — e.g. geocaching.com descriptions pasted from
# Word carry ``font-family:&#xFFFF;``. lxml then rejects the whole file with
# "xmlParseCharRef: invalid xmlChar value 65535". Strip them before parsing.
_CHAR_REF_RE = re.compile(rb"&#(?:x([0-9A-Fa-f]+)|([0-9]+));")
# Raw C0 controls (never part of a UTF-8 multibyte sequence) and raw U+FFFE/U+FFFF.
_RAW_ILLEGAL_RE = re.compile(rb"[\x00-\x08\x0B\x0C\x0E-\x1F]|\xEF\xBF[\xBE\xBF]")
# A character reference longer than this is not held back across chunk borders.
_MAX_CHAR_REF_LEN = 32


def _is_xml_char(cp: int) -> bool:
    return (
        cp in (0x9, 0xA, 0xD)
        or 0x20 <= cp <= 0xD7FF
        or 0xE000 <= cp <= 0xFFFD
        or 0x10000 <= cp <= 0x10FFFF
    )


def _drop_illegal_char_ref(m: re.Match) -> bytes:
    hex_digits, dec_digits = m.groups()
    cp = int(hex_digits, 16) if hex_digits else int(dec_digits)
    return m.group(0) if _is_xml_char(cp) else b""


def _sanitize_xml_bytes(data: bytes) -> bytes:
    return _RAW_ILLEGAL_RE.sub(b"", _CHAR_REF_RE.sub(_drop_illegal_char_ref, data))


def _incomplete_tail_start(buf: bytes) -> int:
    """Index where a possibly unfinished char ref / U+FFFx sequence begins."""
    cut = len(buf)
    amp = buf.rfind(b"&", max(0, cut - _MAX_CHAR_REF_LEN))
    if amp != -1 and b";" not in buf[amp:]:
        cut = amp
    if buf.endswith(b"\xef\xbf"):
        cut = min(cut, len(buf) - 2)
    elif buf.endswith(b"\xef"):
        cut = min(cut, len(buf) - 1)
    return cut


class _SanitizedXmlReader:
    """Binary file-like object that strips XML-illegal characters while streaming.

    Reads in chunks so iterparse keeps its flat memory profile; a partial
    character reference at a chunk border is held back until the next chunk.
    UTF-16 files (BOM or NUL bytes up front) are passed through untouched,
    since byte-level filtering would corrupt them.
    """

    def __init__(self, path: Path, chunk_size: int = 1 << 16):
        self._fh = open(path, "rb")
        self._chunk_size = chunk_size
        self._pending = b""   # sanitized, but may end in an unfinished sequence
        self._ready = b""     # sanitized and safe to hand out
        self._eof = False
        head = self._fh.peek(4)[:4]
        self._passthrough = head.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in head

    def _fill(self) -> bool:
        if self._eof:
            return False
        chunk = self._fh.read(self._chunk_size)
        if not chunk:
            self._eof = True
            self._ready += _sanitize_xml_bytes(self._pending)
            self._pending = b""
            return False
        buf = _sanitize_xml_bytes(self._pending + chunk)
        cut = _incomplete_tail_start(buf)
        self._ready += buf[:cut]
        self._pending = buf[cut:]
        return True

    def read(self, size: int = -1) -> bytes:
        if self._passthrough:
            return self._fh.read(size)
        if size is None or size < 0:
            while self._fill():
                pass
            data, self._ready = self._ready, b""
            return data
        while len(self._ready) < size and self._fill():
            pass
        data, self._ready = self._ready[:size], self._ready[size:]
        return data

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> "_SanitizedXmlReader":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _iterparse(path: Path, **kwargs):
    """etree.iterparse over a sanitized stream; the file closes with the generator."""
    with _SanitizedXmlReader(path) as src:
        yield from etree.iterparse(src, **kwargs)


def _parse_xml(path: Path):
    """etree.parse over a sanitized stream."""
    with _SanitizedXmlReader(path) as src:
        return etree.parse(src)


# ── Companion file detector ───────────────────────────────────────────────────

def _is_companion_gpx(path: Path) -> bool:
    """Return True if the GPX contains only extra waypoints, not cache entries.

    Reads up to the first <wpt> element only — fast enough to call at dialog
    time without blocking the UI.  A companion file has wpt entries with
    type "Waypoint|…"; a main cache GPX has type "Geocache|…" or a
    Groundspeak cache extension block.
    """
    try:
        for _, elem in _iterparse(path, events=("end",), tag=None):
            if etree.QName(elem).localname != "wpt":
                elem.clear()
                continue
            gpx_ns = {"gpx": etree.QName(elem).namespace or NS["gpx"]}
            type_raw = _text(elem, "gpx:type", gpx_ns) or ""
            if type_raw.startswith("Geocache"):
                return False
            for gs_uri in _GS_NAMESPACES:
                if elem.find(f".//{{{gs_uri}}}cache") is not None:
                    return False
            # First wpt is not a cache entry — companion file
            return True
    except Exception:
        pass
    return False


# ── Waypoint (extra) parser ───────────────────────────────────────────────────

def _parse_extra_waypoints(tree) -> dict[str, list[dict]]:
    """
    Parse a -wpts.gpx companion file.

    Returns a dict keyed by GC code (derived from waypoint name prefix rules):
      - Waypoint names like '04BDQBF' → GC prefix is 'GC' + name[2:]  → 'GCBDQBF'
      - But Groundspeak actually stores the parent GC code in <desc> or we
        derive it from the numeric prefix + remaining chars.

    In practice the companion file does NOT embed the parent GC code directly.
    The link is: wpt <n> characters from position 2 onward == gc_code chars
    from position 2 onward.  E.g. '04BDQBF'[2:] == 'BDQBF', parent == 'GC??BDQBF'
    — but the exact digits differ.

    The reliable approach: build a lookup by the suffix (chars [2:]) and match
    against caches in the DB after import.  We store the raw name here and
    resolve during DB write.
    """
    result: dict[str, list[dict]] = {}  # keyed by wpt_suffix (name[2:])

    root = tree.getroot()
    # Strip default namespace for plain XPath
    ns = {"gpx": root.nsmap.get(None, "http://www.topografix.com/GPX/1/0")}

    for wpt in root.findall("{%s}wpt" % ns["gpx"]):
        name_el = (
            wpt.find("{%s}n" % ns["gpx"]) or
            wpt.find("{%s}name" % ns["gpx"])
        )
        name = name_el.text.strip() if name_el is not None and name_el.text else ""
        if len(name) < 3:
            continue

        suffix = name[2:]   # e.g. 'BDQBF' from '04BDQBF'

        desc_el = wpt.find("{%s}desc" % ns["gpx"])
        cmt_el  = wpt.find("{%s}cmt" % ns["gpx"])
        type_el = wpt.find("{%s}type" % ns["gpx"])

        wp_type_raw = type_el.text.strip() if type_el is not None and type_el.text else ""
        wp_type = wp_type_raw.split("|")[-1] if "|" in wp_type_raw else wp_type_raw

        entry = {
            "prefix":      name[:2],
            "name":        name,
            "wp_type":     wp_type,
            "description": desc_el.text.strip() if desc_el is not None and desc_el.text else None,
            "comment":     cmt_el.text.strip()  if cmt_el  is not None and cmt_el.text  else None,
            "latitude":    float(wpt.get("lat")) if wpt.get("lat") else None,
            "longitude":   float(wpt.get("lon")) if wpt.get("lon") else None,
        }
        result.setdefault(suffix, []).append(entry)

    return result


# ── GSAK fields (#1169) ───────────────────────────────────────────────────────

def _gpx_creator(path: Path) -> Optional[str]:
    """The creator attribute of a GPX file's root element, or None (#1169:
    tells GSAK's files from OpenSAK's own, see _parse_wpt())."""
    events = _iterparse(path, events=("start",))
    try:
        for _event, elem in events:
            return elem.get("creator")
    except Exception:
        return None
    finally:
        events.close()   # closes the file now, not when collected
    return None


def _creator_rules(creator: Optional[str]) -> Optional[bool]:
    """Whether a file by *creator* gets GSAK's rules (#766): True for
    GSAK, False for OpenSAK's own export, None when the creator doesn't
    say (no creator, or another program) and the GSAK fields decide."""
    name = (creator or "").strip().lower()
    if name.startswith("gsak"):
        return True
    if name.startswith("opensak"):
        return False
    return None


# One line of gsak:CustomData: Custom_Start:<name>:Custom_Data:<value>:Custom_End.
# The value may hold ":" (a time like 12:30) and line breaks; it ends at the
# ":Custom_End" closing its line.
_CUSTOM_LINE = re.compile(
    r"Custom_Start:([^:\r\n]*):Custom_Data:(.*?):Custom_End[ \t]*(?=\r?\n|$)", re.S,
)
# GSAK's first CustomData line is its cCode column, the cache's GC code.
_CUSTOM_CODE_NAME = "ccode"


def parse_custom_data(text: Optional[str]) -> dict[str, str]:
    """The fields of a gsak:CustomData text as {name: value} (#1169), in
    the file's order, values as written. GSAK's cCode line is left out."""
    result: dict[str, str] = {}
    for match in _CUSTOM_LINE.finditer(text or ""):
        name = match.group(1).strip()
        if name and name.lower() != _CUSTOM_CODE_NAME:
            result[name] = match.group(2).replace("\r\n", "\n")
    return result


def _gsak_flag(ext, tag: str) -> Optional[bool]:
    """A true/false GSAK field, None when the file doesn't have it."""
    el = ext.find(tag)
    if el is None or not el.text or not el.text.strip():
        return None
    return el.text.strip().lower() == "true"


# ── Main cache parser ─────────────────────────────────────────────────────────

def _parse_wpt(
    wpt_el,
    creator: Optional[str] = None,
    found_symbol: str = FOUND_SYMBOL,
    decode_html: bool = False,
) -> Optional[dict]:
    """
    Parse a single <wpt> element from a Pocket Query GPX file.
    Returns a dict of fields ready to construct/update a Cache, or None on error.
    *creator* is the file's <gpx creator> (see _creator_rules()).

    #1415, GSAK's "Found symbol": a <sym> equal to *found_symbol* (case and
    surrounding blanks ignored) marks the cache as found by me.
    #1415, GSAK's "Decode HTML entities": with *decode_html*, HTML entities
    left in the name, placed by and owner (``&amp;``, ``&#39;``, ``&eacute;``
    — some sources encode them twice, so the XML parser leaves one level)
    are decoded.
    """
    try:
        lat = float(wpt_el.get("lat"))
        lon = float(wpt_el.get("lon"))
    except (TypeError, ValueError):
        return None

    # Use the file's actual GPX namespace (1/0 for Pocket Queries, 1/1 for
    # OpenSAK's own export and many third-party tools) so the gpx: lookups match.
    gpx_ns = {"gpx": etree.QName(wpt_el).namespace or NS["gpx"]}

    # GC code: <name> in newer PQ files, <n> in older format
    gc_code = (
        _text(wpt_el, "gpx:name", gpx_ns) or
        _text(wpt_el, "gpx:n", gpx_ns)
    )
    if not gc_code:
        return None

    # Cache type from <type>Geocache|Traditional Cache</type>. A real GSAK
    # GPX export appends a trailing "|Found" segment for caches the account
    # owner has personally marked as found, e.g.
    # <type>Geocache|Traditional Cache|Found</type> — confirmed against a
    # real GSAK-exported before/after pair from Allyn56 (issue #766). Strip
    # that segment off before deriving the cache type, so it isn't mistaken
    # for the cache type itself.
    type_raw = _text(wpt_el, "gpx:type", gpx_ns) or ""
    _type_parts = [p.strip() for p in type_raw.split("|")] if type_raw else []
    type_says_found = bool(_type_parts) and _type_parts[-1].lower() == "found"
    if type_says_found:
        _type_parts = _type_parts[:-1]
    cache_type_full = _type_parts[-1] if len(_type_parts) > 1 else type_raw.split("|")[0].strip()

    # Accept GC codes (standard caches) unconditionally, and any other code
    # (including LC / Adventure Lab / lab2gpx prefixes such as LB, LA, etc.)
    # only when the type field actually identifies it as a Geocache.
    #
    # Issue #741: lab2gpx reuses the LC-prefix for BOTH the lab cache itself
    # AND its individual stage waypoints (e.g. <type>Waypoint|Parking Area</type>,
    # <type>Waypoint|Virtual Stage</type>). Those stage entries have no
    # <groundspeak:cache> block, so previously they slipped past this check,
    # were treated as caches, and crashed downstream when gs_cache was None.
    # They should fall through to _parse_extra_wpt() as ordinary waypoints.
    # #454: with a waypoint name template an export writes its own <name>
    # (e.g. "%drop2%con1"); gsak:Code still holds the cache's code, so a
    # geocache is identified by it when the file has one.
    if type_raw.startswith("Geocache"):
        for gsak_uri in _GSAK_NAMESPACES:
            gsak_code = (wpt_el.findtext(f".//{{{gsak_uri}}}wptExtension/{{{gsak_uri}}}Code")
                         or "").strip()
            if gsak_code:
                gc_code = gsak_code
                break

    if not gc_code.startswith("GC"):
        if not type_raw.startswith("Geocache"):
            return None

    hidden_raw = _text(wpt_el, "gpx:time", gpx_ns)

    # ── Found by me — detekteret via <sym>Geocache Found</sym> ELLER via
    # <type>...|Found</type> ─────────────────────────────────────────────
    # Groundspeak/GC.com Pocket Query sætter sym til "Geocache Found" for
    # caches fundet af PQ-ejeren. GSAK bruger IKKE den konvention i sin egen
    # GPX-eksport — <sym> afspejler der altid bare cache-type-ikonet uanset
    # found-status — men tilføjer i stedet et "|Found"-segment til <type>
    # (se type_says_found ovenfor). Begge signaler er lige autoritative og
    # kræver ikke at gc_username/gc_finder_id er sat i Settings, da de er
    # eksplicitte "jeg har fundet denne" markører fra selve kilde-værktøjet
    # — bekræftet mod et ægte GSAK before/after-eksportpar fra Allyn56
    # (issue #766).
    sym_raw = _text(wpt_el, "gpx:sym", gpx_ns)
    sym = sym_raw or ""
    wanted_sym = (found_symbol or FOUND_SYMBOL).strip().lower()
    found_by_me = sym.strip().lower() == wanted_sym or type_says_found

    # ── Groundspeak extension block ───────────────────────────────────────────
    # Detect which Groundspeak namespace this file actually uses (/1/0 or /1/0/1)
    # groundspeak:cache sits directly under <wpt> in GPX 1.0 Pocket Queries but
    # inside an <extensions> wrapper in GPX 1.1 (incl. OpenSAK's own export), so
    # search descendants rather than only direct children.
    gs_cache = None
    active_ns = NS  # default
    for gs_uri in _GS_NAMESPACES:
        gs_cache = wpt_el.find(f".//{{{gs_uri}}}cache")
        if gs_cache is not None:
            active_ns = _make_ns(gs_uri)
            break

    gs_id        = gs_cache.get("id")                    if gs_cache is not None else None
    available    = _bool_attr(gs_cache, "@available")    if gs_cache is not None else True
    archived     = _bool_attr(gs_cache, "@archived")     if gs_cache is not None else False

    name         = _text(gs_cache, "gs:name",              active_ns) or _text(wpt_el, "gpx:urlname", gpx_ns) or gc_code
    placed_by    = _text(gs_cache, "gs:placed_by",         active_ns)
    owner        = _text(gs_cache, "gs:owner",             active_ns)
    if decode_html:   # #1415
        name = _decode_entities(name) or gc_code
        placed_by = _decode_entities(placed_by)
        owner = _decode_entities(owner)
    owner_id     = gs_cache.find("gs:owner", active_ns).get("id") if gs_cache is not None and gs_cache.find("gs:owner", active_ns) is not None else None
    cache_type   = _text(gs_cache, "gs:type",              active_ns) or cache_type_full
    if cache_type.lower() in ("gps adventures maze exhibit", "gps adventures exhibit"):
        cache_type = "GPS Adventures Maze"
    # Issue #591 / #756: Community Celebration Events (a limited-run
    # program, May 2020 - Dec 2021) never got their own value in
    # Groundspeak's machine-readable <groundspeak:type> field. #591
    # originally assumed geocaching.com's GPX always exports these as
    # plain "Event Cache", detected only via "Community Celebration
    # Event" appearing in the free-text cache name. Real-world exports
    # (#756) show geocaching.com actually uses the raw type string
    # "Lost and Found Event Caches" for these — a legacy internal name
    # unrelated to the cache's public name (confirmed against 88 CCE
    # caches, only 16 of which mention "CCE"/"community celebration" in
    # the name at all). That raw type is unambiguous on its own, so it's
    # matched directly; the #591 name-text fallback is kept as a
    # secondary check in case a different export path still uses plain
    # "Event Cache" for some CCE caches.
    elif cache_type.lower() == "lost and found event caches":
        cache_type = "Community Celebration Event"
    elif cache_type == "Event Cache" and "community celebration event" in name.lower():
        cache_type = "Community Celebration Event"
    container    = _text(gs_cache, "gs:container",         active_ns)
    difficulty   = _float(gs_cache, "gs:difficulty",       active_ns)
    terrain      = _float(gs_cache, "gs:terrain",          active_ns)
    country      = _text(gs_cache, "gs:country",           active_ns)
    state        = _text(gs_cache, "gs:state",             active_ns)
    county       = _text(gs_cache, "gs:county",            active_ns)
    short_desc   = _text(gs_cache, "gs:short_description", active_ns)
    long_desc    = _text(gs_cache, "gs:long_description",  active_ns)
    hints        = _text(gs_cache, "gs:encoded_hints",     active_ns)

    short_html = False
    long_html  = False
    if gs_cache is not None:
        sd_el = gs_cache.find("gs:short_description", active_ns)
        ld_el = gs_cache.find("gs:long_description",  active_ns)
        if sd_el is not None:
            short_html = (sd_el.get("html", "False").lower() == "true")
        if ld_el is not None:
            long_html  = (ld_el.get("html", "False").lower() == "true")

    # ── Attributes ────────────────────────────────────────────────────────────
    attributes = []
    if gs_cache is not None:
        for attr_el in gs_cache.findall("gs:attributes/gs:attribute", active_ns):
            try:
                attr_id = int(attr_el.get("id", 0))
                is_on   = attr_el.get("inc", "1") == "1"
                attr_name = attr_el.text.strip() if attr_el.text else ""
                attributes.append({"attribute_id": attr_id, "name": attr_name, "is_on": is_on})
            except (ValueError, AttributeError):
                continue

    # ── Logs ─────────────────────────────────────────────────────────────────
    logs = []
    if gs_cache is not None:
        for log_el in gs_cache.findall("gs:logs/gs:log", active_ns):
            log_id   = log_el.get("id")
            log_type = _text(log_el, "gs:type",   active_ns)
            log_date = _parse_datetime(_text(log_el, "gs:date", active_ns))
            finder   = _text(log_el, "gs:finder", active_ns)
            finder_el = log_el.find("gs:finder", active_ns)
            finder_id = finder_el.get("id") if finder_el is not None else None
            text_el  = log_el.find("gs:text", active_ns)
            log_text = text_el.text.strip() if text_el is not None and text_el.text else None
            encoded  = (text_el.get("encoded", "False").lower() == "true") if text_el is not None else False

            # #454: the extra-info log of an OpenSAK export is not a log —
            # left out here, so it never counts for found or log dates.
            if log_type and not is_extra_info_log(log_id, finder):
                logs.append({
                    "log_id":       log_id,
                    "log_type":     log_type,
                    "log_date":     log_date,
                    "finder":       finder,
                    "finder_id":    finder_id,
                    "text":         log_text,
                    "text_encoded": encoded,
                })

    # ── Issue #766 continued (Allyn56 round-trip testing): detect genuine
    # GSAK-origin files ────────────────────────────────────────────────────
    # Real-world testing shows GSAK's own GPX/GGZ export does NOT reliably
    # set sym="Geocache Found" for found caches the way the GC.com Pocket
    # Query convention does — <sym> from a genuine GSAK export still just
    # reflects the cache TYPE icon (e.g. "Geocache", "Multi-cache"),
    # regardless of found state. So for a file that actually came from GSAK,
    # <sym> can't be trusted as a "not found" signal either, and the
    # sym-is-absent guard below (which exists to protect OpenSAK's own
    # re-exports) wrongly blocks the log-based fallback.
    #
    # #1169: the file's <gpx creator> says it first: "GSAK" gets GSAK's
    # rules, "OpenSAK" OpenSAK's — OpenSAK's own export writes GSAK's full
    # field set too now (UserFlag and the rest), so the fields alone can't
    # tell the two apart any more.
    #
    # For a file whose creator doesn't say (none, or another program), the
    # fields decide, as before: the presence of any of GSAK's per-cache
    # fields (parsed a little further down for issue #269/#521/#129/#73)
    # marks a wpt from GSAK, as opposed to a raw geocaching.com Pocket
    # Query, which never has them. <gsak:UserNote> and <gsak:UserFound>
    # (#1145) stay out of _GSAK_ONLY_TAGS: older OpenSAK exports write them.
    _GSAK_ONLY_TAGS = (
        "UserFlag", "FirstToFind", "UserSort", "IsPremium",
        "UserData", "User2", "User3", "User4", "FavPoints", "County",
        "LatN", "LongE", "LatBeforeCorrect", "LonBeforeCorrect",
    )
    by_creator = _creator_rules(creator)
    is_gsak_source = bool(by_creator)
    # Issue #1416: in a file straight from geocaching.com (a Pocket Query,
    # creator "Groundspeak Pocket Query" / "Groundspeak, Inc.") a log stamped
    # 00:00:00 UTC is a real time, not a bare date — see log_dates.py.
    from_groundspeak = (creator or "").strip().lower().startswith("groundspeak")
    if by_creator is None:
        for gsak_uri in _GSAK_NAMESPACES:
            _gsak_ext_probe = wpt_el.find(f".//{{{gsak_uri}}}wptExtension")
            if _gsak_ext_probe is not None and any(
                _gsak_ext_probe.find(f"{{{gsak_uri}}}{tag}") is not None
                for tag in _GSAK_ONLY_TAGS
            ):
                is_gsak_source = True
                break

    # ── Issue #766: found-by-me fallback via log list ───────────────────────
    # sym="Geocache Found" is the Groundspeak/GC.com Pocket Query convention,
    # but not every source GPX is guaranteed to set it. Fall back to checking
    # the log list for the configured user's own found-type log, using the
    # same finder_id/username matching rules already used for
    # found_date/FTF derivation further down — so found status is detected
    # regardless of which convention the source tool follows.
    #
    # The fallback runs when <sym> is entirely ABSENT from the wpt, OR when
    # the wpt is confirmed GSAK-origin (see is_gsak_source above), since in
    # that case <sym> is known not to encode found state at all. For any
    # other case where <sym> IS present, it's trusted as authoritative
    # either way — including for "not found". This matters because
    # OpenSAK's own export always writes a <sym> (see garmin.py) reflecting
    # the current found state, but never deletes old found-type Log rows
    # when a cache is manually unmarked as found (a deliberate choice — see
    # cache_table.py's Mark as Not Found handler, to avoid destroying real
    # imported log history). Without this guard, a cache that was unmarked
    # but still has a stale found-type log would be incorrectly resurrected
    # as found on any GPX round-trip.
    if not found_by_me and (sym_raw is None or is_gsak_source) and logs:
        from opensak.gui.settings import get_settings
        _sett = get_settings()
        _gc_username  = (_sett.gc_username  or "").strip().lower()
        _gc_finder_id = (_sett.gc_finder_id or "").strip()
        if _gc_finder_id or _gc_username:
            found_by_me = any(
                lg.get("log_type") in FOUND_LOG_TYPES
                and (
                    (_gc_finder_id and str(lg.get("finder_id", "")).strip() == _gc_finder_id)
                    or (_gc_username and (lg.get("finder") or "").strip().lower() == _gc_username)
                )
                for lg in logs
            )

    # ── Trackables ────────────────────────────────────────────────────────────
    trackables = []
    if gs_cache is not None:
        for tb_el in gs_cache.findall("gs:travelbugs/gs:travelbug", active_ns):
            trackables.append({
                "ref":  tb_el.get("ref"),
                "name": _text(tb_el, "gs:name", NS),
                # #700: the numeric trackable id, kept in tracking_code
                # like the GSAK database import does.
                "tracking_code": tb_el.get("id") or None,
            })

    # ── GSAK extensions (issue #58, #129, #73) ────────────────────────────────
    # GSAK exports extra data inside <gsak:wptExtension>.
    #
    # GSAK supports two CC export formats depending on version:
    #
    # Format A — older GSAK versions:
    #   <gsak:LatN>   — corrected latitude  (decimal degrees)
    #   <gsak:LongE>  — corrected longitude (decimal degrees)
    #   The <wpt lat lon> attributes contain the ORIGINAL coordinates.
    #
    # Format B — newer GSAK versions (confirmed from RigaCC.gpx export):
    #   <gsak:LatBeforeCorrect>  — original latitude  (decimal degrees)
    #   <gsak:LonBeforeCorrect>  — original longitude (decimal degrees)
    #   The <wpt lat lon> attributes contain the CORRECTED coordinates.
    #   LatBeforeCorrect is only present when CC has been set in GSAK.
    #
    # We detect Format B first (LatBeforeCorrect present and differs from wpt),
    # then fall back to Format A (LatN/LongE).
    gsak_ftf: Optional[bool] = None
    gsak_corrected_lat: Optional[float] = None
    gsak_corrected_lon: Optional[float] = None
    gsak_original_lat: Optional[float] = None
    gsak_original_lon: Optional[float] = None

    # ── Issue #269: remaining GSAK "standard" waypoint extension fields ───────
    # These mirror GSAK's own per-cache user fields (UserFlag, UserSort,
    # UserData/User2-4, IsPremium, FavPoints). All are optional and only
    # present when the GPX was exported FROM GSAK itself (not from a raw
    # geocaching.com Pocket Query) — so None here simply means "not GSAK".
    gsak_user_flag: Optional[bool] = None
    gsak_is_premium: Optional[bool] = None
    gsak_user_sort: Optional[int] = None
    gsak_user_data_1: Optional[str] = None
    gsak_user_data_2: Optional[str] = None
    gsak_user_data_3: Optional[str] = None
    gsak_user_data_4: Optional[str] = None
    gsak_fav_points: Optional[int] = None
    gsak_user_note: Optional[str] = None
    # Issue #1145: GSAK's found-by-me date (<gsak:UserFound>, "YYYY-MM-DD").
    # Written by GSAK and by OpenSAK's own export (garmin.py).
    gsak_user_found: Optional[datetime] = None

    # Issue #521: the official Groundspeak GPX schema has no <county> element
    # at all (only country/state) — GSAK adds its own <gsak:County> inside
    # wptExtension to fill that gap. Only present when the GPX was exported
    # FROM GSAK with "Include GSAK fields" checked.
    gsak_county: Optional[str] = None

    # #1169: the rest of GSAK's fields, written by GSAK and by OpenSAK's own
    # export (option "Include GSAK fields"). None = not in the file.
    gsak_lock: Optional[bool] = None
    gsak_dnf: Optional[bool] = None
    gsak_dnf_date: Optional[datetime] = None
    gsak_watch: Optional[bool] = None
    gsak_gc_note: Optional[str] = None
    gsak_guid: Optional[str] = None
    gsak_custom: Optional[dict[str, str]] = None

    for gsak_uri in _GSAK_NAMESPACES:
        # Search descendants: gsak:wptExtension may be a direct <wpt> child (GSAK
        # format) or nested inside <extensions> (OpenSAK GPX 1.1 export).
        gsak_ext = wpt_el.find(f".//{{{gsak_uri}}}wptExtension")
        if gsak_ext is not None:
            gsak_lock = _gsak_flag(gsak_ext, f"{{{gsak_uri}}}Lock")
            gsak_dnf = _gsak_flag(gsak_ext, f"{{{gsak_uri}}}DNF")
            gsak_watch = _gsak_flag(gsak_ext, f"{{{gsak_uri}}}Watch")
            gsak_dnf_date = _parse_gsak_date(gsak_ext.findtext(f"{{{gsak_uri}}}DNFDate"))
            gc_note_text = (gsak_ext.findtext(f"{{{gsak_uri}}}GcNote") or "").strip()
            gsak_gc_note = gc_note_text or None
            guid_text = (gsak_ext.findtext(f"{{{gsak_uri}}}Guid") or "").strip()
            gsak_guid = guid_text or None
            custom_el = gsak_ext.find(f"{{{gsak_uri}}}CustomData")
            if custom_el is not None:
                gsak_custom = parse_custom_data(custom_el.text)

            ftf_el = gsak_ext.find(f"{{{gsak_uri}}}FirstToFind")
            if ftf_el is not None and ftf_el.text:
                gsak_ftf = ftf_el.text.strip().lower() == "true"

            flag_el = gsak_ext.find(f"{{{gsak_uri}}}UserFlag")
            if flag_el is not None and flag_el.text:
                gsak_user_flag = flag_el.text.strip().lower() == "true"

            premium_el = gsak_ext.find(f"{{{gsak_uri}}}IsPremium")
            if premium_el is not None and premium_el.text:
                gsak_is_premium = premium_el.text.strip().lower() == "true"

            sort_el = gsak_ext.find(f"{{{gsak_uri}}}UserSort")
            if sort_el is not None and sort_el.text:
                try:
                    parsed_user_sort = int(sort_el.text.strip())
                except ValueError:
                    pass
                else:
                    # Issue #830: GSAK does not allow a UserSort value of 0
                    # — a blank field in GSAK's UI is exported as "0" in
                    # this extension element, not omitted. Treat 0 as
                    # "no value" so it round-trips as blank in OpenSAK.
                    if parsed_user_sort != 0:
                        gsak_user_sort = parsed_user_sort

            ud1_el = gsak_ext.find(f"{{{gsak_uri}}}UserData")
            if ud1_el is not None and ud1_el.text and ud1_el.text.strip():
                gsak_user_data_1 = ud1_el.text.strip()

            ud2_el = gsak_ext.find(f"{{{gsak_uri}}}User2")
            if ud2_el is not None and ud2_el.text and ud2_el.text.strip():
                gsak_user_data_2 = ud2_el.text.strip()

            ud3_el = gsak_ext.find(f"{{{gsak_uri}}}User3")
            if ud3_el is not None and ud3_el.text and ud3_el.text.strip():
                gsak_user_data_3 = ud3_el.text.strip()

            ud4_el = gsak_ext.find(f"{{{gsak_uri}}}User4")
            if ud4_el is not None and ud4_el.text and ud4_el.text.strip():
                gsak_user_data_4 = ud4_el.text.strip()

            # FavPoints: only trustworthy when GSAK itself pulled it from the
            # Geocaching.com API — but if it's present in the GPX, GSAK has
            # already done that work for us, so we take it as-is.
            fav_el = gsak_ext.find(f"{{{gsak_uri}}}FavPoints")
            if fav_el is not None and fav_el.text:
                try:
                    gsak_fav_points = int(fav_el.text.strip())
                except ValueError:
                    pass

            note_el = gsak_ext.find(f"{{{gsak_uri}}}UserNote")
            if note_el is not None and note_el.text and note_el.text.strip():
                gsak_user_note = note_el.text.strip()

            gsak_user_found = _parse_gsak_date(
                gsak_ext.findtext(f"{{{gsak_uri}}}UserFound")
            )

            county_el = gsak_ext.find(f"{{{gsak_uri}}}County")
            if county_el is not None and county_el.text and county_el.text.strip():
                gsak_county = county_el.text.strip()

            # Format B: LatBeforeCorrect/LonBeforeCorrect (newer GSAK)
            # The mere PRESENCE of LatBeforeCorrect means CC has been set in GSAK —
            # even when the corrected coords equal the original (e.g. user marks a
            # cache as "want to find" without changing the location).
            before_lat_el = gsak_ext.find(f"{{{gsak_uri}}}LatBeforeCorrect")
            before_lon_el = gsak_ext.find(f"{{{gsak_uri}}}LonBeforeCorrect")
            if before_lat_el is not None and before_lon_el is not None:
                try:
                    orig_lat = float(before_lat_el.text.strip())
                    orig_lon = float(before_lon_el.text.strip())
                    # wpt lat/lon are the corrected coordinates
                    gsak_corrected_lat = lat
                    gsak_corrected_lon = lon
                    # Only store originals if they actually differ from corrected
                    # (if same, no need to overwrite cache.latitude/longitude)
                    if abs(orig_lat - lat) > 1e-6 or abs(orig_lon - lon) > 1e-6:
                        gsak_original_lat = orig_lat
                        gsak_original_lon = orig_lon
                except (ValueError, AttributeError):
                    pass

            # Format A: LatN/LongE (older GSAK) — only if Format B didn't fire
            if gsak_corrected_lat is None:
                lat_el = gsak_ext.find(f"{{{gsak_uri}}}LatN")
                lon_el = gsak_ext.find(f"{{{gsak_uri}}}LongE")
                if lat_el is not None and lon_el is not None:
                    try:
                        parsed_lat = float(lat_el.text.strip())
                        parsed_lon = float(lon_el.text.strip())
                        # GSAK writes 0.0/0.0 when no corrected coords are set
                        if parsed_lat != 0.0 or parsed_lon != 0.0:
                            gsak_corrected_lat = parsed_lat
                            gsak_corrected_lon = parsed_lon
                    except (ValueError, AttributeError):
                        pass
            break

    return {
        "gc_code":           gc_code,
        "gc_cache_id":       gs_id,
        "name":              name,
        "cache_type":        cache_type,
        "container":         container,
        "latitude":          lat,
        "longitude":         lon,
        "difficulty":        difficulty,
        "terrain":           terrain,
        "placed_by":         placed_by,
        "owner_name":        owner,
        "owner_id":          owner_id,
        "hidden_date":       _parse_datetime(hidden_raw),
        "available":         available,
        "archived":          archived,
        "country":           country,
        "state":             state,
        "county":            county or gsak_county,
        "short_description": short_desc,
        "short_desc_html":   short_html,
        "long_description":  long_desc,
        "long_desc_html":    long_html,
        "encoded_hints":     hints,
        "attributes":        attributes,
        "logs":              logs,
        "trackables":        trackables,
        "gsak_ftf":          gsak_ftf,
        "gsak_corrected_lat": gsak_corrected_lat,
        "gsak_corrected_lon": gsak_corrected_lon,
        "gsak_original_lat": gsak_original_lat,
        "gsak_original_lon": gsak_original_lon,
        "gsak_user_flag":    gsak_user_flag,
        "gsak_is_premium":   gsak_is_premium,
        "gsak_user_sort":    gsak_user_sort,
        "gsak_user_data_1":  gsak_user_data_1,
        "gsak_user_data_2":  gsak_user_data_2,
        "gsak_user_data_3":  gsak_user_data_3,
        "gsak_user_data_4":  gsak_user_data_4,
        "gsak_fav_points":   gsak_fav_points,
        "gsak_user_note":    gsak_user_note,
        "gsak_user_found":   gsak_user_found,
        "gsak_lock":         gsak_lock,
        "gsak_dnf":          gsak_dnf,
        "gsak_dnf_date":     gsak_dnf_date,
        "gsak_watch":        gsak_watch,
        "gsak_gc_note":      gsak_gc_note,
        "gsak_guid":         gsak_guid,
        "gsak_custom":       gsak_custom,
        "found_by_me":       found_by_me,
        "midnight_is_date":  not from_groundspeak,
        # Issue #1140: the waypoint symbol as given (GSAK's Symbol column).
        "symbol":            sym_raw.strip() if sym_raw and sym_raw.strip() else None,
    }


def _decode_entities(value: Optional[str]) -> Optional[str]:
    """#1415: *value* with its HTML entities decoded (None stays None)."""
    if not value:
        return value
    import html
    return html.unescape(value).strip() or None


def _parse_options(options: "Optional[GpxImportOptions]") -> dict:
    """#1415: the keyword arguments of _parse_wpt() for *options*."""
    if options is None:
        return {}
    return {"found_symbol": options.found_symbol, "decode_html": options.decode_html}


# ── Extra waypoint parser (GSAK single-file GPX) ─────────────────────────────

from opensak.utils.constants import KNOWN_PREFIXES as _KNOWN_PREFIXES
from opensak.utils.constants import KNOWN_SINGLE_PREFIXES as _KNOWN_SINGLE_PREFIXES
from opensak.utils.constants import FOUND_LOG_TYPES
from opensak.utils.constants import FTF_TAG_PATTERN
from opensak.lang import tr


def _parse_extra_wpt(wpt_el) -> Optional[dict]:
    """Parse a non-GC <wpt> as an extra waypoint (parking, stage, etc.)."""
    try:
        lat = float(wpt_el.get("lat"))
        lon = float(wpt_el.get("lon"))
    except (TypeError, ValueError):
        return None

    gpx_ns = {"gpx": etree.QName(wpt_el).namespace or NS["gpx"]}

    raw_name = (
        _text(wpt_el, "gpx:name", gpx_ns) or
        _text(wpt_el, "gpx:n",    gpx_ns) or ""
    )
    if len(raw_name) < 2:
        return None

    # #1169: GSAK's child fields (written by GSAK and OpenSAK's export):
    # the parent's GC code, made by the user (Child_ByGSAK) and the
    # waypoint's flag. None = not in the file.
    parent: Optional[str] = None
    created_by_user: Optional[bool] = None
    wp_flag: Optional[bool] = None
    for gsak_uri in _GSAK_NAMESPACES:
        gsak_ext = wpt_el.find(f".//{{{gsak_uri}}}wptExtension")
        if gsak_ext is not None:
            parent = (gsak_ext.findtext(f"{{{gsak_uri}}}Parent") or "").strip() or None
            created_by_user = _gsak_flag(gsak_ext, f"{{{gsak_uri}}}Child_ByGSAK")
            wp_flag = _gsak_flag(gsak_ext, f"{{{gsak_uri}}}Child_Flag")
            break
    parent_suffix = parent[2:] if parent and len(parent) > 2 else ""

    # Forsøg 2-bogstavs prefix først, derefter 1-bogstavs med tal (P0, P1, 01, 02 osv.)
    if parent_suffix and len(raw_name) > len(parent_suffix) \
            and raw_name.upper().endswith(parent_suffix.upper()):
        # #1169: the file names the parent, so the code splits there, also
        # for codes the prefix rules below cut in the wrong place (GSAK's
        # "FLBQT2B" would become F + LBQT2B and miss its cache GCBQT2B).
        prefix = raw_name[:len(raw_name) - len(parent_suffix)]
        suffix = parent_suffix
        wp_type_fallback = _KNOWN_PREFIXES.get(
            prefix.upper(), _KNOWN_SINGLE_PREFIXES.get(prefix[:1].upper(), "Waypoint"))
    elif len(raw_name) >= 3 and raw_name[:2].upper() in _KNOWN_PREFIXES:
        # Kendt 2-bogstavs prefix: PK, FN, TH osv.
        prefix = raw_name[:2].upper()
        suffix = raw_name[2:]
        wp_type_fallback = _KNOWN_PREFIXES[prefix]
    elif raw_name[0].upper() in _KNOWN_SINGLE_PREFIXES and len(raw_name) >= 2:
        # Single bogstav + suffix: T27A2JF, V363R36 osv.
        # Men kun hvis andet tegn ikke er et tal (P0, P1 håndteres nedenfor)
        if not raw_name[1].isdigit():
            prefix = raw_name[0].upper()
            suffix = raw_name[1:]
            wp_type_fallback = _KNOWN_SINGLE_PREFIXES[prefix]
        else:
            # Bogstav + tal prefix: P0, P1, P2, T0, T1, R0, R1 osv.
            # Brug type-feltet til at bestemme wp_type
            prefix = raw_name[:2].upper()
            suffix = raw_name[2:]
            # Map første bogstav til type via single-prefix map
            wp_type_fallback = _KNOWN_SINGLE_PREFIXES.get(raw_name[0].upper(), "Waypoint")
    elif raw_name[:2].isdigit() and len(raw_name) >= 3:
        # Rent numerisk prefix: 01, 02, 03 osv. — brug type-feltet
        prefix = raw_name[:2]
        suffix = raw_name[2:]
        wp_type_fallback = "Waypoint"
    else:
        # Ukendt prefix-format — tjek om type-feltet angiver et gyldigt waypoint-type
        # Eksempler: 'JJ28J63' type='Waypoint|Final Location'
        # Suffix er altid de sidste 6 tegn (Groundspeak standard)
        type_raw_check = _text(wpt_el, "gpx:type", gpx_ns) or ""
        if "|" in type_raw_check and type_raw_check.startswith("Waypoint"):
            # Acceptér som waypoint med generisk prefix
            prefix = raw_name[:2].upper()
            suffix = raw_name[-6:] if len(raw_name) >= 6 else raw_name
            wp_type_fallback = type_raw_check.split("|")[-1].strip()
        else:
            return None

    type_raw = _text(wpt_el, "gpx:type", gpx_ns) or ""
    if "|" in type_raw:
        wp_type = type_raw.split("|")[-1].strip()
    elif type_raw:
        wp_type = type_raw
    else:
        wp_type = wp_type_fallback

    desc    = _text(wpt_el, "gpx:desc",    gpx_ns)
    comment = _text(wpt_el, "gpx:cmt",     gpx_ns)
    name    = _text(wpt_el, "gpx:urlname", gpx_ns) or desc or raw_name

    # #1303: the Final Location an OpenSAK export adds at the corrected
    # coordinates isn't a real waypoint: skipped, like the extra-info log.
    if is_corrected_final_wp(wp_type, comment):
        return None

    return {
        "prefix":      prefix,
        "suffix":      suffix,
        "wp_type":     wp_type,
        "name":        name,
        "description": desc,
        "comment":     comment,
        "latitude":    lat,
        "longitude":   lon,
        "created_by_user": created_by_user,
        "wp_flag":     wp_flag,
    }


def _note_unmatched(unmatched: Optional[list[str]], suffix: str, wps: list) -> None:
    """Issue #648: add the codes of waypoints with no cache (prefix + suffix,
    e.g. "PK2345") to *unmatched*, when the caller collects them."""
    if unmatched is not None:
        unmatched.extend(f"{wp.get('prefix') or ''}{suffix}" for wp in wps)


# Issue #648: how many waypoint codes the warning names as examples.
_UNMATCHED_EXAMPLES = 5


def _report_unmatched_wpts(result: "ImportResult", codes: list[str]) -> None:
    """Issue #648: warn when waypoints were skipped because their caches are
    not in the database, e.g. a -wpts.gpx imported without its cache GPX.
    Before, such an import ended as a silent success with all counts at 0."""
    if not codes:
        return
    unique = sorted(set(codes))
    examples = ", ".join(unique[:_UNMATCHED_EXAMPLES])
    if len(unique) > _UNMATCHED_EXAMPLES:
        examples += ", …"
    result.warnings.append(tr("import_wpts_without_cache", count=len(codes), codes=examples))


# #1388: a user waypoint kept by an import, by its cache and prefix.
_UserWaypoints = dict[tuple[int, str], int]


def _delete_file_waypoints(session: Session, cache_ids: list[int]) -> _UserWaypoints:
    """#1388: delete the waypoints of *cache_ids* that came from a file and keep
    the user-created ones (waypoint dialog, macros, GSAK's Child_ByGSAK), as
    GSAK does. Before, an import deleted all of them.

    Returns the kept waypoints as ``{(cache_id, PREFIX): waypoint id}``, so a
    file that carries one of them back updates it (see
    :func:`_add_file_waypoint`) instead of adding a duplicate.
    """
    kept: _UserWaypoints = {}
    for i in range(0, len(cache_ids), 500):
        chunk = cache_ids[i:i + 500]
        session.query(Waypoint).filter(
            Waypoint.cache_id.in_(chunk),
            Waypoint.created_by_user.is_(False),
        ).delete(synchronize_session=False)
        for wid, cid, prefix in session.query(
            Waypoint.id, Waypoint.cache_id, Waypoint.prefix
        ).filter(Waypoint.cache_id.in_(chunk)).order_by(Waypoint.id):
            kept.setdefault((cid, (prefix or "").upper()), wid)
    session.flush()
    return kept


def _add_file_waypoint(session: Session, cache_id: int, parent_gc: Optional[str],
                       wp: dict, kept: _UserWaypoints) -> None:
    """Add a waypoint parsed from a file to *cache_id*.

    #1388: a user waypoint the file carries back (``gsak:Child_ByGSAK``, as
    OpenSAK's and GSAK's exports write it) updates the kept user waypoint with
    the same prefix on that cache instead of adding a duplicate.
    """
    created_by_user = bool(wp.get("created_by_user"))
    fields = dict(
        prefix=wp["prefix"],
        wp_type=wp["wp_type"],
        name=wp["name"],
        description=wp["description"],
        comment=wp["comment"],
        latitude=wp["latitude"],
        longitude=wp["longitude"],
        # #1169: GSAK's Child_ByGSAK / Child_Flag when the file has them.
        wp_flag=bool(wp.get("wp_flag")),
    )
    if created_by_user:
        wid = kept.get((cache_id, (wp["prefix"] or "").upper()))
        existing = session.get(Waypoint, wid) if wid is not None else None
        if existing is not None:
            for key, value in fields.items():
                setattr(existing, key, value)
            return
    session.add(Waypoint(
        cache_id=cache_id,
        parent_gc_code=parent_gc,
        created_by_user=created_by_user,
        **fields,
    ))


def _insert_extra_wpts(session: Session, extra_wpts: list, commit_every: int = 500,
                       unmatched: Optional[list[str]] = None,
                       keep_ids: Optional[set[int]] = None) -> int:
    """Insert/update extra (inline) waypoints.

    Issue #648: waypoints whose cache isn't in the database are skipped; their
    codes are added to *unmatched* so the import can say so. #1415: the
    waypoints of the caches in *keep_ids* are left as they are.

    Builds one suffix→cache_id lookup in RAM to avoid a LIKE query per waypoint,
    and deletes all stale waypoints for the affected caches in a single batched
    ``DELETE ... WHERE cache_id IN (...)`` rather than one fetch-sync DELETE per
    suffix. Commits to disk every *commit_every* caches to keep RAM flat.
    """
    # Build suffix→cache_id and suffix→gc_code once.
    suffix_to_cache_id: dict[str, int] = {}
    suffix_to_gc_code: dict[str, str] = {}
    for cid, gc_code in session.query(Cache.id, Cache.gc_code):
        if gc_code and len(gc_code) > 2:
            suffix_to_cache_id[gc_code[2:]] = cid
            suffix_to_gc_code[gc_code[2:]] = gc_code

    # Group waypoints per suffix.
    wpts_by_suffix: dict[str, list] = {}
    for wp in extra_wpts:
        if keep_ids and suffix_to_cache_id.get(wp["suffix"]) in keep_ids:
            continue
        wpts_by_suffix.setdefault(wp["suffix"], []).append(wp)

    # One batched delete of every affected cache's stale waypoints, chunked to
    # stay under SQLite's bound-parameter limit. #1388: user waypoints stay.
    target_ids = list({
        suffix_to_cache_id[s] for s in wpts_by_suffix if s in suffix_to_cache_id
    })
    kept = _delete_file_waypoints(session, target_ids)

    count = 0
    batch = 0
    for suffix, wps in wpts_by_suffix.items():
        cache_id = suffix_to_cache_id.get(suffix)
        if cache_id is None:
            _note_unmatched(unmatched, suffix, wps)
            continue

        parent_gc = suffix_to_gc_code.get(suffix)
        for wp in wps:
            _add_file_waypoint(session, cache_id, parent_gc, wp, kept)
            count += 1

        batch += 1
        if batch % commit_every == 0:
            session.commit()
            session.expunge_all()

    session.commit()

    # Refresh waypoint_count for every affected cache in one SQL pass.
    if target_ids:
        for i in range(0, len(target_ids), 500):
            chunk = target_ids[i:i + 500]
            placeholders = ", ".join(str(cid) for cid in chunk)
            session.execute(_sa_text(f"""
                UPDATE caches
                SET waypoint_count = (
                    SELECT COUNT(*) FROM waypoints WHERE waypoints.cache_id = caches.id
                )
                WHERE id IN ({placeholders})
            """))
        session.commit()

    return count


# ── LOC parser ────────────────────────────────────────────────────────────────

def _parse_loc_waypoint(wpt_el) -> Optional[dict]:
    """
    Parse a single <waypoint> element from a .loc file.

    .loc files only contain GC code, name, and coordinates.
    All other fields are set to None/defaults.
    """
    name_el = wpt_el.find("name")
    if name_el is None:
        return None

    gc_code = name_el.get("id", "").strip()
    if not gc_code.startswith("GC"):
        return None

    # Cache display name is the CDATA text content of <name>
    cache_name = name_el.text.strip() if name_el.text else gc_code

    coord_el = wpt_el.find("coord")
    if coord_el is None:
        return None

    try:
        lat = float(coord_el.get("lat"))
        lon = float(coord_el.get("lon"))
    except (TypeError, ValueError):
        return None

    return {
        "gc_code":           gc_code,
        "gc_cache_id":       None,   # .loc files carry no Groundspeak data
        "name":              cache_name,
        "cache_type":        "Traditional Cache",   # .loc has no type info
        "container":         None,
        "latitude":          lat,
        "longitude":         lon,
        "difficulty":        None,
        "terrain":           None,
        "placed_by":         None,
        "owner_name":        None,
        "owner_id":          None,
        "hidden_date":       None,
        "available":         True,
        "archived":          False,
        "country":           None,
        "state":             None,
        "short_description": None,
        "short_desc_html":   False,
        "long_description":  None,
        "long_desc_html":    False,
        "encoded_hints":     None,
        "attributes":        [],
        "logs":              [],
        "trackables":        [],
    }


# ── DB upsert ─────────────────────────────────────────────────────────────────

def _bind_of(session) -> "Engine | Connection | None":
    """Engine of *session* so an internal session opens on the same database;
    None (= the active database) when no real Session was passed."""
    return session.get_bind() if isinstance(session, Session) else None


def _load_existing_gc_map(session: Session) -> dict[str, int]:
    """Return ``{gc_code: cache.id}`` for every cache already in the database.

    Loaded once at the start of an import so :func:`_upsert_cache` can tell new
    from existing caches without a ``SELECT`` per row. Only two indexed columns
    are fetched, so this is a single light scan even on a large database.
    """
    return {gc: cid for gc, cid in session.query(Cache.gc_code, Cache.id)}


from sqlalchemy import text as _sa_text


def _enter_bulk_import_pragmas(session: Session) -> None:
    """Relax SQLite durability on the import connection for speed.

    With WAL enabled the database defaults to ``synchronous=FULL``, which fsyncs
    on every batch commit — the dominant cost of a large import. ``NORMAL`` under
    WAL is crash-safe (it can only lose the last transaction on an OS/power loss,
    never corrupt the file) and removes those fsyncs. A larger page cache cuts
    B-tree page churn while thousands of rows are inserted.

    Issue #1231: no automatic WAL checkpoints either. By default SQLite copies
    the WAL back into the database whenever it passes 1000 pages, with an
    fsync each time — hundreds of times in a large import (58 s of a 119 s
    re-import of 150k caches). :func:`_exit_bulk_import_pragmas` checkpoints
    once instead (9 s). Meanwhile the WAL grows to roughly the size of what
    was written.

    These are connection-level settings and the connection is pooled and reused,
    so :func:`_exit_bulk_import_pragmas` MUST restore them once the import ends.
    """
    session.execute(_sa_text("PRAGMA synchronous=NORMAL"))
    session.execute(_sa_text("PRAGMA cache_size=-65536"))  # ~64 MB page cache
    session.execute(_sa_text("PRAGMA wal_autocheckpoint=0"))
    session.commit()


def _exit_bulk_import_pragmas(session: Session) -> None:
    """Restore full durability on the import connection (see above).

    Called from the importer's ``finally`` block, so the session may have just
    committed or been rolled back. We roll back first to guarantee a clean state,
    then re-apply the defaults; any failure here is swallowed so it never masks a
    real import error. The WAL is checkpointed and truncated here, so it
    doesn't stay at the size of the whole import on the still-open
    connection of the active database.
    """
    try:
        session.rollback()
        session.execute(_sa_text("PRAGMA synchronous=FULL"))
        session.execute(_sa_text("PRAGMA cache_size=-2000"))  # SQLite default
        session.execute(_sa_text("PRAGMA wal_autocheckpoint=1000"))  # SQLite default
        session.commit()
        session.execute(_sa_text("PRAGMA wal_checkpoint(TRUNCATE)"))
        session.commit()
    except Exception:
        pass


def _log_content_key(
    log_date: Optional[datetime], log_type: Optional[str],
    finder: Optional[str], text: Optional[str],
) -> tuple:
    """What identifies a log that has no gc.com id (#1373): its date (as
    naive UTC, the way SQLite returns it), type, finder and text (with the
    line ends and whitespace an export and re-import may change)."""
    if log_date is not None and log_date.tzinfo is not None:
        log_date = log_date.astimezone(timezone.utc).replace(tzinfo=None)
    return (log_date, (log_type or "").strip(), (finder or "").strip(), normalize_note(text))


# #1415, "Lock fields": the Cache columns of each name in
# gpx_import_settings.LOCKABLE_FIELDS that _upsert_cache() writes from the
# file. "attributes" and "trackables" are handled on their own.
LOCKED_FIELD_COLUMNS: dict[str, tuple[str, ...]] = {
    "name":         ("name",),
    "cache_type":   ("cache_type",),
    "container":    ("container",),
    "coordinates":  ("latitude", "longitude"),
    "difficulty":   ("difficulty",),
    "terrain":      ("terrain",),
    "placed_by":    ("placed_by",),
    "owner":        ("owner_name", "owner_id"),
    "hidden_date":  ("hidden_date",),
    "status":       ("available", "archived"),
    "country":      ("country",),
    "state":        ("state",),
    "county":       ("county",),
    "descriptions": ("short_description", "short_desc_html",
                     "long_description", "long_desc_html"),
    "hint":         ("encoded_hints",),
    "attributes":   (),
    "trackables":   (),
}


def _upsert_cache(
    session: Session,
    data: dict,
    source_file: str,
    existing_ids: dict[str, int] | None = None,
    locked: frozenset[str] = frozenset(),
    found_status: str = "found_only",
) -> tuple[Cache, bool]:
    """
    Insert or update a Cache row from parsed GPX data.
    Returns (cache_object, created: bool).

    *locked* (#1415, "Lock fields"): names of LOCKED_FIELD_COLUMNS that are
    left as they are when the cache is already in the database. A new cache
    gets every field from the file.

    *locked* may also hold "waypoints" (#1415, additional waypoints
    excluded): the cache's waypoints from earlier files are not deleted;
    and "symbol" (#1415, "Update symbol" off): the stored symbol is kept.

    *found_status* (#1415, GSAK's "Found status update", see
    gpx_import_settings.FOUND_STATUS_MODES): "found_only" sets a cache the
    file marks as found by me to found and never clears it; "always" also
    sets a cache already in the database that the file doesn't mark as
    found to not found (and clears its found date, as Mark as not found
    does); "never" leaves the found status, date and count of a cache
    already in the database alone. A new cache always gets the file's.

    *existing_ids* is an optional ``{gc_code: cache.id}`` map preloaded once per
    import (see :func:`_load_existing_gc_map`). When supplied, a brand-new cache
    is detected by a dict miss — no per-cache ``SELECT`` is issued, which is the
    dominant cost on a fresh import of a large Pocket Query (every lookup would
    otherwise return ``None``). Existing caches are loaded by primary key. When
    omitted the function falls back to the original per-cache lookup.
    """
    gc_code = data["gc_code"]

    if existing_ids is not None:
        cid = existing_ids.get(gc_code)
        existing = session.get(Cache, cid) if cid is not None else None
    else:
        existing = session.query(Cache).filter_by(gc_code=gc_code).first()
    created = existing is None
    if created:
        locked = frozenset()
    locked_columns = {c for name in locked for c in LOCKED_FIELD_COLUMNS.get(name, ())}

    if existing is None:
        cache = Cache(gc_code=gc_code)
        session.add(cache)
    else:
        cache = existing
        # Clear old child records so they are rebuilt fresh.
        # synchronize_session=False skips the SELECT-then-evaluate the ORM would
        # otherwise run to keep in-memory objects in sync — we never load these
        # collections during import, so there is nothing in the identity map to
        # synchronise. The DELETEs still execute immediately. flush() afterwards
        # forces them to disk before the new rows are added in the same batch,
        # otherwise the UNIQUE constraint on logs.log_id would fire.
        #
        # Issue #618: Logs are deliberately NOT deleted here any more. Unlike
        # attributes/trackables/waypoints (which a GPX always describes in
        # full), a single GPX/PQ typically only carries a cache's most recent
        # handful of logs — deleting-then-reinserting on every import meant
        # older logs not present in that particular file were silently lost.
        # Logs are now merged further down: matching log_id's are updated in
        # place, new ones are added, and anything already in the database
        # that isn't in this file is left untouched.
        # #1415: locked attributes / trackables are kept as they are.
        if "attributes" not in locked:
            session.query(Attribute).filter_by(cache_id=cache.id).delete(
                synchronize_session=False)
        if "trackables" not in locked:
            session.query(Trackable).filter_by(cache_id=cache.id).delete(
                synchronize_session=False)
        # #1388: only the waypoints that came from a file; user waypoints stay
        # and still count. #1415: kept when the file's waypoints are excluded.
        if "waypoints" not in locked:
            session.query(Waypoint).filter_by(
                cache_id=cache.id, created_by_user=False
            ).delete(synchronize_session=False)
        cache.waypoint_count = session.query(Waypoint).filter_by(cache_id=cache.id).count()
        session.flush()

    # Scalar fields
    # ── Issue #202: Lock a cache ──────────────────────────────────────────
    # A locked cache keeps its current scalar values exactly as they were
    # the last time it was unlocked/imported — re-imports (PQ/GPX) no longer
    # touch name, type, container, coordinates, D/T, owner, status,
    # descriptions, hint or country/state/county. New caches can't be locked
    # yet (the checkbox lives on existing caches only), so this only applies
    # when updating an existing row.
    if existing is None or not cache.locked:
        for field in (
            "name", "cache_type", "container", "latitude", "longitude",
            "difficulty", "terrain", "placed_by", "owner_name", "owner_id",
            "hidden_date", "available", "archived",
            "country", "state", "county",
            "short_description", "short_desc_html",
            "long_description",  "long_desc_html",
            "encoded_hints",
        ):
            if field not in locked_columns:   # #1415, "Lock fields"
                setattr(cache, field, data.get(field))

    # Issue #695: the real Geocaching.com numeric cache ID (used e.g. in
    # GPX/GGZ export). Historically parsed from the GPX but never stored,
    # so every OpenSAK GPX export wrote the internal DB row id instead of
    # the real ID. Not user-editable data, so backfilled regardless of the
    # locked flag — but only when the source actually provided one, so we
    # never clobber an existing value (e.g. from an earlier GSAK import,
    # which already populates this same field) with an empty one from a
    # source that doesn't carry it (.loc files, some GPX variants).
    if data.get("gc_cache_id"):
        cache.gc_cache_id = data["gc_cache_id"]

    # ── Issue #1140: symbol and is_owner ─────────────────────────────────
    # <sym> only when the source has one (a .loc file doesn't), so an empty
    # source never wipes a value from an earlier GPX or GSAK import.
    # #1415, "Update symbol" off: a cache already in the database keeps its.
    if data.get("symbol") and "symbol" not in locked:
        cache.symbol = data["symbol"]
    # is_owner follows the account in Settings — from the cache's current
    # owner, so a locked cache is judged by the owner it kept.
    from opensak.db.ownership import update_is_owner
    update_is_owner(cache)

    cache.source_file = source_file

    # Attributes
    for a in [] if "attributes" in locked else data.get("attributes", []):
        session.add(Attribute(
            cache=cache,
            attribute_id=a["attribute_id"],
            name=a["name"],
            is_on=a["is_on"],
        ))

    # Logs
    # GSAK bruger dummy log_id '-2' for autogenererede noter (Certitude m.fl.).
    # Disse er ikke unikke på tværs af caches, så vi genererer et unikt ID
    # baseret på cache GC-kode + log indeks når log_id er en kendt dummy-værdi.
    # GSAK bruger negative tal som dummy log IDs (-2, -3 osv.) samt "0" og tom streng.
    # Alle negative log IDs og kendte dummy-værdier får genereret et unikt ID.
    # Nogle GPX filer fra geocaching.com indeholder duplikate logs med samme id —
    # vi springer dubletter over så UNIQUE constraint ikke fyrer.
    #
    # Issue #618: logs accumulate across imports instead of being wiped and
    # rebuilt each time. existing_logs_by_id holds every Log row already in
    # the database for this cache (empty for a brand-new cache); a log_id
    # match updates that row in place, anything new is added, and rows for
    # log_id's simply absent from *this* file are left exactly as they were.
    existing_logs_by_id: dict[Optional[str], Log] = {}
    # Issue #1255: the GSAK database importer stores logs as
    # f"{gc_code}_{lLogId}" (GSAK's lLogId is only unique per cache), while
    # GPX carries the gc.com log id alone. gsak_logs_by_plain_id maps the
    # plain id back to such a row, so a GPX import updates it instead of
    # adding a second copy. The row keeps its GSAK-style log_id: rewriting
    # it could hit the UNIQUE constraint on logs.log_id, and the next import
    # finds it through this map again either way.
    gsak_logs_by_plain_id: dict[str, Log] = {}
    # #1373: an export writes a log without a gc.com id (stored as
    # gen_<GC code>_<n>, or <GC code>_<dummy> by the GSAK importer) with a
    # dummy id, which gives it a new gen_ id on import. dummy_logs_by_content
    # finds such a row again by its date, type, finder and text, so a
    # re-import of the export updates it instead of adding a second copy.
    dummy_logs_by_content: dict[tuple, Log] = {}
    if existing is not None:
        existing_logs_by_id = {
            lg.log_id: lg
            for lg in session.query(Log).filter_by(cache_id=cache.id).all()
        }
        gsak_prefix = f"{cache.gc_code}_"
        for prefixed_id, lg in list(existing_logs_by_id.items()):
            if not prefixed_id or not prefixed_id.startswith(gsak_prefix):
                continue
            plain_id = prefixed_id[len(gsak_prefix):]
            if not plain_id.isdigit():
                continue  # GSAK's dummy ids (-2, 0, ...) never match a GPX log
            plain_row = existing_logs_by_id.get(plain_id)
            if plain_row is None:
                gsak_logs_by_plain_id[plain_id] = lg
                continue
            # A pair left by an earlier import (before #1255): keep the GPX
            # row, carry over what only the GSAK row has, drop the GSAK row.
            if plain_row.latitude is None and plain_row.longitude is None:
                plain_row.latitude = lg.latitude
                plain_row.longitude = lg.longitude
            plain_row.logged_by_owner = bool(
                plain_row.logged_by_owner or lg.logged_by_owner
            )
            session.delete(lg)
            del existing_logs_by_id[prefixed_id]
        for stored_id, lg in existing_logs_by_id.items():
            if not stored_id:
                continue
            rest = stored_id[len(gsak_prefix):] if stored_id.startswith(gsak_prefix) else None
            if stored_id.startswith("gen_") or (rest is not None and not rest.isdigit()):
                dummy_logs_by_content.setdefault(_log_content_key(
                    lg.log_date, lg.log_type, lg.finder, lg.text), lg)

    DUMMY_LOG_IDS = {"0", None, ""}
    seen_log_ids_this_file: set[Optional[str]] = set()
    # #775: an export with "user note as first log" writes the user note as
    # a synthetic log (id -2 by "GSAK", as GSAK does). It is the user note,
    # not a log: skipped when its text is the note in this file or the one
    # the cache already has. GSAK's other notes of that form stay logs.
    existing_note = (
        cache.user_note.note
        if existing is not None and cache.user_note is not None else None
    )
    user_notes = {
        normalize_note(t) for t in (data.get("gsak_user_note"), existing_note) if t
    }

    def _is_dummy_id(raw_id: Optional[str]) -> bool:
        if raw_id in DUMMY_LOG_IDS:
            return True
        try:
            return int(raw_id) < 0  # type: ignore[arg-type]
        except (ValueError, TypeError):
            return False

    # (index in the file, log): the index makes the gen_ id, as before.
    file_logs = [
        (idx, lg) for idx, lg in enumerate(data.get("logs", []))
        if not (user_notes and is_user_note_log(
            lg["log_id"], lg.get("finder"), lg.get("finder_id"),
            lg.get("log_type"), lg.get("text"), user_notes,
        ))
    ]
    # #1373: dummy-id logs matched to a stored row first, so a gen_ id made
    # for another log below can't take over a row that is matched later on.
    matched_dummies: dict[int, Log] = {}
    for idx, lg in file_logs:
        if _is_dummy_id(lg["log_id"]):
            match = dummy_logs_by_content.pop(_log_content_key(
                lg["log_date"], lg["log_type"], lg["finder"], lg["text"]), None)
            if match is not None:
                matched_dummies[idx] = match
    claimed_ids = {lg.log_id for lg in matched_dummies.values()}

    for idx, lg in file_logs:
        raw_id = lg["log_id"]
        if idx in matched_dummies:
            log_id = matched_dummies[idx].log_id
        elif _is_dummy_id(raw_id):
            log_id = f"gen_{data['gc_code']}_{idx}"
            n = 0
            while log_id in claimed_ids:
                n += 1
                log_id = f"gen_{data['gc_code']}_{idx}_{n}"
        else:
            log_id = raw_id
        if log_id in seen_log_ids_this_file:
            continue
        seen_log_ids_this_file.add(log_id)

        existing_log = existing_logs_by_id.get(log_id)
        if existing_log is None and log_id is not None:
            existing_log = gsak_logs_by_plain_id.get(log_id)  # #1255
        if existing_log is not None:
            existing_log.log_type = lg["log_type"]
            existing_log.log_date = lg["log_date"]
            existing_log.finder = lg["finder"]
            existing_log.finder_id = lg["finder_id"]
            existing_log.text = lg["text"]
            existing_log.text_encoded = lg["text_encoded"]
        else:
            new_log = Log(
                cache=cache,
                log_id=log_id,
                log_type=lg["log_type"],
                log_date=lg["log_date"],
                finder=lg["finder"],
                finder_id=lg["finder_id"],
                text=lg["text"],
                text_encoded=lg["text_encoded"],
            )
            session.add(new_log)
            existing_logs_by_id[log_id] = new_log

    # ── Issue #87: Cache log count for fast UI display ──────────────────────
    # existing_logs_by_id now holds the full merged set of logs for this
    # cache (untouched + updated + newly added), so its length is the total.
    cache.log_count = len(existing_logs_by_id)

    # ── Issue #186: Cache latest log date for fast UI display ────────────────
    # Issue #618: computed from the merged set, not just this file's logs —
    # otherwise re-importing a file with older logs than what's already
    # stored could move last_log_date backwards.
    # Issue #618: existing_logs_by_id mixes freshly-parsed dates (always
    # UTC-aware, from _parse_datetime) with dates read back from rows already
    # in the database (SQLite/SQLAlchemy returns those naive, since SQLite
    # itself doesn't store tzinfo). Comparing naive and aware datetimes
    # directly raises TypeError, so normalize to aware-UTC before max().
    def _as_aware_utc(dt):
        if dt is None:
            return None
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

    log_dates = [_as_aware_utc(lg.log_date) for lg in existing_logs_by_id.values() if lg.log_date]
    cache.last_log_date = max(log_dates) if log_dates else None

    # ── Issue #716: last_found_date (most recent found-type log by ANY
    # finder, unlike found_date which is the current user's own log) ───────
    found_log_dates = [
        _as_aware_utc(lg.log_date)
        for lg in existing_logs_by_id.values()
        if lg.log_type in FOUND_LOG_TYPES and lg.log_date
    ]
    cache.last_found_date = max(found_log_dates) if found_log_dates else None

    # ── Issue #716: last_four_logs (cached summary — logs relationship is
    # not loaded in the grid, same reasoning as last_log_date above) ──────
    _recent = sorted(
        (lg for lg in existing_logs_by_id.values() if lg.log_date),
        key=lambda lg: _as_aware_utc(lg.log_date), reverse=True,
    )[:4]
    cache.last_four_logs = "\n".join(
        f"{_as_aware_utc(lg.log_date).strftime('%Y-%m-%dT%H:%M:%S')}\t{lg.log_type}\t{lg.finder or ''}"
        for lg in _recent
    ) or None

    # ── Issue #716: last_gpx_update — local timestamp of this import pass,
    # set unconditionally (even for locked caches — it reflects import
    # activity, not listing content, same as source_file above) ───────────
    cache.last_gpx_update = datetime.now(timezone.utc)

    # Trackables (#1415: locked ones are kept, with their count)
    if "trackables" not in locked:
        for tb in data.get("trackables", []):
            session.add(Trackable(cache=cache, ref=tb["ref"], name=tb["name"],
                                  tracking_code=tb.get("tracking_code")))

        # ── Issue #489/#491: Cache trackable count for fast UI display ──────
        # Mirrors log_count above: old trackables were deleted at the start
        # of this function (re-import), so the length of the list we just
        # added from the GPX equals the new total trackable count.
        cache.trackable_count = len(data.get("trackables", []))

    # ── Found by me (sym=Geocache Found) + found_date fra brugerens log ────────
    # Vi sætter kun found=True hvis GPX'en eksplicit markerer cachen som fundet
    # (sym="Geocache Found"). found=False sætter vi IKKE ved re-import — det ville
    # overskrive manuelle markeringer. Undtagelse: hvis found_by_me er False og
    # cachen ikke er fundet, lader vi den eksisterende found-værdi stå uændret.
    #
    # found_date hentes fra brugerens egen log-entry:
    #   1. Søg efter log med finder_id der matcher gc_finder_id i Settings.
    #   2. Fallback: søg på gc_username (case-insensitive).
    #   3. Hvis ingen match og cachen er found: brug ældste dato blandt
    #      FOUND_LOG_TYPES (se opensak.utils.constants).
    #
    # Bug #457: trin 1-3 kiggede tidligere kun på log_type == "Found it", så
    # webcam-caches ("Webcam Photo Taken") og events ("Attended") endte uden
    # found_date selvom de var markeret som fundet (sym="Geocache Found").
    # Nu matches mod FOUND_LOG_TYPES i stedet for en enkelt hardkodet streng.
    #
    # Auto-lær finder_id: første gang vi ser en log der matcher gc_username
    # gemmer vi det numeriske finder_id i Settings — så næste import er hurtigere.

    found_by_me = data.get("found_by_me", False)
    logs_data = data.get("logs", [])
    # #1415: the found status update mode only applies to existing caches.
    if created:
        found_status = "found_only"

    if found_status == "never":
        pass
    elif not found_by_me:
        if found_status == "always" and cache.found:
            cache.found = False
            cache.found_date = None
            data["_found_cleared"] = True
    else:
        cache.found = True
        from opensak.gui.settings import get_settings
        from opensak.utils.utils import count_own_found_logs
        _sett = get_settings()
        gc_username  = (_sett.gc_username  or "").strip().lower()
        gc_finder_id = (_sett.gc_finder_id or "").strip()

        # Issue #552: count of the user's own found-type logs on this cache
        # (not just whether it's been found at least once) — see
        # count_own_found_logs() for the matching rules. Only updated
        # when found_by_me is True, mirroring the found=True-only-not-False
        # re-import rule above so a PQ re-import that doesn't include this
        # cache's found logs can't silently reset a known count to 0.
        cache.found_log_count = count_own_found_logs(logs_data, gc_finder_id, gc_username)

        found_log = None

        # Trin 1: match på numerisk finder_id (hurtigst + mest præcist)
        if gc_finder_id:
            for lg in logs_data:
                if (lg.get("log_type") in FOUND_LOG_TYPES
                        and str(lg.get("finder_id", "")).strip() == gc_finder_id):
                    found_log = lg
                    break

        # Trin 2: match på brugernavn (case-insensitive)
        if found_log is None and gc_username:
            for lg in logs_data:
                if (lg.get("log_type") in FOUND_LOG_TYPES
                        and (lg.get("finder") or "").strip().lower() == gc_username):
                    found_log = lg
                    # Auto-lær finder_id fra denne log
                    detected_id = str(lg.get("finder_id", "")).strip()
                    if detected_id and not gc_finder_id:
                        _sett.gc_finder_id = detected_id
                    break

        # Trin 3: fallback — ældste "found"-log, men KUN når hverken
        # gc_username eller gc_finder_id er sat i Settings overhovedet. Hvis
        # et brugernavn ER sat, men bare ikke matcher nogen log i denne fil
        # (fx en ægte GSAK-eksport af en manuelt MAF-markeret cache, hvor
        # brugerens egen "Found it"-log slet ikke er med i filen — se issue
        # #766, Allyn56's rigtige GSAK-eksport), ville denne fallback ellers
        # fejlagtigt tilskrive en HELT ANDEN persons fund-dato som var det
        # brugerens egen. I det tilfælde er det korrekte at lade found_date
        # stå urørt (bevarer evt. eksisterende værdi ved re-import) frem for
        # at gætte forkert.
        if found_log is None and not gc_finder_id and not gc_username:
            found_logs = [lg for lg in logs_data
                          if lg.get("log_type") in FOUND_LOG_TYPES and lg.get("log_date")]
            if found_logs:
                found_log = min(found_logs, key=lambda lg: lg["log_date"])

        # Issue #875: the log carries a UTC timestamp, not the date the
        # user picked; log_calendar_midnight() works that date back out
        # (fixed website times, real app times in local time) and stores it
        # as a calendar date, as GSAK does. The log row keeps the original.
        # Issue #1145: GSAK's <gsak:UserFound> (also written by OpenSAK's own
        # export) is the found date as the user set it, so it wins over the
        # log-based guess.
        # Issue #1416: midnight UTC in a Pocket Query is a real time.
        user_found = data.get("gsak_user_found")
        log_day = log_calendar_midnight(
            found_log.get("log_date") if found_log else None, own=True,
            midnight_is_date=data.get("midnight_is_date", True))
        if user_found and not (log_day and log_day.date() == user_found.date()):
            cache.found_date = user_found
        elif log_day:
            cache.found_date = log_day

    # ── Derive dnf_date, first_to_find from logs (issue #33, #58, #114) ────────
    # These are only set/updated when a fresh import brings logs in.
    # We only touch them if we actually have log data to derive from.
    if logs_data:
        # dnf_date: date of the most recent "Didn't find it" log by any finder
        # (GSAK stores the last DNF date regardless of who logged it).
        # Issue #618: derived from the merged log set (existing_logs_by_id),
        # not just this file's logs_data — otherwise a re-import that simply
        # doesn't happen to include a DNF log would reset dnf_date to None
        # even though the DNF log itself is still sitting in the database.
        # Issue #875: stored as the calendar date the latest DNF was most
        # likely written for — read in local time when it is the user's own.
        dnf_logs = [
            lg for lg in existing_logs_by_id.values()
            if lg.log_type == "Didn't find it" and lg.log_date
        ]
        if dnf_logs:
            from opensak.gui.settings import get_settings
            _dnf_sett = get_settings()
            latest_dnf = max(dnf_logs, key=lambda lg: _as_aware_utc(lg.log_date))
            cache.dnf_date = log_calendar_midnight(
                latest_dnf.log_date,
                own=is_own_log(latest_dnf.finder_id, latest_dnf.finder,
                               _dnf_sett.gc_finder_id, _dnf_sett.gc_username),
                midnight_is_date=data.get("midnight_is_date", True),
            )
        else:
            cache.dnf_date = None

        # ── FTF detection (fixes #114, implements #58) ────────────────────────
        # Priority order:
        #   1. GSAK GPX flag (<gsak:FirstToFind>) — explicit user-set flag
        #   2. Log-based detection — only for the CURRENT USER's own logs
        #
        # Issue #114 fix: The old code checked ALL logs for FTF keywords,
        # which caused false positives when OTHER finders wrote things like
        # "Congrats on FTF!" in their logs.  Now we only check the current
        # user's own "Found it" logs, and only if the user has actually
        # found the cache.

        gsak_ftf = data.get("gsak_ftf")

        if gsak_ftf is not None:
            # GSAK flag is authoritative — user set it manually in GSAK
            cache.first_to_find = gsak_ftf
        elif cache.found:
            # Log-baseret FTF-detektion: kun brugerens egne log-tekster tjekkes.
            #
            # VIGTIGT: "rækkefølge-baseret" detektion (er brugerens log ældst?)
            # er IKKE pålidelig fra en PQ — PQ viser kun de 5 NYESTE logs,
            # ikke alle logs. En gammel found-log fra brugeren vil tit være
            # den ældste af de 5 viste, selvom hundredvis fandt den først.
            # Kun tag-match i brugerens egen log-tekst er sikker.
            #
            # Bug: log fandtes tidligere ved fritekst-match på "ftf",
            # "first to find", "first finder" m.fl. — det gav falske
            # positiver når en log blot NÆVNTE first-to-find-konceptet uden
            # at gøre krav på det, fx "...forgæves forsøg på at blive first
            # finder..." (en log om IKKE at få FTF). ProjectGC — som de
            # fleste geocachere bruger til FTF-statistik — kræver et af de
            # eksplicitte tags {FTF}, {*FTF*} eller [FTF] i loggen, så vi
            # matcher nu udelukkende mod FTF_TAG_PATTERN i stedet.
            from opensak.gui.settings import get_settings
            gc_username  = get_settings().gc_username.strip().lower()
            gc_finder_id = get_settings().gc_finder_id.strip()

            if gc_username or gc_finder_id:
                user_found_logs = [
                    lg for lg in logs_data
                    if lg.get("log_type") == "Found it"
                    and (
                        (gc_finder_id and str(lg.get("finder_id", "")).strip() == gc_finder_id)
                        or
                        (gc_username and (lg.get("finder") or "").strip().lower() == gc_username)
                    )
                ]
                cache.first_to_find = any(
                    FTF_TAG_PATTERN.search(lg.get("text") or "")
                    for lg in user_found_logs
                )
            else:
                # Intet brugernavn konfigureret — kan ikke detektere FTF sikkert
                cache.first_to_find = False
        else:
            # Brugeren har IKKE fundet denne cache — FTF ikke relevant
            cache.first_to_find = False
    elif data.get("gsak_ftf") is not None:
        # #1169: GSAK's FirstToFind flag also without logs in the file (a
        # file with the logs cut, or a cache without any).
        cache.first_to_find = data["gsak_ftf"]
    # #1169: GSAK's DNFDate, when the file has it, is the date GSAK (or
    # OpenSAK) had — it wins over the guess from the logs in this file,
    # which may have been cut (max logs per cache).
    if data.get("gsak_dnf_date") is not None:
        cache.dnf_date = data["gsak_dnf_date"]

    # ── GSAK personal/user fields (issue #269) ────────────────────────────────
    # UserFlag, IsPremium, UserSort, UserData1-4 and FavPoints are only ever
    # present when the GPX came FROM GSAK (not from a raw Geocaching.com
    # Pocket Query). We only touch a field when GSAK actually supplied a
    # value, so a plain PQ re-import never wipes data the user entered
    # manually in OpenSAK or in a previous GSAK-sourced import.
    if data.get("gsak_user_flag") is not None:
        cache.user_flag = data["gsak_user_flag"]
    if data.get("gsak_is_premium") is not None:
        cache.premium_only = data["gsak_is_premium"]
    if data.get("gsak_user_sort") is not None:
        cache.user_sort = data["gsak_user_sort"]
    if data.get("gsak_user_data_1") is not None:
        cache.user_data_1 = data["gsak_user_data_1"]
    if data.get("gsak_user_data_2") is not None:
        cache.user_data_2 = data["gsak_user_data_2"]
    if data.get("gsak_user_data_3") is not None:
        cache.user_data_3 = data["gsak_user_data_3"]
    if data.get("gsak_user_data_4") is not None:
        cache.user_data_4 = data["gsak_user_data_4"]
    if data.get("gsak_fav_points") is not None:
        cache.favorite_points = data["gsak_fav_points"]
    # #1169: the rest of GSAK's fields, by the same rule.
    if data.get("gsak_dnf") is not None:
        cache.dnf = data["gsak_dnf"]
    if data.get("gsak_watch") is not None:
        cache.watch = data["gsak_watch"]
    if data.get("gsak_gc_note"):
        cache.gc_note = data["gsak_gc_note"]
    if data.get("gsak_guid"):
        cache.guid = data["gsak_guid"]
    # Lock (#202) only ever locks: the file's data was applied above (an
    # existing locked cache kept its own), and from now on imports leave
    # the cache alone. A file saying "not locked" doesn't unlock a cache
    # the user locked here; unlocking stays the user's choice.
    if data.get("gsak_lock"):
        cache.locked = True

    # ── GSAK personal note (issue #389) ──────────────────────────────────────
    # Write only when GSAK supplied a non-empty note, and never overwrite an
    # existing non-empty note so that manually entered notes survive re-import.
    gsak_note_text = data.get("gsak_user_note")
    if gsak_note_text:
        if cache.user_note is None:
            session.flush()
            note = UserNote(cache_id=cache.id)
            session.add(note)
            session.flush()
            cache.user_note = note
        if not cache.user_note.note:
            cache.user_note.note = gsak_note_text

    # ── GSAK corrected coordinates (issue #129, #73) ──────────────────────────
    # Corrected coords are stored in UserNote (user data), not on Cache itself.
    # Only write if GSAK actually exported them (non-zero values).
    # We never overwrite existing corrected coords with None so that manually
    # entered corrections survive a re-import.
    #
    # Format B (newer GSAK): wpt lat/lon were the corrected coords and
    # gsak_original_lat/lon hold the true cache location. In this case we
    # must restore the Cache's lat/lon to the original values so the cache
    # appears at the correct map position before the puzzle is solved.
    gsak_clat = data.get("gsak_corrected_lat")
    gsak_clon = data.get("gsak_corrected_lon")
    gsak_orig_lat = data.get("gsak_original_lat")
    gsak_orig_lon = data.get("gsak_original_lon")
    if gsak_clat is not None and gsak_clon is not None:
        # Format B: restore original coordinates on the Cache row (#1415:
        # not when the coordinates are locked)
        if (gsak_orig_lat is not None and gsak_orig_lon is not None
                and "latitude" not in locked_columns):
            cache.latitude  = gsak_orig_lat
            cache.longitude = gsak_orig_lon
        if cache.user_note is None:
            # Flush so cache gets a PK before we reference it in UserNote
            session.flush()
            note = UserNote(cache_id=cache.id)
            session.add(note)
            session.flush()
            cache.user_note = note
        cache.user_note.corrected_lat = gsak_clat
        cache.user_note.corrected_lon = gsak_clon
        cache.user_note.is_corrected  = True

    return cache, created


def _wpt_code(wpt_el) -> Optional[str]:
    """The code of a <wpt> for an error message, read as _parse_wpt does."""
    gpx_ns = {"gpx": etree.QName(wpt_el).namespace or NS["gpx"]}
    return _text(wpt_el, "gpx:name", gpx_ns) or _text(wpt_el, "gpx:n", gpx_ns)


def _parse_error(file: str, code: Optional[str], line: Optional[int], exc: Exception) -> str:
    """Log a record that could not be read (with traceback) and return the
    summary line naming it, so it can be looked up in the source file (#465)."""
    logger.warning("Could not read %s, line %s, %s", file, line, code, exc_info=exc)
    return tr("import_err_parse", file=file, code=code or "?", line=line or "?", error=exc)


def _db_error(data: dict, source: str, exc: Exception) -> str:
    """Log a cache that could not be saved and return its summary line.

    A SQLAlchemy error's text carries the whole statement and its parameters
    (the cache description included): those go to the log, the summary only
    gets the database's own message (#465).
    """
    gc_code = data.get("gc_code", "?")
    logger.warning("Could not save %s from %s", gc_code, source, exc_info=exc)
    return tr("import_err_db", gc_code=gc_code, source=source,
              error=getattr(exc, "orig", None) or exc)


def _flag_only_matched(
    session: Session,
    batch: list[dict],
    existing_ids: dict[str, int],
    options: "Optional[GpxImportOptions]",
    result: "ImportResult",
    flagged_ids: set[int],
) -> list[dict]:
    """#1415, "If matched, only update the user flag": set the user flag of
    the caches of *batch* that are in the database already and leave their
    data alone. Their ids are added to *flagged_ids*, so their waypoints are
    left alone too. Returns the rest of the batch, to import as usual."""
    if options is None or not options.flag_only_matched:
        return batch
    rest: list[dict] = []
    ids: list[int] = []
    for data in batch:
        cid = existing_ids.get(data["gc_code"])
        if cid is None:
            rest.append(data)
        elif cid not in flagged_ids:
            flagged_ids.add(cid)
            ids.append(cid)
    for i in range(0, len(ids), 500):
        session.query(Cache).filter(Cache.id.in_(ids[i:i + 500])).update(
            {Cache.user_flag: True}, synchronize_session=False)
    result.flag_only += len(ids)
    return rest


def _apply_update_mode(
    session: Session,
    batch: list[dict],
    existing_ids: dict[str, int],
    options: "Optional[GpxImportOptions]",
    result: "ImportResult",
    kept_ids: set[int],
    not_added: set[str],
    file_time: Optional[datetime],
) -> list[dict]:
    """#1415, GSAK's "Database update options": the part of *batch* the
    update mode lets through. Caches already in the database that it
    leaves alone are counted in result.not_updated and their ids added to
    *kept_ids* (their waypoints stay too); new caches it doesn't add are
    counted in result.not_added and their codes added to *not_added* (their
    waypoints are dropped without a warning).

    - "always": everything (what an import always did);
    - "add": only new caches;
    - "existing": only caches already in the database;
    - "newer": new caches, and caches whose last import (last_gpx_update)
      is older than *file_time*, the file's date (None = always newer).
    """
    mode = options.update_mode if options is not None else "always"
    if mode == "always":
        return batch
    newer_ok: set[int] = set()
    if mode == "newer":
        ids = [existing_ids[d["gc_code"]] for d in batch if d["gc_code"] in existing_ids]
        if file_time is None:
            newer_ok = set(ids)
        else:
            for i in range(0, len(ids), 500):
                for row_id, last in session.query(Cache.id, Cache.last_gpx_update).filter(
                        Cache.id.in_(ids[i:i + 500])):
                    if last is None or _utc(last) < file_time:
                        newer_ok.add(row_id)
    rest: list[dict] = []
    for data in batch:
        cid = existing_ids.get(data["gc_code"])
        if cid is None:
            if mode == "existing":
                if data["gc_code"] not in not_added:
                    not_added.add(data["gc_code"])
                    result.not_added += 1
                continue
        elif mode == "add" or (mode == "newer" and cid not in newer_ok):
            if cid not in kept_ids:
                kept_ids.add(cid)
                result.not_updated += 1
            continue
        rest.append(data)
    return rest


def _utc(value: datetime) -> datetime:
    """*value* as an aware UTC datetime (SQLite gives naive UTC ones)."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _gpx_file_time(path: Path, fallback: Optional[Path] = None) -> Optional[datetime]:
    """#1415: the date of a GPX file for "Newer only": its own <time>
    (GPX 1.0 under <gpx>, GPX 1.1 under <metadata>), else the modification
    time of *fallback* or of the file itself; None if neither can be read."""
    try:
        events = _iterparse(path, events=("start", "end"))
        try:
            for event, elem in events:
                tag = etree.QName(elem).localname
                if tag == "wpt":     # a <time> in there is the cache's
                    break
                if event == "end" and tag == "time" and elem.text:
                    parsed = _parse_datetime(elem.text.strip())
                    if parsed is not None:
                        return _utc(parsed)
        finally:
            events.close()
    except Exception:
        pass
    try:
        return datetime.fromtimestamp((fallback or path).stat().st_mtime, timezone.utc)
    except OSError:
        return None


def _without_wpts_of(extra: list, codes: set[str]) -> list:
    """#1415: *extra* (parsed inline waypoints) without those of the
    caches *codes* (left out by the update mode, see _apply_update_mode)."""
    if not codes:
        return extra
    suffixes = {c[2:] for c in codes}
    return [wp for wp in extra if wp.get("suffix") not in suffixes]


def _drop_companion_wpts_of(extra: dict[str, list[dict]], codes: set[str]) -> None:
    """#1415: remove from *extra* (a companion file's waypoints by suffix)
    those of the caches *codes*, matched as _link_extra_waypoints() does:
    the cache's code ends with the suffix."""
    if codes:
        for suffix in [k for k in extra if k and any(c.endswith(k) for c in codes)]:
            del extra[suffix]


def _locked_for(options: "Optional[GpxImportOptions]") -> frozenset[str]:
    """#1415: what _upsert_cache() leaves alone on caches already in the
    database: the locked fields, "waypoints" when the additional waypoints
    are excluded, and "symbol" when the symbol is not updated."""
    if options is None:
        return frozenset()
    locked = set(options.locked_fields)
    if options.exclude_waypoints:
        locked.add("waypoints")
    if not options.update_symbol:
        locked.add("symbol")
    return frozenset(locked)


def _flush_cache_batch(
    session: Session,
    batch: list[dict],
    source: str,
    existing_ids: dict[str, int],
    result: "ImportResult",
    set_user_flag: bool = False,
    locked: frozenset[str] = frozenset(),
    found_status: str = "found_only",
) -> None:
    """Persist a batch of parsed cache dicts, updating *result* counts in place.
    *set_user_flag* (#1415): set the user flag of every cache saved.
    *locked*, *found_status* (#1415): see _upsert_cache().

    Fast path: the whole batch runs under a single ``SAVEPOINT``. A per-cache
    ``begin_nested()`` is the single most expensive part of a large import (the
    SAVEPOINT/RELEASE round-trip plus SQLAlchemy's per-savepoint state machine),
    so collapsing it to one savepoint per batch roughly halves import time.

    Correctness is preserved by a fallback: if anything in the batch fails (a
    malformed cache, a UNIQUE collision, an in-file duplicate gc_code), the batch
    savepoint is rolled back and the batch is replayed cache-by-cache under
    per-cache savepoints, so only the offending cache is skipped — exactly the
    isolation the old per-cache loop gave, but paid for only when it is needed.
    """
    if not batch:
        return

    sp = session.begin_nested()
    try:
        # Defer result/existing_ids mutations until the savepoint commits, so a
        # mid-batch failure leaves both untouched before the replay.
        pending: list[tuple[Cache, bool]] = []
        for data in batch:
            cache, created = _upsert_cache(session, data, source, existing_ids, locked,
                                           found_status)
            if set_user_flag:
                cache.user_flag = True
            pending.append((cache, created))
        sp.commit()  # RELEASE — flushes, assigning new primary keys
    except Exception:
        sp.rollback()
        for data in batch:
            data.pop("_found_cleared", None)
        _flush_cache_batch_isolated(session, batch, source, existing_ids, result,
                                    set_user_flag, locked, found_status)
        return

    result.found_cleared += sum(1 for d in batch if d.pop("_found_cleared", False))
    for cache, created in pending:
        result.gc_codes.add(cache.gc_code)
        if created:
            result.new_codes.add(cache.gc_code)
            result.created += 1
            existing_ids[cache.gc_code] = cache.id
        else:
            result.updated += 1


def _flush_cache_batch_isolated(
    session: Session,
    batch: list[dict],
    source: str,
    existing_ids: dict[str, int],
    result: "ImportResult",
    set_user_flag: bool = False,
    locked: frozenset[str] = frozenset(),
    found_status: str = "found_only",
) -> None:
    """Replay a batch one cache at a time so a single bad cache only skips itself."""
    for data in batch:
        cell = session.begin_nested()
        try:
            cache, created = _upsert_cache(session, data, source, existing_ids, locked,
                                           found_status)
            if set_user_flag:
                cache.user_flag = True
            cell.commit()
            if data.pop("_found_cleared", False):
                result.found_cleared += 1
            result.gc_codes.add(cache.gc_code)
            if created:
                result.new_codes.add(cache.gc_code)
                result.created += 1
                existing_ids[cache.gc_code] = cache.id
            else:
                result.updated += 1
        except Exception as e:
            cell.rollback()
            data.pop("_found_cleared", None)
            result.errors.append(_db_error(data, source, e))
            result.skipped += 1


def _link_extra_waypoints(
    session: Session,
    extra: dict[str, list[dict]],
    unmatched: Optional[list[str]] = None,
    keep_ids: Optional[set[int]] = None,
) -> int:
    """
    Match parsed companion (-wpts.gpx) waypoints to caches already in the DB and
    insert them. The link is "gc_code ends with suffix" (e.g. waypoint 'PK2345'
    → cache 'GC12345'). Returns number of waypoints inserted. #1415: the
    waypoints of the caches in *keep_ids* are left as they are.

    Instead of a ``LIKE '%suffix'`` full-table scan per suffix, the caches are
    loaded once and indexed by their trailing characters per suffix-length, so
    each suffix resolves in O(1). Stale waypoints for the matched caches are
    cleared in a single batched DELETE.
    """
    if not extra:
        return 0

    # Build an ends-with index: for each suffix length present, map the cache's
    # trailing chars of that length → (cache_id, gc_code).
    lengths = {len(s) for s in extra if s}
    tail_index: dict[int, dict[str, tuple[int, str]]] = {n: {} for n in lengths}
    for cid, gc in session.query(Cache.id, Cache.gc_code):
        if not gc:
            continue
        for n in lengths:
            if len(gc) >= n:
                tail_index[n].setdefault(gc[-n:], (cid, gc))

    # Resolve each suffix to a (cache_id, gc_code) pair once.
    resolved: dict[str, int] = {}
    resolved_gc: dict[str, str] = {}
    for suffix in extra:
        pair = tail_index.get(len(suffix), {}).get(suffix)
        if pair is not None:
            if keep_ids and pair[0] in keep_ids:
                continue
            resolved[suffix] = pair[0]
            resolved_gc[suffix] = pair[1]
        else:
            # Issue #648: no cache for these waypoints in the database.
            _note_unmatched(unmatched, suffix, extra[suffix])

    if not resolved:
        return 0

    # Batched delete of stale waypoints for every matched cache.
    # #1388: user waypoints stay.
    target_ids = list(set(resolved.values()))
    kept = _delete_file_waypoints(session, target_ids)

    count = 0
    for suffix, wpts in extra.items():
        cache_id = resolved.get(suffix)
        if cache_id is None:
            continue
        parent_gc = resolved_gc.get(suffix)
        for wp in wpts:
            _add_file_waypoint(session, cache_id, parent_gc, wp, kept)
            count += 1

    # Refresh waypoint_count for every matched cache in one SQL pass.
    # flush() is required because autoflush=False; the subquery must see the
    # newly added Waypoint rows before the UPDATE executes.
    if target_ids:
        session.flush()
        for i in range(0, len(target_ids), 500):
            chunk = target_ids[i:i + 500]
            placeholders = ", ".join(str(cid) for cid in chunk)
            session.execute(_sa_text(f"""
                UPDATE caches
                SET waypoint_count = (
                    SELECT COUNT(*) FROM waypoints WHERE waypoints.cache_id = caches.id
                )
                WHERE id IN ({placeholders})
            """))
        session.commit()

    return count


def clear_all_caches(session: Session) -> int:
    """#1415, "Clear database before loading": delete every cache of the
    database of *session* with everything that belongs to it (logs,
    waypoints, attributes, trackables, user notes, companion rows such as
    custom fields) and commit. Returns how many caches were deleted."""
    from opensak.db.cache_delete import delete_caches
    codes = [c for (c,) in session.query(Cache.gc_code)]
    deleted = delete_caches(session, codes)
    session.commit()
    return len(deleted)


def clear_user_flags(session: Session) -> int:
    """#1415, "Clear all user flags first": clear the user flag of every
    cache in the database of *session* and commit. Returns how many were
    set."""
    count = session.query(Cache).filter(Cache.user_flag.is_(True)).update(
        {Cache.user_flag: False}, synchronize_session=False)
    session.commit()
    return count


# ── Public API ────────────────────────────────────────────────────────────────

MAX_ERRORS_SHOWN = 5


class ImportResult:
    """Summary of a GPX/LOC import operation."""

    def __init__(self):
        self.created:   int = 0
        self.updated:   int = 0
        self.skipped:   int = 0
        self.waypoints: int = 0
        # #1415: caches already in the database that only got the user flag
        # ("If matched, only update the user flag"), not in `updated`.
        self.flag_only: int = 0
        # #1415: the caches the import saved (new and updated), for the
        # steps after it (country / state / county lookup).
        self.gc_codes: set[str] = set()
        # #1415: those of gc_codes the import added (were not in the
        # database), for the lookup of locked location fields.
        self.new_codes: set[str] = set()
        # #1415, found status "always": caches set to not found.
        self.found_cleared: int = 0
        # #1415, update mode: caches already in the database it left alone,
        # and new caches it didn't add (not in `skipped`, which counts
        # caches that could not be imported).
        self.not_updated: int = 0
        self.not_added: int = 0
        self.errors:    list[str] = []
        self.warnings:  list[str] = []
        # #1265: stopped early by should_cancel(); what was committed stays.
        self.cancelled: bool = False

    @property
    def total(self) -> int:
        return self.created + self.updated

    def errors_shown(self) -> list[str]:
        """The errors for a summary: the first few, then how many more there are."""
        shown = self.errors[:MAX_ERRORS_SHOWN]
        hidden = len(self.errors) - len(shown)
        if hidden:
            shown.append(tr("import_errors_more", count=hidden))
        return shown

    def __str__(self) -> str:
        lines = [
            f"  Caches created : {self.created}",
            f"  Caches updated : {self.updated}",
            f"  Waypoints added: {self.waypoints}",
            f"  Skipped        : {self.skipped}",
        ]
        if self.flag_only:
            lines.append(f"  Only flagged   : {self.flag_only}")
        if self.not_updated:
            lines.append(f"  Not updated    : {self.not_updated}")
        if self.not_added:
            lines.append(f"  Not added      : {self.not_added}")
        if self.found_cleared:
            lines.append(f"  Set not found  : {self.found_cleared}")
        if self.warnings:
            for w in self.warnings:
                lines.append(f"  ⚠ {w}")
        if self.errors:
            lines.append(f"  Errors         : {len(self.errors)}")
            for e in self.errors_shown():
                lines.append(f"    - {e}")
        return "\n".join(lines)


class _CustomValueImport:
    """#1169: the gsak:CustomData values of the imported caches, written
    to the target database's custom fields (db/custom_fields.py).

    Values are matched to the fields by name and converted to the field's
    type (a value that doesn't fit is stored as it is, as the GSAK
    database import does). Fields the database doesn't have are skipped
    and named in the import summary: they aren't created, since their
    type can't be known from the file. Written per batch, after the
    caches are committed (main database first, then the companion), and
    only for caches that were saved.
    """

    def __init__(self, session: Session):
        bind = session.get_bind()
        database = getattr(getattr(bind, "url", None), "database", None)
        self.db_path = Path(database) if database and database != ":memory:" else None
        self._fields: Optional[dict] = None
        self._pending: list[tuple[str, dict[str, str]]] = []
        self.unknown: set[str] = set()
        self.error: Optional[Exception] = None

    def collect(self, batch: list[dict]) -> None:
        for data in batch:
            custom = data.get("gsak_custom")
            if custom:
                self._pending.append((data["gc_code"], custom))

    def flush(self, saved: dict[str, int]) -> None:
        """Write the collected values of the caches in *saved* (GC code →
        id of the caches the import saved so far)."""
        pending, self._pending = self._pending, []
        if not pending or self.db_path is None or self.error is not None:
            return
        from opensak.db import custom_fields

        try:
            if self._fields is None:
                self._fields = {f.name.lower(): f for f in custom_fields.fields(self.db_path)}
            rows: list[tuple[str, dict]] = []
            for code, values in pending:
                if code not in saved:
                    continue
                parsed: dict = {}
                for name, raw in values.items():
                    field_ = self._fields.get(name.lower())
                    if field_ is None:
                        self.unknown.add(name)
                        continue
                    parsed[field_.name], _ok = custom_fields.convert(field_.type, raw)
                if parsed:
                    rows.append((code, parsed))
            if rows:
                custom_fields.write_values(self.db_path, rows)
        except Exception as exc:
            logger.warning("Could not save the custom field values", exc_info=exc)
            self.error = exc

    def report(self, result: "ImportResult") -> None:
        if self.unknown:
            names = sorted(self.unknown, key=str.lower)
            result.warnings.append(tr(
                "import_custom_fields_unknown", count=len(names), names=", ".join(names)))
        if self.error is not None:
            result.errors.append(tr("import_custom_fields_error", error=self.error))


def _parse_gpx_to_data(
    gpx_path: Path,
    wpts_path: Optional[Path] = None,
    found_symbol: str = FOUND_SYMBOL,
    decode_html: bool = False,
) -> tuple[list[dict], list[dict], dict | None, list[str]]:
    """
    Parse a GPX file into raw data structures without touching the database.

    Returns (caches, extra_wpts, companion_wpts_data, errors).
    Used by import_zip to separate CPU-bound parsing from IO-bound DB writes.
    *found_symbol*, *decode_html* (#1415): see _parse_wpt().
    """
    caches: list[dict] = []
    extra_wpts: list[dict] = []
    errors: list[str] = []

    try:
        creator = _gpx_creator(gpx_path)
        context = _iterparse(gpx_path, events=("end",), tag=None)

        for event, elem in context:
            local_tag = etree.QName(elem).localname

            if local_tag == "wpt":
                try:
                    data = _parse_wpt(elem, creator, found_symbol, decode_html)
                    if data is not None:
                        caches.append(data)
                    else:
                        extra = _parse_extra_wpt(elem)
                        if extra is not None:
                            extra_wpts.append(extra)
                except Exception as e:
                    errors.append(_parse_error(gpx_path.name, _wpt_code(elem), elem.sourceline, e))
                finally:
                    elem.clear()
                    while elem.getprevious() is not None:
                        del elem.getparent()[0]
    except Exception as e:
        errors.append(tr("import_err_fatal_parse", file=gpx_path.name, error=e))

    # Parse companion waypoints file
    companion_data = None
    if wpts_path and wpts_path.exists():
        try:
            wpts_tree = _parse_xml(wpts_path)
            companion_data = _parse_extra_waypoints(wpts_tree)
        except Exception as e:
            errors.append(tr("import_err_waypoints", file=wpts_path.name, error=e))

    return caches, extra_wpts, companion_data, errors


def _count_wpts(gpx_path: Path) -> int:
    count = 0
    for _, elem in _iterparse(gpx_path, events=("end",)):
        if etree.QName(elem).localname == "wpt":
            count += 1
        elem.clear()
    return count


def import_gpx(
    gpx_path: Path,
    session: Session | None = None,
    wpts_path: Optional[Path] = None,
    progress_cb=None,
    batch_size: int = 200,
    should_cancel: Optional[Callable[[], bool]] = None,
    options: "Optional[GpxImportOptions]" = None,
) -> ImportResult:
    """
    Import a single GPX file into the database using streaming for high performance.

    Uses etree.iterparse to handle files of any size without RAM exhaustion.
    A new session is managed internally; when *session* is given it is opened
    on the same database (its bind), otherwise on the active database.

    *should_cancel* (#1265) is asked after each committed batch; once it
    returns True the import stops there and result.cancelled is set — the
    caches committed so far stay, the extra waypoints are not linked.

    *options* (#1415): what the import does besides importing, see
    GpxImportOptions; None = the defaults.
    """
    from opensak.db.database import make_session

    result = ImportResult()
    source = gpx_path.name
    db_session = make_session(_bind_of(session))
    set_flag = options is not None and options.set_user_flag
    locked = _locked_for(options)
    exclude_wpts = options is not None and options.exclude_waypoints
    found_status = options.found_status if options is not None else "found_only"
    parse_options = _parse_options(options)
    kept_ids: set[int] = set()   # caches left alone (only flagged, update mode)
    not_added: set[str] = set()  # new caches the update mode left out
    file_time = (_gpx_file_time(gpx_path)
                 if options is not None and options.update_mode == "newer" else None)

    extra_wpts: list = []
    processed_count = 0

    # Preload existing gc_codes once so new caches skip the per-cache SELECT.
    existing_ids = _load_existing_gc_map(db_session)
    custom_values = _CustomValueImport(db_session)
    _enter_bulk_import_pragmas(db_session)

    try:
        # #1169: GSAK's file or OpenSAK's own (see _parse_wpt()).
        creator = _gpx_creator(gpx_path)
        # Stream the XML using iterparse to avoid loading the entire file into RAM
        context = _iterparse(gpx_path, events=("end",), tag=None)

        # Parsed cache dicts are buffered and written one batch per SAVEPOINT
        # (see _flush_cache_batch). Each dict holds plain Python strings, so the
        # streaming element-clearing below still keeps RAM flat — only up to
        # batch_size dicts are held at a time.
        batch: list[dict] = []

        for event, elem in context:
            # Handle tags regardless of namespace version
            local_tag = etree.QName(elem).localname

            if local_tag == "wpt":
                try:
                    data = _parse_wpt(elem, creator, **parse_options)

                    if data is not None:
                        batch.append(data)
                        processed_count += 1
                        if progress_cb:
                            progress_cb(processed_count)
                    else:
                        # Attempt to parse as an additional waypoint
                        extra = _parse_extra_wpt(elem)
                        if extra is not None:
                            if not exclude_wpts:   # #1415
                                extra_wpts.append(extra)
                        else:
                            result.skipped += 1
                except Exception as e:
                    result.errors.append(_parse_error(source, _wpt_code(elem), elem.sourceline, e))
                    result.skipped += 1
                finally:
                    # CRITICAL: Clear the element and its preceding siblings from memory
                    elem.clear()
                    while elem.getprevious() is not None:
                        del elem.getparent()[0]

                # Flush a full batch to disk and clear the session to save RAM.
                if len(batch) >= batch_size:
                    batch = _flag_only_matched(db_session, batch, existing_ids,
                                               options, result, kept_ids)
                    batch = _apply_update_mode(db_session, batch, existing_ids, options,
                                               result, kept_ids, not_added, file_time)
                    _flush_cache_batch(db_session, batch, source, existing_ids, result,
                                       set_flag, locked, found_status)
                    custom_values.collect(batch)
                    batch.clear()
                    db_session.commit()
                    db_session.expunge_all()
                    custom_values.flush(existing_ids)
                    if should_cancel is not None and should_cancel():
                        result.cancelled = True
                        break

        if result.cancelled:
            custom_values.report(result)
            context.close()   # closes the file now, not when collected
            return result

        # Flush the trailing partial batch and commit the remainder.
        batch = _flag_only_matched(db_session, batch, existing_ids,
                                   options, result, kept_ids)
        batch = _apply_update_mode(db_session, batch, existing_ids, options,
                                   result, kept_ids, not_added, file_time)
        _flush_cache_batch(db_session, batch, source, existing_ids, result, set_flag,
                           locked, found_status)
        custom_values.collect(batch)
        batch.clear()
        db_session.commit()
        custom_values.flush(existing_ids)
        custom_values.report(result)

        # Handle Extra Waypoints (Deduplication and Linking)
        if extra_wpts:
            seen = set()
            unique_wpts = []
            for wp in extra_wpts:
                key = (wp.get("suffix"), wp.get("prefix"), wp.get("name"))
                if key not in seen:
                    seen.add(key)
                    unique_wpts.append(wp)
            
            unique_wpts = _without_wpts_of(unique_wpts, not_added)
            unmatched: list[str] = []
            result.waypoints += _insert_extra_wpts(db_session, unique_wpts, unmatched=unmatched,
                                                   keep_ids=kept_ids)
            db_session.commit()
            _report_unmatched_wpts(result, unmatched)

        # Process companion waypoint files (_wpts.gpx) if present
        # (#1415: not when the additional waypoints are excluded)
        if wpts_path and wpts_path.exists() and not exclude_wpts:
            try:
                wpts_tree = _parse_xml(wpts_path)
                extra_data = _parse_extra_waypoints(wpts_tree)
                _drop_companion_wpts_of(extra_data, not_added)
                companion_unmatched: list[str] = []
                result.waypoints += _link_extra_waypoints(
                    db_session, extra_data, unmatched=companion_unmatched,
                    keep_ids=kept_ids)
                db_session.commit()
                _report_unmatched_wpts(result, companion_unmatched)
            except Exception as e:
                result.errors.append(tr("import_err_waypoints", file=wpts_path.name, error=e))

    except Exception as e:
        db_session.rollback()
        result.errors.append(tr("import_err_fatal", file=source, error=e))
    finally:
        _exit_bulk_import_pragmas(db_session)
        db_session.close()

    return result

def import_zip(
    zip_path: Path,
    session: Session | None = None,
    progress_cb=None,
    should_cancel: Optional[Callable[[], bool]] = None,
    options: "Optional[GpxImportOptions]" = None,
) -> ImportResult:
    """
    High-performance parallel ZIP import.

    Strategy:
    1. Parse all GPX files in parallel threads (CPU-bound, no DB access).
    2. Write all parsed data to the database sequentially (IO-bound, single session).

    *should_cancel* is as for import_gpx(): asked after parsing and after
    each committed batch. *options*: as for import_gpx().
    """
    from concurrent.futures import ThreadPoolExecutor
    from opensak.db.database import make_session
    import zipfile

    overall_result = ImportResult()

    if not zipfile.is_zipfile(zip_path):
        overall_result.errors.append(tr("import_err_bad_zip", file=zip_path.name))
        return overall_result

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(tmp)

        # Classify GPX files by content, not by name.
        all_gpx = sorted(tmp.glob("*.gpx"))
        companions = [f for f in all_gpx if _is_companion_gpx(f)]
        gpx_files  = [f for f in all_gpx if f not in set(companions)]

        if not gpx_files:
            overall_result.errors.append(tr("import_err_no_gpx"))
            return overall_result

        # Step 1: Parse all main GPX files in parallel (pure CPU, no DB).
        # Companions are processed in step 3 after all caches are written so
        # _link_extra_waypoints can match them against the full cache table.
        parsed_files = []
        with ThreadPoolExecutor(max_workers=min(8, len(gpx_files))) as executor:
            futures = {
                executor.submit(_parse_gpx_to_data, gpx_path, None,
                                **_parse_options(options)): gpx_path
                for gpx_path in gpx_files
            }
            for future in futures:
                try:
                    caches, extra_wpts, _, errors = future.result()
                    parsed_files.append((futures[future], caches, extra_wpts))
                    overall_result.errors.extend(errors)
                except Exception as e:
                    overall_result.errors.append(f"Parse error: {str(e)}")

        def _cancelled() -> bool:
            if should_cancel is not None and should_cancel():
                overall_result.cancelled = True
            return overall_result.cancelled

        if _cancelled():
            return overall_result

        # Step 2: Write all parsed cache data sequentially (single session).
        db_session = make_session(_bind_of(session))
        existing_ids = _load_existing_gc_map(db_session)
        custom_values = _CustomValueImport(db_session)
        set_flag = options is not None and options.set_user_flag
        locked = _locked_for(options)
        exclude_wpts = options is not None and options.exclude_waypoints
        found_status = options.found_status if options is not None else "found_only"
        kept_ids: set[int] = set()   # caches left alone (only flagged, update mode)
        not_added: set[str] = set()  # new caches the update mode left out
        newer = options is not None and options.update_mode == "newer"
        _enter_bulk_import_pragmas(db_session)
        try:
            for gpx_path, caches, extra_wpts in parsed_files:
                source = gpx_path.name
                # The extracted files lose their dates: the zip's is used.
                file_time = _gpx_file_time(gpx_path, fallback=zip_path) if newer else None

                for i in range(0, len(caches), 200):
                    chunk = _flag_only_matched(db_session, caches[i:i + 200], existing_ids,
                                               options, overall_result, kept_ids)
                    chunk = _apply_update_mode(db_session, chunk, existing_ids, options,
                                               overall_result, kept_ids, not_added, file_time)
                    _flush_cache_batch(
                        db_session, chunk, source,
                        existing_ids, overall_result, set_flag, locked, found_status,
                    )
                    custom_values.collect(chunk)
                    db_session.commit()
                    custom_values.flush(existing_ids)
                    if _cancelled():
                        break
                db_session.expunge_all()
                if overall_result.cancelled:
                    custom_values.report(overall_result)
                    return overall_result

                if extra_wpts and not exclude_wpts:   # #1415
                    seen: set = set()
                    unique_wpts: list = []
                    for wp in extra_wpts:
                        key = (wp.get("suffix"), wp.get("prefix"), wp.get("name"))
                        if key not in seen:
                            seen.add(key)
                            unique_wpts.append(wp)
                    unique_wpts = _without_wpts_of(unique_wpts, not_added)
                    zip_unmatched: list[str] = []
                    overall_result.waypoints += _insert_extra_wpts(
                        db_session, unique_wpts, unmatched=zip_unmatched,
                        keep_ids=kept_ids)
                    db_session.commit()
                    _report_unmatched_wpts(overall_result, zip_unmatched)

            custom_values.report(overall_result)

            # Step 3: Link all companion files against the now-complete cache table.
            for companion_path in [] if exclude_wpts else companions:   # #1415
                try:
                    wpts_tree = _parse_xml(companion_path)
                    companion_data = _parse_extra_waypoints(wpts_tree)
                    _drop_companion_wpts_of(companion_data, not_added)
                    zip_companion_unmatched: list[str] = []
                    overall_result.waypoints += _link_extra_waypoints(
                        db_session, companion_data, unmatched=zip_companion_unmatched,
                        keep_ids=kept_ids)
                    db_session.commit()
                    _report_unmatched_wpts(overall_result, zip_companion_unmatched)
                except Exception as e:
                    overall_result.errors.append(
                        tr("import_err_waypoints", file=companion_path.name, error=e))

        except Exception:
            db_session.rollback()
            raise
        finally:
            _exit_bulk_import_pragmas(db_session)
            db_session.close()

    return overall_result

def import_loc(loc_path: Path, session: Session) -> ImportResult:
    """
    Import a .loc file into the database.

    .loc files only contain GC code, name, and coordinates.
    A warning is added to the result informing the user about missing data.
    """
    result = ImportResult()
    source = loc_path.name

    result.warnings.append(tr("import_loc_warning"))

    try:
        tree = _parse_xml(loc_path)
    except etree.XMLSyntaxError as e:
        result.errors.append(tr("import_err_fatal_parse", file=loc_path.name, error=e))
        return result

    root = tree.getroot()

    for wpt_el in root.iter("waypoint"):
        try:
            data = _parse_loc_waypoint(wpt_el)
        except Exception as e:
            name_el = wpt_el.find("name")
            code = name_el.get("id") if name_el is not None else None
            result.errors.append(_parse_error(source, code, wpt_el.sourceline, e))
            result.skipped += 1
            continue

        if data is None:
            result.skipped += 1
            continue

        try:
            _, created = _upsert_cache(session, data, source)
            if created:
                result.created += 1
            else:
                result.updated += 1
        except Exception as e:
            result.errors.append(_db_error(data, source, e))
            result.skipped += 1

    return result
