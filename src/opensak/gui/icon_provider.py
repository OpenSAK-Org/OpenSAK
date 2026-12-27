"""
src/opensak/gui/icon_provider.py — OpenSAK cache icon provider

Leverer QIcon og QPixmap for cache-typer, størrelser og kort-pins.
Bruger SVG filer fra assets/icons/ mapperne hvis de findes,
med fallback til håndlavede SVG strenge.

Brug:
    from opensak.gui.icon_provider import (
        get_cache_type_icon,
        get_cache_size_icon,
        get_cache_type_pixmap,
        get_map_pin_html,
    )

    icon = get_cache_type_icon("traditional")   # QIcon 32x32
    icon = get_cache_type_icon("found")         # status-variant
    size = get_cache_size_icon("micro")         # QIcon 32x32
    pin  = get_map_pin_html("mystery")          # HTML til Leaflet divIcon
"""

from __future__ import annotations
from pathlib import Path
from functools import lru_cache

from PySide6.QtGui import QIcon, QImage, QPixmap, QPainter
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtSvg import QSvgRenderer


# ── Asset paths ───────────────────────────────────────────────────────────────

_ASSETS_DIR = Path(__file__).parent.parent / "assets" / "icons"
_CACHE_TYPES_DIR = _ASSETS_DIR / "cache_types"
_CACHE_FOUND_DIR = _ASSETS_DIR / "cache_found"

# Issue #1443: Geocaching.com's official cache type icons (#1442), used with
# permission from Groundspeak. They are read as they are — never through the
# user's custom icons folder, and never changed (see NOTICE.txt there).
_OFFICIAL_CACHE_TYPES_DIR = (
    Path(__file__).parent.parent / "assets" / "geocaching" / "cache_types"
)
# Issue #1445: Geocaching.com's official attribute icons (#1442), same terms.
_OFFICIAL_ATTRIBUTES_DIR = (
    Path(__file__).parent.parent / "assets" / "geocaching" / "attributes"
)

# Issue #519 follow-up: bundled offline HTML reference listing every custom
# icon file name, recommended canvas size and tips (Inkscape, Plain SVG
# export, etc.) — opened from Settings → Advanced via QDesktopServices, so
# it must be a real file on disk rather than generated at runtime.
_ICON_GUIDE_PATH = Path(__file__).parent.parent / "assets" / "icon_guide.html"


def get_icon_guide_path() -> Path:
    """Sti til den bundlede HTML icon-navngivnings-guide (issue #519 follow-up)."""
    return _ICON_GUIDE_PATH


# ── Mapping: intern nøgle → SVG filnavn (uden .svg) ──────────────────────────

_TYPE_FILE_MAP: dict[str, str] = {
    "traditional":           "traditional_cache",
    "multi":                 "multi_cache",
    "mystery":               "mystery_cache",
    "letterbox":             "letterbox_hybrid",
    "wherigo":               "wherigo_cache",
    "earthcache":            "earthcache",
    "virtual":               "virtual_cache",
    "webcam":                "webcam_cache",
    "event":                 "event_cache",
    "cito":                  "cache_in_trash_out_event",
    "mega_event":            "mega_event_cache",
    "giga_event":            "giga_event_cache",
    "lab_cache":             "adventure_lab",
    "gps_adventures":        "gps_adventures_maze",
    "community_celebration": "community_celebration_event",
    "locationless":          "locationless_cache",
    "project_ape":           "project_ape_cache",
    "geocaching_hq":         "geocaching_hq_cache",
    "geocaching_hq_celebration": "geocaching_hq_celebration",
    "geocaching_hq_block_party": "geocaching_hq_block_party",
    # Custom waypoint-typer (CUSTOM_WP_TYPES i utils/constants.py). Disse er
    # ikke Groundspeak cache-typer, men brugerens egne waypoints (parkering,
    # hotel osv. til fx en biltur) — separate filnavne så de kan overskrives
    # uafhængigt af cache-type-ikonerne via samme bruger-icons/cache_types/
    # mekanisme som issue #519.
    "parking_area":          "parking_area",
    "trailhead":             "trailhead",
    "stage":                 "stage_waypoint",
    "final_location":        "final_location",
    "reference_point":       "reference_point",
    "waypoint":              "waypoint",
    "hotel_poi":             "hotel_poi",
    "custom_wp":             "custom_waypoint",
}


# Issue #1443: internal key → official Geocaching.com icon file (without
# .svg) for the "official" icon set. Keys not listed here (custom waypoint
# types, statuses, unknown types) use the OpenSAK classic icon instead.
_OFFICIAL_TYPE_FILE_MAP: dict[str, str] = {
    "traditional":               "cache_icon_type_traditional",
    "multi":                     "cache_icon_type_multi",
    "mystery":                   "cache_icon_type_mystery",
    "letterbox":                 "cache_icon_type_letterbox",
    "wherigo":                   "cache_icon_type_wherigo",
    "earthcache":                "cache_icon_type_earth",
    "virtual":                   "cache_icon_type_virtual",
    "webcam":                    "cache_icon_type_webcam",
    "event":                     "cache_icon_type_event",
    "cito":                      "cache_icon_type_cito",
    "mega_event":                "cache_icon_type_mega",
    "giga_event":                "cache_icon_type_giga",
    "lab_cache":                 "Adventure_Lab_App_Icon_24x",
    "gps_adventures":            "cache_icon_type_gspa",
    "community_celebration":     "cache_icon_type_laf10",
    "locationless":              "cache_icon_type_locationless",
    "project_ape":               "cache_icon_type_ape",
    "geocaching_hq":             "cache_icon_type_hq",
    "geocaching_hq_celebration": "cache_icon_type_laf_02",
    "geocaching_hq_block_party": "cache_icon_type_blockparty",
}


# Issue #1445: Groundspeak attribute ID (utils.constants.ATTRIBUTES) → official
# attribute icon file (without .svg). Every ID has one except 70 (Power
# trail), which was not in the files Geocaching HQ sent — it gets OpenSAK's
# own placeholder until it is. attr_AR matches no known ID and is unused.
_OFFICIAL_ATTRIBUTE_FILE_MAP: dict[int, str] = {
    # Permissions
    1: "attr_dogs", 32: "attr_bike", 33: "attr_moto", 34: "attr_quad",
    35: "attr_car", 36: "attr_snowmobile", 37: "attr_horses",
    38: "attr_campfire", 46: "attr_rv",
    # Conditions
    6: "attr_kids", 7: "attr_time", 8: "attr_scenic", 9: "attr_hike",
    10: "attr_climb", 11: "attr_wade", 12: "attr_swim", 13: "attr_247",
    14: "attr_night", 15: "attr_winter", 40: "attr_stealth", 42: "attr_nm",
    43: "attr_livestock", 47: "attr_puzzle", 52: "attr_nightcache",
    53: "attr_parkgrab", 54: "attr_abandoned", 55: "attr_short",
    56: "attr_medium", 57: "attr_long", 62: "attr_seasonal",
    63: "attr_tourist", 65: "attr_frontyard", 66: "attr_team",
    69: "attr_Bonus_Cache", 71: "attr_Challenge_Cache",
    # Special
    45: "attr_laf", 61: "attr_partnership", 67: "attr_geotour",
    72: "attr_Native_Solution_Checker",
    # Equipment
    2: "attr_fee", 3: "attr_climbgear", 4: "attr_boat", 5: "attr_scuba",
    44: "attr_flashlight", 48: "attr_uv", 49: "attr_snowshoe", 50: "attr_ski",
    51: "attr_tool", 60: "attr_beacon", 64: "attr_treeclimb",
    # Hazards
    17: "attr_poisonous", 18: "attr_animals", 19: "attr_tick", 20: "attr_mine",
    21: "attr_cliff", 22: "attr_hunt", 23: "attr_danger", 39: "attr_thorns",
    # Facilities
    24: "attr_wheelchair", 25: "attr_park", 26: "attr_transport",
    27: "attr_water", 28: "attr_restroom", 29: "attr_phone", 30: "attr_picnic",
    31: "attr_camp", 41: "attr_stroller", 58: "attr_fuel", 59: "attr_food",
}
_OFFICIAL_ATTRIBUTE_STRIKE = "attr_strike"   # overlay for "no" (approved)

# OpenSAK's own placeholder for an attribute without an official icon.
_ATTRIBUTE_PLACEHOLDER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40" width="40" height="40">'
    '<rect x="1.5" y="1.5" width="37" height="37" rx="5" fill="#ffffff" '
    'stroke="#8a8a8a" stroke-width="3"/>'
    '<path d="M14.5 15 A5.5 5.5 0 1 1 22 20 C20.5 20.8 20 21.8 20 23.5 V24.5" '
    'fill="none" stroke="#8a8a8a" stroke-width="3.2" stroke-linecap="round"/>'
    '<circle cx="20" cy="30" r="2" fill="#8a8a8a"/>'
    '</svg>'
)


# ── Mapping: database cache_type streng → intern nøgle ───────────────────────

_DB_TYPE_KEY_MAP: dict[str, str] = {
    "traditional cache":             "traditional",
    "multi-cache":                   "multi",
    "mystery cache":                 "mystery",
    "unknown cache":                 "mystery",
    "letterbox hybrid":              "letterbox",
    "wherigo cache":                 "wherigo",
    "earthcache":                    "earthcache",
    "virtual cache":                 "virtual",
    "webcam cache":                  "webcam",
    "event cache":                   "event",
    "cache in trash out event":      "cito",
    "mega-event cache":              "mega_event",
    "giga-event cache":              "giga_event",
    "lab cache":                     "lab_cache",
    "community celebration event":   "community_celebration",
    "gps adventures maze":           "gps_adventures",
    "gps adventures maze exhibit":   "gps_adventures",
    "gps adventures exhibit":        "gps_adventures",
    # Issue #756: Geocaching.com's own GPX export uses the literal raw
    # <groundspeak:type> value "Lost and Found Event Caches" for Community
    # Celebration Event caches — not "Event Cache" as previously assumed
    # (see the importer's #591 fallback). Confirmed against a real-world
    # export (88 CCE caches, only 16 of which even mention "CCE"/"community
    # celebration" in the cache name). Alias it directly here so the icon
    # resolves correctly regardless of which importer path stored the raw
    # string verbatim.
    "lost and found event caches":   "community_celebration",
    "locationless (reverse) cache":  "locationless",
    "project a.p.e. cache":          "project_ape",
    "groundspeak hq":                "geocaching_hq",
    "geocaching hq cache":           "geocaching_hq",
    "geocaching hq celebration":     "geocaching_hq_celebration",
    "geocaching hq block party":     "geocaching_hq_block_party",
    # CUSTOM_WP_TYPES (utils/constants.py) — explicit entries so e.g.
    # "Hotel/POI" doesn't fall through _normalize_key() with a stray "/"
    # left in the key (it only strips spaces and dashes).
    "parking area":                  "parking_area",
    "trailhead":                     "trailhead",
    "stage":                         "stage",
    "final location":                "final_location",
    "reference point":               "reference_point",
    "waypoint":                      "waypoint",
    "hotel/poi":                     "hotel_poi",
    "custom":                        "custom_wp",
}


# ── SVG fil læsning ───────────────────────────────────────────────────────────

@lru_cache(maxsize=128)
def _read_svg_file(path: Path) -> str | None:
    """Læs SVG fil og returner indhold som streng. None hvis filen ikke findes."""
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None


@lru_cache(maxsize=1)
def _user_icons_dir() -> Path | None:
    """
    Sti til brugerens custom-icons mappe (issue #519), eller None ved fejl.

    Issue #540: denne kaldes fra hvert eneste ikon-opslag (cache-type-ikon +
    found-smiley pr. cache-række, plus de faste UI-ikoner) — dvs. potentielt
    titusindvis af gange pr. tabel-refresh på en stor database. Uden caching
    udløser hvert kald hele get_icons_dir() -> get_app_data_dir() ->
    get_install_dir()-kæden, som laver en fil-eksistens-tjek, en JSON-læsning
    OG fire separate mkdir()-kald PR. KALD. Det er normalt hurtigt på et
    almindeligt filsystem, men bliver katastrofalt langsomt når hvert enkelt
    filsystem-kald bliver opsnappet synkront af en antivirus-minifilter-driver
    (meget almindeligt for netop mkdir/fil-læsning på Windows) — titusindvis
    af kald á få millisekunder giver samlet set titusindvis af millisekunder,
    uden at CPU eller diskaktivitet nogensinde ser høj ud i Task Manager
    (matcher rapportøren i #540 præcist: lav CPU, lav disk, men alligevel
    45-60 sekunders "Not Responding" ved skift til/filtrering af en stor
    database — introduceret med #519, findes ikke i beta.5).

    Mappen ændrer sig ikke i løbet af en kørende session, så det er sikkert
    at cache resultatet — ligesom _read_svg_file() allerede gør nedenfor.
    """
    try:
        from opensak.config import get_icons_dir
        return get_icons_dir()
    except Exception:
        return None


def _read_svg_with_user_override(filename: str, bundled_dir: Path, user_subdir: str) -> str | None:
    """
    Læs en SVG fil, med brugerens custom-icons mappe (issue #519) tjekket
    FØRST, og fald tilbage til det bundlede asset hvis filen mangler eller
    ikke kan parses. Filnavnet matcher 1:1 den bundlede asset-struktur, så
    det matcher OpenSAK Custom Icons Guide.
    """
    user_dir = _user_icons_dir()
    if user_dir is not None:
        svg = _read_svg_file(user_dir / user_subdir / f"{filename}.svg")
        if svg:
            return svg
    return _read_svg_file(bundled_dir / f"{filename}.svg")


def _get_ui_icon_svg(filename: str, default_svg: str) -> str:
    """
    Hent SVG for et af de faste, enkeltstående UI-ikoner (Corrected
    coordinates, Premium, Fav. points, Trackables — issue #519 follow-up).

    Disse har intet bundlet asset-fil at falde tilbage til — kun en
    hardkodet SVG-streng i denne fil — så opslags-rækkefølgen er:
    brugerens icons/ui/<filename>.svg, ellers default_svg.
    """
    user_dir = _user_icons_dir()
    if user_dir is not None:
        svg = _read_svg_file(user_dir / "ui" / f"{filename}.svg")
        if svg:
            return svg
    return default_svg


@lru_cache(maxsize=1)
def active_icon_set() -> str:
    """
    Issue #1443: the icon set in use, "official" or "classic" (see
    opensak.gui.settings.ICON_SETS). Cached like _user_icons_dir(): it is
    asked for on every icon lookup. reload_icons() clears it when the user
    picks another set in Settings.
    """
    try:
        from opensak.gui.settings import ICON_SETS, default_icon_set
        from opensak.settings_store import get_store
        value = get_store().get("display.icon_set")
        if value in ICON_SETS:
            return str(value)
        # Same rule as AppSettings.icon_set, but with the already cached
        # custom icons folder (#540: no extra get_icons_dir() round trip).
        return default_icon_set(_user_icons_dir())
    except Exception:
        return "official"


def _is_official() -> bool:
    return active_icon_set() == "official"


def _get_official_type_svg(key: str) -> str | None:
    """Issue #1443: the official Geocaching.com icon for *key*, or None."""
    filename = _OFFICIAL_TYPE_FILE_MAP.get(key)
    if not filename:
        return None
    return _read_svg_file(_OFFICIAL_CACHE_TYPES_DIR / f"{filename}.svg")


def _get_type_svg(key: str, official: bool | None = None) -> str | None:
    """
    Hent SVG streng for en cache type fra disk.

    Issue #1443: with the "official" icon set, Geocaching.com's own icon
    comes first and the user's custom icons folder is never consulted for
    it. Anything without an official icon (custom waypoint types) — and
    every type with the "classic" set — uses the OpenSAK classic icon, with
    the user's override first (#519).

    *official* overrides the icon set in use; None follows it.
    """
    if _is_official() if official is None else official:
        svg = _get_official_type_svg(key)
        if svg:
            return svg
    filename = _TYPE_FILE_MAP.get(key)
    if not filename:
        return None
    return _read_svg_with_user_override(filename, _CACHE_TYPES_DIR, "cache_types")


# ── Internal helpers (fallback SVG strenge) ───────────────────────────────────

def _size_circle(label: str, fill: str = "#3498db", stroke: str = "#2980b9") -> str:
    """Generate a circular size-badge SVG."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        f'<circle cx="16" cy="16" r="13" fill="{fill}" stroke="{stroke}" stroke-width="1"/>'
        f'<text x="16" y="21" text-anchor="middle" font-size="11" font-weight="700" '
        f'fill="white" font-family="sans-serif">{label}</text>'
        f'</svg>'
    )


def _box(fill: str, stroke: str, inner: str = "") -> str:
    """Standard cache box with lid SVG."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        f'<rect x="4" y="8" width="24" height="7" rx="2" fill="{stroke}" stroke="{stroke}" stroke-width="0.5"/>'
        f'<rect x="6" y="14" width="20" height="13" rx="2" fill="{fill}" stroke="{stroke}" stroke-width="1"/>'
        f'<rect x="13" y="17" width="6" height="4" rx="1" fill="white" opacity="0.75"/>'
        f'{inner}'
        f'</svg>'
    )


def _box_text(fill: str, stroke: str, text: str) -> str:
    """Box with text label over clasp."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        f'<rect x="4" y="8" width="24" height="7" rx="2" fill="{stroke}" stroke="{stroke}" stroke-width="0.5"/>'
        f'<rect x="6" y="14" width="20" height="13" rx="2" fill="{fill}" stroke="{stroke}" stroke-width="1"/>'
        f'<text x="16" y="24" text-anchor="middle" font-size="9" font-weight="700" '
        f'fill="white" font-family="sans-serif">{text}</text>'
        f'</svg>'
    )


def _calendar(badge: str, extra: str = "") -> str:
    """Red event calendar SVG with badge text and optional extra SVG elements."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        f'<rect x="4" y="9" width="24" height="19" rx="2" fill="#e74c3c" stroke="#c0392b" stroke-width="1"/>'
        f'<rect x="4" y="9" width="24" height="8" rx="2" fill="#c0392b"/>'
        f'<circle cx="11" cy="9" r="2.5" fill="#7f8c8d"/>'
        f'<circle cx="21" cy="9" r="2.5" fill="#7f8c8d"/>'
        f'<text x="16" y="24" text-anchor="middle" font-size="9" font-weight="700" '
        f'fill="white" font-family="sans-serif">{badge}</text>'
        f'{extra}'
        f'</svg>'
    )


# ── Fallback SVG data (bruges hvis SVG filer ikke findes) ─────────────────────

_FALLBACK_SVGS: dict[str, str] = {
    "traditional":           _box("#2ecc71", "#27ae60"),
    "multi":                 _box_text("#e67e22", "#ca6f1e", "2+"),
    "mystery":               _box_text("#3498db", "#2980b9", "?"),
    "letterbox": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#7b3f00" stroke="#7b3f00" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#a0522d" stroke="#7b3f00" stroke-width="1"/>'
        '<circle cx="12" cy="21" r="3.5" fill="#d4a76a" opacity="0.9"/>'
        '<circle cx="20" cy="21" r="3.5" fill="#d4a76a" opacity="0.9"/>'
        '</svg>'
    ),
    "wherigo": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#17a589" stroke="#17a589" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#1abc9c" stroke="#17a589" stroke-width="1"/>'
        '<polygon points="16,16 21,26 16,23 11,26" fill="white" opacity="0.9"/>'
        '</svg>'
    ),
    "earthcache": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<circle cx="16" cy="18" r="12" fill="#27ae60" stroke="#1e8449" stroke-width="1"/>'
        '<ellipse cx="12" cy="15" rx="5" ry="7" fill="#f0e68c" opacity="0.85"/>'
        '<ellipse cx="20" cy="20" rx="4" ry="5" fill="#f0e68c" opacity="0.85"/>'
        '</svg>'
    ),
    "virtual": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="none" stroke="#8e44ad" '
        'stroke-width="2" stroke-dasharray="3,2"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="none" stroke="#8e44ad" '
        'stroke-width="1.5" stroke-dasharray="3,2"/>'
        '<text x="16" y="24" text-anchor="middle" font-size="10" font-weight="700" '
        'fill="#8e44ad" font-family="sans-serif">V</text>'
        '</svg>'
    ),
    "webcam": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="3" y="11" width="20" height="14" rx="3" fill="#7f8c8d" stroke="#616a6b" stroke-width="1"/>'
        '<rect x="23" y="14" width="7" height="5" rx="1" fill="#95a5a6" stroke="#616a6b" stroke-width="0.8"/>'
        '<circle cx="13" cy="18" r="5" fill="#95a5a6" stroke="#616a6b" stroke-width="0.8"/>'
        '<circle cx="13" cy="18" r="3" fill="#2c3e50"/>'
        '<circle cx="13" cy="18" r="1.5" fill="#3498db"/>'
        '</svg>'
    ),
    "lab_cache": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="12" y="3" width="8" height="7" rx="1.5" fill="#9b59b6" stroke="#7d3c98" stroke-width="1"/>'
        '<path d="M12,9 L6,24 Q6,29 16,29 Q26,29 26,24 L20,9 Z" '
        'fill="#d7bde2" stroke="#9b59b6" stroke-width="1.2"/>'
        '<path d="M8,20 Q8,29 16,29 Q24,29 24,20 Z" fill="#9b59b6" opacity="0.8"/>'
        '<circle cx="13" cy="17" r="2" fill="white" opacity="0.7"/>'
        '<circle cx="19" cy="22" r="1.5" fill="white" opacity="0.7"/>'
        '</svg>'
    ),
    "gps_adventures": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="3" y="3" width="26" height="26" rx="3" fill="#16a085" stroke="#0e6655" stroke-width="1"/>'
        '<polyline points="7,7 7,16 13,16 13,10 19,10 19,20 25,20 25,25 16,25" '
        'fill="none" stroke="white" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        '<circle cx="7" cy="7" r="2.5" fill="#f1c40f"/>'
        '<circle cx="16" cy="25" r="2.5" fill="#e74c3c"/>'
        '</svg>'
    ),
    "event":                 _calendar("E"),
    "cito":                  _calendar("C"),
    "mega_event":            _calendar("M"),
    "giga_event":            _calendar(
        "G",
        '<polygon points="16,2 17.2,6 21,6 18,8.5 19.2,12.5 16,10 12.8,12.5 14,8.5 11,6 14.8,6" '
        'fill="#f1c40f" stroke="#e67e22" stroke-width="0.5"/>',
    ),
    "community_celebration": _calendar(
        "CC",
        '<circle cx="5" cy="7" r="2" fill="#f1c40f"/>'
        '<circle cx="27" cy="7" r="2" fill="#2ecc71"/>'
        '<circle cx="3" cy="19" r="2" fill="#3498db"/>'
        '<circle cx="29" cy="19" r="2" fill="#9b59b6"/>',
    ),
    "found": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#27ae60" stroke="#27ae60" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#2ecc71" stroke="#27ae60" stroke-width="1"/>'
        '<rect x="13" y="17" width="6" height="4" rx="1" fill="white" opacity="0.75"/>'
        '<circle cx="25" cy="9" r="7" fill="#f39c12" stroke="white" stroke-width="1.5"/>'
        '<polyline points="21,9 24,12 29,6" fill="none" stroke="white" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "dnf": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#922b21" stroke="#922b21" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#c0392b" stroke="#922b21" stroke-width="1"/>'
        '<rect x="13" y="17" width="6" height="4" rx="1" fill="white" opacity="0.75"/>'
        '<circle cx="25" cy="9" r="7" fill="#e74c3c" stroke="white" stroke-width="1.5"/>'
        '<line x1="21" y1="5" x2="29" y2="13" stroke="white" stroke-width="2" stroke-linecap="round"/>'
        '<line x1="29" y1="5" x2="21" y2="13" stroke="white" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "disabled": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#7f8c8d" stroke="#616a6b" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#95a5a6" stroke="#7f8c8d" stroke-width="1"/>'
        '<line x1="4" y1="6" x2="28" y2="30" stroke="#e74c3c" stroke-width="2.5" stroke-linecap="round"/>'
        '</svg>'
    ),
    "archived": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#616a6b" stroke="#4a4a4a" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#7f8c8d" stroke="#616a6b" stroke-width="1"/>'
        '<line x1="10" y1="18" x2="22" y2="18" stroke="white" stroke-width="1.5" opacity="0.8"/>'
        '<line x1="10" y1="21" x2="22" y2="21" stroke="white" stroke-width="1.5" opacity="0.8"/>'
        '<line x1="10" y1="24" x2="22" y2="24" stroke="white" stroke-width="1.5" opacity="0.8"/>'
        '</svg>'
    ),
    "unknown": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="8" width="24" height="7" rx="2" fill="#95a5a6" stroke="#7f8c8d" stroke-width="0.5"/>'
        '<rect x="6" y="14" width="20" height="13" rx="2" fill="#bdc3c7" stroke="#95a5a6" stroke-width="1"/>'
        '<text x="16" y="24" text-anchor="middle" font-size="10" font-weight="700" '
        'fill="#7f8c8d" font-family="sans-serif">?</text>'
        '</svg>'
    ),
    # ── Custom waypoint types (CUSTOM_WP_TYPES) ──────────────────────────────
    "parking_area": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="4" y="4" width="24" height="24" rx="4" fill="#2563a8" stroke="#1a4c85" stroke-width="1.5"/>'
        '<text x="16" y="23" text-anchor="middle" font-size="16" font-weight="700" '
        'fill="white" font-family="sans-serif">P</text>'
        '</svg>'
    ),
    "trailhead": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<rect x="14.5" y="6" width="3" height="24" rx="1" fill="#7b5e3b"/>'
        '<polygon points="17,10 29,10 26,14 29,18 17,18" fill="#2e8b57" stroke="#1e5f3a" stroke-width="1"/>'
        '<polygon points="15,20 3,20 6,24 3,28 15,28" fill="#e67e22" stroke="#ca6f1e" stroke-width="1"/>'
        '</svg>'
    ),
    "stage": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<path d="M16,3 C10,3 6,7.5 6,13 C6,20 16,29 16,29 C16,29 26,20 26,13 C26,7.5 22,3 16,3 Z" '
        'fill="#8e44ad" stroke="#6c3483" stroke-width="1"/>'
        '<circle cx="16" cy="13" r="7" fill="white"/>'
        '<text x="16" y="17" text-anchor="middle" font-size="10" font-weight="700" '
        'fill="#8e44ad" font-family="sans-serif">S</text>'
        '</svg>'
    ),
    "final_location": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<circle cx="16" cy="16" r="13" fill="#c0392b" stroke="#8e2418" stroke-width="1"/>'
        '<circle cx="16" cy="16" r="9" fill="white"/>'
        '<circle cx="16" cy="16" r="5" fill="#c0392b"/>'
        '<circle cx="16" cy="16" r="1.8" fill="white"/>'
        '</svg>'
    ),
    "reference_point": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<path d="M16,3 C10,3 6,7.5 6,13 C6,20 16,29 16,29 C16,29 26,20 26,13 C26,7.5 22,3 16,3 Z" '
        'fill="#17a589" stroke="#117864" stroke-width="1"/>'
        '<circle cx="16" cy="13" r="7" fill="white"/>'
        '<text x="16" y="17" text-anchor="middle" font-size="10" font-weight="700" '
        'fill="#17a589" font-family="sans-serif">R</text>'
        '</svg>'
    ),
    "waypoint": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<path d="M16,3 C10,3 6,7.5 6,13 C6,20 16,29 16,29 C16,29 26,20 26,13 C26,7.5 22,3 16,3 Z" '
        'fill="#5d6d7e" stroke="#34495e" stroke-width="1"/>'
        '<circle cx="16" cy="13" r="5" fill="white"/>'
        '</svg>'
    ),
    "hotel_poi": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<polygon points="16,4 28,14 24,14 24,28 8,28 8,14 4,14" fill="#e67e22" stroke="#ca6f1e" stroke-width="1"/>'
        '<rect x="13" y="19" width="6" height="9" fill="white" opacity="0.9"/>'
        '<rect x="10" y="15" width="4" height="4" fill="white" opacity="0.85"/>'
        '<rect x="18" y="15" width="4" height="4" fill="white" opacity="0.85"/>'
        '</svg>'
    ),
    "custom_wp": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
        '<path d="M16,3 C10,3 6,7.5 6,13 C6,20 16,29 16,29 C16,29 26,20 26,13 C26,7.5 22,3 16,3 Z" '
        'fill="#616a6b" stroke="#424949" stroke-width="1"/>'
        '<circle cx="16" cy="13" r="7" fill="white"/>'
        '<polygon points="16,8 17.5,11.5 21.2,12 18.5,14.3 19.3,18 16,16 12.7,18 13.5,14.3 10.8,12 14.5,11.5" '
        'fill="#616a6b"/>'
        '</svg>'
    ),
}

_CACHE_SIZE_SVGS: dict[str, str] = {
    "nano":       _size_circle("N"),
    "micro":      _size_circle("Mi"),
    "small":      _size_circle("S"),
    "regular":    _size_circle("R"),
    "large":      _size_circle("L"),
    "other":      _size_circle("?",  "#95a5a6", "#7f8c8d"),
    "not_chosen": _size_circle("—",  "#bdc3c7", "#95a5a6"),
}

# ── Map pin farver (til Leaflet divIcon pins) ─────────────────────────────────

_PIN_COLORS: dict[str, str] = {
    "traditional":           "#2ecc71",
    "multi":                 "#e67e22",
    "mystery":               "#3498db",
    "letterbox":             "#a0522d",
    "wherigo":               "#1abc9c",
    "earthcache":            "#27ae60",
    "virtual":               "#8e44ad",
    "webcam":                "#7f8c8d",
    "event":                 "#e74c3c",
    "cito":                  "#e74c3c",
    "mega_event":            "#e74c3c",
    "giga_event":            "#e74c3c",
    "lab_cache":             "#9b59b6",
    "gps_adventures":        "#16a085",
    "community_celebration": "#e74c3c",
    "found":                 "#f39c12",
    "dnf":                   "#c0392b",
    "disabled":              "#95a5a6",
    "archived":              "#616a6b",
    "unknown":               "#bdc3c7",
}

_PIN_LABELS: dict[str, str] = {
    "traditional":           "",
    "multi":                 "2+",
    "mystery":               "?",
    "letterbox":             "LB",
    "wherigo":               "W",
    "earthcache":            "E",
    "virtual":               "V",
    "webcam":                "",
    "event":                 "E",
    "cito":                  "C",
    "mega_event":            "M",
    "giga_event":            "G",
    "lab_cache":             "L",
    "gps_adventures":        "GPS",
    "community_celebration": "CC",
    "found":                 "✓",
    "dnf":                   "✗",
    "disabled":              "—",
    "archived":              "A",
    "unknown":               "?",
}


# ── Qt rendering ──────────────────────────────────────────────────────────────

def _svg_to_pixmap(svg_data: str, size: int = 32) -> QPixmap:
    """Render SVG string to QPixmap at given pixel size."""
    renderer = QSvgRenderer(QByteArray(svg_data.encode()))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return pixmap


def _normalize_key(raw: str) -> str:
    return (raw or "").lower().replace(" ", "_").replace("-", "_")


def _db_type_to_key(cache_type: str) -> str:
    """Konverter database cache_type streng til intern nøgle."""
    return _DB_TYPE_KEY_MAP.get((cache_type or "").lower(), _normalize_key(cache_type))


def _get_svg_for_key(key: str, official: bool | None = None) -> str:
    """Hent SVG for en intern type-nøgle. Prøver fil først, derefter fallback.
    *official*: see _get_type_svg()."""
    svg = _get_type_svg(key, official)
    if svg:
        return svg
    return _FALLBACK_SVGS.get(key, _FALLBACK_SVGS["unknown"])


def _get_smiley_svg(colour: str, official: bool | None = None) -> str:
    """
    The found smiley in *colour* ("gold" or "dark_blue"), user override
    first (#519). Issue #1443: the Official Geocaching set uses OpenSAK's
    round smiley (shown full size, like geocaching.com), OpenSAK classic the
    rounded-square one; the square one is the fallback for both.
    *official*: see _get_type_svg().
    """
    names = [f"found_cache_smiley_{colour}"]
    if _is_official() if official is None else official:
        names.insert(0, f"found_cache_smiley_round_{colour}")
    for name in names:
        svg = _read_svg_with_user_override(name, _CACHE_FOUND_DIR, "cache_found")
        if svg:
            return svg
    return _FALLBACK_SVGS.get("found", _FALLBACK_SVGS["unknown"])


def _get_found_overlay_svg() -> str:
    """Gold smiley for found caches (all types) and the "Found" column."""
    return _get_smiley_svg("gold")


def _get_dnf_overlay_svg() -> str:
    """Dark-blue smiley for DNF caches (all types)."""
    return _get_smiley_svg("dark_blue")


# ── Public API ────────────────────────────────────────────────────────────────

# Issue #594: a disabled or archived cache keeps its own type icon, drawn in
# grey (disabled) or grey and faded (archived), instead of one generic icon.
STATUS_DISABLED = "disabled"
STATUS_ARCHIVED = "archived"
_ARCHIVED_OPACITY = 0.45
# Issue #1444: how far the grey of an inactive cache's official icon is
# lightened towards white (0 = plain greyscale). Chosen by Allan, 9 Dec 2026.
_OFFICIAL_GREY_LIGHTEN = 0.30


def cache_icon_status(archived: bool, available: bool) -> str | None:
    """Issue #594/#1443: how a cache's type icon is drawn — archived wins
    over disabled; None for an active cache."""
    if archived:
        return STATUS_ARCHIVED
    if not available:
        return STATUS_DISABLED
    return None


def get_cache_type_icon(cache_type: str, size: int = 32,
                        status: str | None = None) -> QIcon:
    """
    Return QIcon for en cache type.

    cache_type kan være enten:
    - En database streng som "Traditional Cache", "Multi-cache" osv.
    - En intern nøgle som "traditional", "multi" osv.
    - En status som "found", "dnf", "disabled", "archived"

    status (#594): STATUS_DISABLED or STATUS_ARCHIVED draws the type icon in
    grey, archived also faded; None (or anything else) draws it as it is.
    """
    key = _db_type_to_key(cache_type)
    if status in (STATUS_DISABLED, STATUS_ARCHIVED):
        pixmap = _status_pixmap(key, size, status)
    else:
        pixmap = _svg_to_pixmap(_get_svg_for_key(key), size)
    if _is_official() and _get_official_type_svg(key) is not None:
        return _unaltered_icon(pixmap, key, size, status)
    return QIcon(pixmap)


def _unaltered_icon(pixmap: QPixmap, key: str, size: int,
                    status: str | None) -> QIcon:
    """
    Issue #1444: a QIcon made from one pixmap lets the Qt style generate the
    other modes itself — Fusion tints the Selected one with the highlight
    colour (a selected row in the cache list) and greys the Disabled one its
    own way. That would change an official Geocaching icon, so every mode
    gets an explicit pixmap: the icon as it is for Normal, Active and
    Selected, and OpenSAK's own permitted greyscale (#594) for Disabled.
    """
    icon = QIcon()
    grey = (pixmap if status in (STATUS_DISABLED, STATUS_ARCHIVED)
            else _status_pixmap(key, size, STATUS_DISABLED))
    for state in (QIcon.State.Off, QIcon.State.On):
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
            icon.addPixmap(pixmap, mode, state)
        icon.addPixmap(grey, QIcon.Mode.Disabled, state)
    return icon


def _svg_to_image(svg_data: str, size: int) -> QImage:
    """Render SVG to a transparent QImage. Unlike QPixmap, QImage is safe
    off the GUI thread, so the map pins (PNG data URLs) are drawn this way."""
    renderer = QSvgRenderer(QByteArray(svg_data.encode()))
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    return image


def _status_image(key: str, size: int, status: str) -> QImage:
    """
    Issue #594: the type icon for *key* in greyscale, keeping its
    transparency; for an archived cache also at reduced opacity.

    Issue #1443: Geocaching HQ allows official icons in grey (as on
    geocaching.com), nothing more — so no extra fading with that set.
    """
    source = _svg_to_image(_get_svg_for_key(key), size)
    source = source.convertToFormat(QImage.Format.Format_ARGB32)
    grey = source.convertToFormat(QImage.Format.Format_Grayscale8)
    grey = grey.convertToFormat(QImage.Format.Format_ARGB32)
    grey.setAlphaChannel(source.convertToFormat(QImage.Format.Format_Alpha8))

    result = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    if status == STATUS_ARCHIVED and not _is_official():
        painter.setOpacity(_ARCHIVED_OPACITY)
    painter.drawImage(0, 0, grey)
    if _is_official():
        # Issue #1444: plain greyscale turns dark official icons (Mystery,
        # Event, Mega) almost black, so they look nearly active on a light
        # background. Lighten the grey towards white, as on geocaching.com;
        # SourceAtop keeps the icon's own transparency.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        painter.setOpacity(_OFFICIAL_GREY_LIGHTEN)
        painter.fillRect(result.rect(), Qt.GlobalColor.white)
    painter.end()
    return result


@lru_cache(maxsize=256)
def _status_pixmap(key: str, size: int, status: str) -> QPixmap:
    """
    Issue #594: _status_image() as a QPixmap. Cached like
    get_map_pin_html(): there are only a few types, sizes and two statuses,
    and the cache list asks for an icon on every repaint.
    """
    return QPixmap.fromImage(_status_image(key, size, status))


def _is_status(status: str | None) -> bool:
    return status in (STATUS_DISABLED, STATUS_ARCHIVED)


def _type_pixmap(key: str, size: int, status: str | None) -> QPixmap:
    """The type icon for *key*, in grey when *status* says so (#594)."""
    if status is not None and _is_status(status):
        return _status_pixmap(key, size, status)
    return _svg_to_pixmap(_get_svg_for_key(key), size)


def get_cache_size_icon(cache_size: str, size: int = 32) -> QIcon:
    """
    Return QIcon for en cache container størrelse.

    Kendte nøgler: nano, micro, small, regular, large, other, not_chosen.
    Falder tilbage til "other" for ukendte størrelser.
    """
    svg = _CACHE_SIZE_SVGS.get(_normalize_key(cache_size), _CACHE_SIZE_SVGS["other"])
    return QIcon(_svg_to_pixmap(svg, size))


def get_cache_type_pixmap(cache_type: str, size: int = 32) -> QPixmap:
    """Return QPixmap for en cache type — nyttigt til composite map overlays."""
    key = _db_type_to_key(cache_type)
    svg = _get_svg_for_key(key)
    return _svg_to_pixmap(svg, size)


def _smiley_svg(found: bool, dnf: bool) -> str | None:
    """Gold smiley for found, dark-blue for DNF (found wins), else None."""
    if found:
        return _get_found_overlay_svg()
    if dnf:
        return _get_dnf_overlay_svg()
    return None


def _png_data_url(image: QImage) -> str:
    """*image* as a data:image/png;base64 URL (for greyed map icons)."""
    import base64
    from PySide6.QtCore import QBuffer, QIODevice

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")  # type: ignore[call-overload]  # QBuffer is a QIODevice
    b64 = base64.b64encode(bytes(buffer.data().data())).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _svg_data_url(svg: str) -> str:
    import base64
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def _pin_type_src(key: str, size: int, status: str | None) -> str:
    """Image source for the type icon in a map pin — grey (#1443) as PNG,
    otherwise the SVG itself so it stays sharp at any zoom/DPI."""
    if status is not None and _is_status(status):
        return _png_data_url(_status_image(key, size * 2, status))
    return _svg_data_url(_get_svg_for_key(key))


@lru_cache(maxsize=256)
def get_map_pin_html(cache_type: str, found: bool = False, dnf: bool = False,
                     status: str | None = None) -> str:
    """
    Return HTML streng til en Leaflet divIcon map pin.

    OpenSAK classic: cache type ikon som base med smiley overlay i øverste
    højre hjørne: found=True → gold smiley; dnf=True (og ikke found) →
    dark-blue smiley.

    Issue #1443, Official Geocaching: like geocaching.com, a found (or DNF)
    cache is shown as a full-size smiley, with the official type icon small
    on its bottom-right corner — nothing is drawn over the official icon.
    *status* (STATUS_DISABLED/STATUS_ARCHIVED) draws that type icon in grey;
    the smiley keeps its colour. Classic ignores *status*.

    Bruger base64 <img> tag så SVG farver bevares korrekt i browser.

    Issue #629: output afhænger udelukkende af argumenterne — et lille,
    begrænset antal kombinationer. Uden caching gentages base64-encoding af
    den fulde SVG for hver enkelt cache ved hver map-load, hvilket dominerer
    map-load-tid på store databaser (se #627/#579-benchmark: ~38-40% af
    map-load-tiden).

    Samme forudsætning som _read_svg_file()/_user_icons_dir() ovenfor:
    ikon-filer ændrer sig ikke i løbet af en kørende session. Hvis
    live-reload af brugerdefinerede ikoner (SVG icon editor, se roadmap)
    nogensinde implementeres, skal ALLE disse lru_cache'ede funktioner
    ryddes samlet (.cache_clear()) ved reload — ikke kun denne. Det gør
    reload_icons() (issue #1443, skift af ikonsæt).
    """
    key = _db_type_to_key(cache_type)
    smiley = _smiley_svg(found, dnf)

    if _is_official():
        if smiley:
            main_src = _svg_data_url(smiley)
            small = (
                f'<img src="{_pin_type_src(key, 16, status)}" '
                f'width="16" height="16" '
                f'style="position:absolute;top:24px;left:24px;display:block;'
                f'filter:drop-shadow(0 1px 1px rgba(0,0,0,0.5));"/>'
            )
        else:
            main_src = _pin_type_src(key, 32, status)
            small = ""
        return (
            f'<div style="position:relative;width:32px;height:32px;'
            f'filter:drop-shadow(0 1px 3px rgba(0,0,0,0.4));">'
            f'<img src="{main_src}" width="32" height="32" style="display:block;"/>'
            f'{small}'
            f'</div>'
        )

    img_html = (
        f'<img src="{_svg_data_url(_get_svg_for_key(key))}" '
        f'width="32" height="32" style="display:block;"/>'
    )
    if smiley:
        overlay = (
            f'<img src="{_svg_data_url(smiley)}" '
            f'width="16" height="16" '
            f'style="position:absolute;top:-4px;right:-4px;display:block;'
            f'filter:drop-shadow(0 1px 1px rgba(0,0,0,0.5));"/>'
        )
    else:
        overlay = ""

    return (
        f'<div style="position:relative;width:32px;height:32px;'
        f'filter:drop-shadow(0 1px 3px rgba(0,0,0,0.4));">'
        f'{img_html}'
        f'{overlay}'
        f'</div>'
    )


def get_cache_type_pixmap_composite(
    cache_type: str,
    size: int = 32,
    found: bool = False,
    dnf: bool = False,
    status: str | None = None,
) -> QPixmap:
    """
    Return QPixmap for the detail panel, matching the map pin appearance.

    OpenSAK classic: the cache type icon and, if found or dnf, a smiley
    overlay centred on the icon's top-right corner (half inside, half
    outside). found → gold smiley; dnf (and not found) → dark-blue smiley.

    Issue #1443, Official Geocaching: a found/DNF cache is a full-size
    smiley with the official type icon at half size centred on its
    bottom-right corner; otherwise just the type icon. *status* draws the
    type icon in grey (the smiley keeps its colour). Classic ignores it.
    """
    key = _db_type_to_key(cache_type)
    smiley = _smiley_svg(found, dnf)

    if _is_official():
        if not smiley:
            return _type_pixmap(key, size, status)
        small_size = max(8, size // 2)
        offset = small_size // 2
        canvas = QPixmap(size + offset, size + offset)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.drawPixmap(0, 0, _svg_to_pixmap(smiley, size))
        painter.drawPixmap(size - offset, size - offset,
                           _type_pixmap(key, small_size, status))
        painter.end()
        return canvas

    base = _svg_to_pixmap(_get_svg_for_key(key), size)
    if not smiley:
        return base

    overlay_size = max(8, size // 2)
    half = overlay_size // 2
    overlay_px = _svg_to_pixmap(smiley, overlay_size)

    # Canvas is enlarged by `half` on the right and top so the smiley can
    # straddle the icon's top-right corner (center of smiley = corner of icon).
    canvas = QPixmap(size + half, size + half)
    canvas.fill(Qt.GlobalColor.transparent)

    painter = QPainter(canvas)
    painter.drawPixmap(0, half, base)                        # icon shifted down
    painter.drawPixmap(size - half, 0, overlay_px)          # smiley at top-right
    painter.end()
    return canvas


# ── Attribute icons (issue #1445) ────────────────────────────────────────────

def has_official_attribute_icon(attr_id: int) -> bool:
    """True when Geocaching HQ's icon set has an icon for *attr_id*."""
    return attr_id in _OFFICIAL_ATTRIBUTE_FILE_MAP


@lru_cache(maxsize=512)
def get_attribute_image(attr_id: int, is_on: bool, size: int) -> QImage:
    """
    Issue #1445: the official icon for attribute *attr_id* at *size* px,
    as it is for "yes" and with the approved attr_strike.svg drawn over it
    for "no". OpenSAK's own placeholder when there is no official icon
    (struck through too for "no"). QImage, so it can go straight into a
    QTextDocument (the detail panel's Attributes tab) as well as a QIcon.
    """
    filename = _OFFICIAL_ATTRIBUTE_FILE_MAP.get(attr_id)
    svg = (_read_svg_file(_OFFICIAL_ATTRIBUTES_DIR / f"{filename}.svg")
           if filename else None) or _ATTRIBUTE_PLACEHOLDER_SVG
    image = _svg_to_image(svg, size)
    if not is_on:
        strike = _read_svg_file(_OFFICIAL_ATTRIBUTES_DIR / f"{_OFFICIAL_ATTRIBUTE_STRIKE}.svg")
        if strike:
            painter = QPainter(image)
            QSvgRenderer(QByteArray(strike.encode())).render(painter)
            painter.end()
    return image


@lru_cache(maxsize=512)
def get_attribute_icon(attr_id: int, is_on: bool = True, size: int = 20) -> QIcon:
    """
    Issue #1445: QIcon of get_attribute_image(). The same pixmap for every
    mode and state, so the Qt style never tints or greys an official icon
    (see _unaltered_icon(), #1444).
    """
    pixmap = QPixmap.fromImage(get_attribute_image(attr_id, is_on, size))
    icon = QIcon()
    for state in (QIcon.State.Off, QIcon.State.On):
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active,
                     QIcon.Mode.Selected, QIcon.Mode.Disabled):
            icon.addPixmap(pixmap, mode, state)
    return icon


def use_attribute_icons() -> bool:
    """Issue #1445: attribute icons follow the icon set — official icons
    with Official Geocaching, the ✓/✗ text with OpenSAK classic."""
    return _is_official()


def reload_icons() -> None:
    """
    Issue #1443: forget every cached icon, so the next lookup uses the icon
    set (and custom icon files) as they are now. Called when the user picks
    another icon set in Settings; the caller then repaints the list, the
    detail panel and the map.
    """
    for cached in (
        active_icon_set, _user_icons_dir, _read_svg_file, _status_pixmap,
        get_map_pin_html, get_found_icon, get_corrected_coords_icon,
        get_corrected_coords_map_badge, get_attribute_image, get_attribute_icon,
        get_premium_icon, get_favorite_points_icon, get_trackable_icon,
    ):
        cached.cache_clear()


# ── PNG rendering (KMZ export, #1361) ─────────────────────────────────────────

# Keys of _TYPE_FILE_MAP that are OpenSAK's own waypoint types, not cache types.
WAYPOINT_TYPE_KEYS: tuple[str, ...] = (
    "parking_area", "trailhead", "stage", "final_location", "reference_point",
    "waypoint", "hotel_poi", "custom_wp",
)
# Every cache type with an icon, plus the fallback for unknown types.
CACHE_TYPE_KEYS: tuple[str, ...] = tuple(
    k for k in _TYPE_FILE_MAP if k not in WAYPOINT_TYPE_KEYS
) + ("unknown",)


def cache_type_key(cache_type: str) -> str:
    """The internal icon key for a database cache or waypoint type
    ("Traditional Cache" → "traditional")."""
    return _db_type_to_key(cache_type)


def render_icon_png(key: str, size: int = 64, found: bool = False) -> bytes:
    """PNG of the icon for *key* (see cache_type_key), with the gold smiley
    on its top-right corner if *found*, laid out like the OpenSAK classic
    icons in get_cache_type_pixmap_composite(). Uses QImage, not QPixmap, so
    it may run on a worker thread (the KMZ export does).

    Always OpenSAK classic, whatever icon set is in use, with the user's own
    icons (#519): the image leaves OpenSAK in an exported file, and the
    permission for the official Geocaching.com icons (#1442) only covers
    showing them, unchanged, inside OpenSAK.

    Icons with text need fonts, so a QGuiApplication must exist."""
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        raise RuntimeError("render_icon_png() needs a QGuiApplication")
    base = _svg_to_image(_get_svg_for_key(key, official=False), size)
    if found:
        half = max(8, size // 2) // 2
        image = QImage(size + half, size + half, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.drawImage(0, half, base)
        smiley = _get_smiley_svg("gold", official=False)
        painter.drawImage(size - half, 0, _svg_to_image(smiley, 2 * half))
        painter.end()
    else:
        image = base
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    # PySide6 wants the format as str here; its stubs say bytes.
    image.save(buffer, "PNG")  # type: ignore[call-overload]
    return bytes(buffer.data().data())


def get_all_type_keys() -> list[str]:
    """Return sorteret liste af alle kendte cache type nøgler."""
    return sorted(set(list(_FALLBACK_SVGS.keys()) + list(_TYPE_FILE_MAP.keys())))


def get_all_size_keys() -> list[str]:
    """Return sorteret liste af alle kendte cache størrelse nøgler."""
    return sorted(_CACHE_SIZE_SVGS.keys())


_FLAG_PLACEHOLDER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<line x1="4" y1="2" x2="4" y2="14" stroke="#aaaaaa" stroke-width="1.5"'
    ' stroke-linecap="round"/>'
    '<polygon points="4,3 13,6 4,9" fill="none" stroke="#aaaaaa" stroke-width="1"'
    ' stroke-linejoin="round"/>'
    '</svg>'
)


_LOCK_PLACEHOLDER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<rect x="3.5" y="7" width="9" height="6.5" rx="1" fill="none"'
    ' stroke="#aaaaaa" stroke-width="1.3"/>'
    '<path d="M5.5 7 V5 a2.5 2.5 0 0 1 5 0 V7" fill="none"'
    ' stroke="#aaaaaa" stroke-width="1.3"/>'
    '</svg>'
)


@lru_cache(maxsize=8)
def get_flag_placeholder_icon(size: int = 16) -> QIcon:
    """Faint outlined flag QIcon shown in the user_flag column when flag is unset."""
    return QIcon(_svg_to_pixmap(_FLAG_PLACEHOLDER_SVG, size))


# Issue #509: solid red flag QIcon shown when user_flag is set.
#
# The column previously rendered a "🚩" emoji as plain DisplayRole text.
# The cache_table FontRole handler italicizes every column for found caches
# (cache.found), and emoji glyphs generally have no real italic glyph —
# Qt/the OS font fallback synthesizes one by shearing the glyph box, which
# on Windows' Segoe UI Emoji clips/distorts the flag. Same class of bug as
# the old "📍"/"✓" text glyphs fixed in #354/#489: replaced with a proper
# icon-only column (DecorationRole) so no font style is ever applied to it.
_FLAG_SET_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<line x1="4" y1="2" x2="4" y2="14" stroke="#8a1c1c" stroke-width="1.5"'
    ' stroke-linecap="round"/>'
    '<polygon points="4,3 13,6 4,9" fill="#e53935" stroke="#8a1c1c" stroke-width="1"'
    ' stroke-linejoin="round"/>'
    '</svg>'
)


@lru_cache(maxsize=8)
def get_flag_icon(size: int = 16) -> QIcon:
    """Solid red flag QIcon shown in the user_flag column when flag is set (issue #509)."""
    return QIcon(_svg_to_pixmap(_FLAG_SET_SVG, size))


@lru_cache(maxsize=8)
def get_lock_placeholder_icon(size: int = 16) -> QIcon:
    """Faint outlined open-padlock QIcon shown in the locked column when unset (issue #202)."""
    return QIcon(_svg_to_pixmap(_LOCK_PLACEHOLDER_SVG, size))


# Issue #509 (follow-up): solid closed-padlock QIcon shown when locked is set.
#
# Same rationale as the flag fix above — the column previously rendered a
# "🔒" emoji as plain DisplayRole text, which the FontRole handler could
# italicize on found rows with the same synthetic-italic clipping risk on
# platforms without a real italic emoji glyph (e.g. Windows). Replaced with
# a proper icon-only column so no font style is ever applied to it.
_LOCK_SET_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<rect x="3.5" y="7" width="9" height="6.5" rx="1" fill="#555555"'
    ' stroke="#2b2b2b" stroke-width="1"/>'
    '<path d="M5.5 7 V5 a2.5 2.5 0 0 1 5 0 V7" fill="none"'
    ' stroke="#2b2b2b" stroke-width="1.3"/>'
    '<circle cx="8" cy="9.8" r="1" fill="#eeeeee"/>'
    '</svg>'
)


@lru_cache(maxsize=8)
def get_lock_icon(size: int = 16) -> QIcon:
    """Solid closed-padlock QIcon shown in the locked column when set (issue #509)."""
    return QIcon(_svg_to_pixmap(_LOCK_SET_SVG, size))


# ── Corrected-coordinates warning icon (issue #354) ────────────────────────────
#
# A generic amber warning-triangle with "!" — the universal caution symbol used
# across road signage, operating systems and web standards. It is not unique to
# any single application, so it carries no third-party IP concerns.
#
# Replaces the plain "📍" emoji previously used in the "corrected" table column,
# which rendered too small / low-contrast on some platforms (missing or
# monochrome emoji fonts on certain Linux distros in particular).

_CORRECTED_COORDS_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<polygon points="8,1.3 15.3,14.5 0.7,14.5" '
    'fill="#ffc107" stroke="#7a5200" stroke-width="1" stroke-linejoin="round"/>'
    '<rect x="7.25" y="5.4" width="1.5" height="5.1" rx="0.65" fill="#3a2600"/>'
    '<rect x="7.25" y="11.4" width="1.5" height="1.5" rx="0.65" fill="#3a2600"/>'
    '</svg>'
)


# Issue #1444: with the Official Geocaching icon set, corrected coordinates
# are marked with a blue puzzle piece — the symbol geocachers know from
# geocaching.com for a solved cache. OpenSAK's own drawing, not a copy of
# Geocaching's artwork. White edge so it stands out on any map background.
_CORRECTED_COORDS_PUZZLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
    '<path d="M7 21 H18 A9 9 0 1 1 32 21 H43 V32 A9 9 0 1 1 43 46 V57 H7 Z" '
    'fill="#1e88e5" stroke="#ffffff" stroke-width="3" stroke-linejoin="round"/>'
    '</svg>'
)


def _get_corrected_coords_svg() -> str:
    """The corrected-coordinates symbol for the active icon set: the blue
    puzzle piece with Official Geocaching (#1444), the amber warning
    triangle with OpenSAK classic. Each can be replaced from icons/ui/
    (corrected_coords_puzzle.svg / corrected_coords.svg, #519)."""
    if _is_official():
        return _get_ui_icon_svg("corrected_coords_puzzle", _CORRECTED_COORDS_PUZZLE_SVG)
    return _get_ui_icon_svg("corrected_coords", _CORRECTED_COORDS_SVG)


@lru_cache(maxsize=8)
def get_corrected_coords_icon(size: int = 16) -> QIcon:
    """Corrected-coordinates QIcon for the 'corrected' column, its header,
    the detail panel and menus (issue #354): amber warning triangle, or with
    the Official Geocaching icon set a blue puzzle piece (#1444)."""
    return QIcon(_svg_to_pixmap(_get_corrected_coords_svg(), size))


def corrected_coords_menu_text(text: str) -> str:
    """
    Issue #1444: menu labels for corrected coordinates start with a ⚠️ emoji
    in every language file (no QIcon — issue #1410: one icon in a menu makes
    Qt indent every other label). With the Official Geocaching icon set the
    emoji becomes 🧩, matching the puzzle piece used everywhere else. Its
    colour comes from the system's emoji font, so it may not be blue.
    """
    if _is_official() and text.startswith("\u26a0"):
        return "\U0001f9e9" + text.lstrip("\u26a0\ufe0f")
    return text


@lru_cache(maxsize=4)
def get_corrected_coords_map_badge() -> str:
    """
    Issue #1444: HTML for the corrected-coordinates badge on a map pin with
    the Official Geocaching icon set — the puzzle piece just outside the
    pin's top-left corner, so nothing is drawn over the official icon.
    Empty with OpenSAK classic, which keeps its orange ring.
    """
    if not _is_official():
        return ""
    return (
        f'<img src="{_svg_data_url(_get_corrected_coords_svg())}" '
        f'width="16" height="16" class="cache-pin-corrected-badge" '
        f'style="position:absolute;top:-10px;left:-10px;display:block;'
        f'filter:drop-shadow(0 1px 1px rgba(0,0,0,0.5));"/>'
    )


# ── Issue #489: GSAK-style icons for Found / Premium / Fav. points / Trackables columns ──
#
# All four are icon-only column headers (matching the existing "corrected"
# column pattern) with per-cell icons for Found/Premium (boolean toggles)
# and plain numeric text for Fav. points/Trackables (counts) — see
# cache_table.py's headerData()/_decoration_value() for how each is used.
#
# The Premium and Trackable icons below are original, generic designs (a
# checkered circle and a ladybug-style insect silhouette respectively) —
# they do not reproduce Geocaching.com's actual trademarked Premium badge
# or Travel Bug dog-tag artwork.

@lru_cache(maxsize=8)
def get_found_icon(size: int = 16) -> QIcon:
    """Gold smiley QIcon for the 'found' column — reuses the same smiley
    asset already used for the map pin found-overlay, instead of a plain
    checkmark (issue #489)."""
    return QIcon(_svg_to_pixmap(_get_found_overlay_svg(), size))


_PREMIUM_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<circle cx="8" cy="8" r="7" fill="#ffffff" stroke="#333333" stroke-width="1"/>'
    '<path d="M 8 8 L 8 1 A 7 7 0 0 1 15 8 Z" fill="#222222"/>'
    '<path d="M 8 8 L 8 15 A 7 7 0 0 1 1 8 Z" fill="#222222"/>'
    '<rect x="4.7" y="6.2" width="6.6" height="4.6" rx="0.7" '
    'fill="#c8860d" stroke="#5c3d00" stroke-width="0.6"/>'
    '<rect x="4.7" y="5.2" width="6.6" height="1.9" rx="0.6" fill="#5c3d00"/>'
    '</svg>'
)


@lru_cache(maxsize=8)
def get_premium_icon(size: int = 16) -> QIcon:
    """Checkered circle with a small cache box — Premium-member-only marker
    for the 'premium_only' column (issue #489).
    Overridable via icons/ui/premium.svg (issue #519 follow-up)."""
    return QIcon(_svg_to_pixmap(_get_ui_icon_svg("premium", _PREMIUM_SVG), size))


_FAVORITE_POINTS_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<circle cx="8" cy="6.3" r="5.2" fill="#f5c400" stroke="#a67c00" stroke-width="1"/>'
    '<path d="M8 3.2 L9.1 5.5 L11.6 5.9 L9.8 7.6 L10.2 10.1 L8 8.9 L5.8 10.1 '
    'L6.2 7.6 L4.4 5.9 L6.9 5.5 Z" fill="#ffffff" stroke="#a67c00" stroke-width="0.4"/>'
    '<path d="M5.4 10.6 L3.6 15 L8 13.2 L12.4 15 L10.6 10.6 Z" '
    'fill="#c0392b" stroke="#7a2318" stroke-width="0.5"/>'
    '</svg>'
)


@lru_cache(maxsize=8)
def get_favorite_points_icon(size: int = 14) -> QIcon:
    """Gold star-medal emblem for the 'Fav. points' column header (issue #489).
    Overridable via icons/ui/favorite_points.svg (issue #519 follow-up)."""
    return QIcon(_svg_to_pixmap(_get_ui_icon_svg("favorite_points", _FAVORITE_POINTS_SVG), size))


_TRACKABLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" width="16" height="16">'
    '<ellipse cx="8" cy="9.2" rx="5.2" ry="5.8" fill="#c0392b" stroke="#7a2318" stroke-width="0.8"/>'
    '<line x1="8" y1="3.6" x2="8" y2="14.8" stroke="#3a1a10" stroke-width="0.8"/>'
    '<circle cx="6" cy="6.5" r="1" fill="#1a1a1a"/>'
    '<circle cx="10" cy="6.5" r="1" fill="#1a1a1a"/>'
    '<circle cx="5.5" cy="10.5" r="1" fill="#1a1a1a"/>'
    '<circle cx="10.5" cy="10.5" r="1" fill="#1a1a1a"/>'
    '<circle cx="8" cy="12.5" r="1" fill="#1a1a1a"/>'
    '<circle cx="8" cy="4" r="2.6" fill="#2b1a12" stroke="#000000" stroke-width="0.4"/>'
    '<path d="M6.5 2.5 L5 0.8" stroke="#2b1a12" stroke-width="0.7" stroke-linecap="round"/>'
    '<path d="M9.5 2.5 L11 0.8" stroke="#2b1a12" stroke-width="0.7" stroke-linecap="round"/>'
    '</svg>'
)


@lru_cache(maxsize=8)
def get_trackable_icon(size: int = 14) -> QIcon:
    """Ladybug-style insect icon for the Trackables column header (issue #489/#491).
    Overridable via icons/ui/trackable.svg (issue #519 follow-up)."""
    return QIcon(_svg_to_pixmap(_get_ui_icon_svg("trackable", _TRACKABLE_SVG), size))
