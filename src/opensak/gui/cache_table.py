"""
src/opensak/gui/cache_table.py — Sortable cache list table widget.
Understøtter dynamiske kolonner valgt af brugeren.
"""

from __future__ import annotations
import logging
import sqlite3
import webbrowser
from typing import Optional
from datetime import datetime

from PySide6.QtCore import (
    Qt, QAbstractTableModel, QModelIndex, QPersistentModelIndex, Signal, QPoint
)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QTableView, QHeaderView, QAbstractItemView, QMenu, QApplication,
    QStyle, QStyleOptionHeader,
)

from opensak.db.models import Cache
from opensak.filters.engine import (
    BaseFilter, _haversine_km, _parse_last_four_logs, sort_by_last_four_logs,
)
from opensak.filters.quick import (
    filter_for_column, filter_for_custom_field, flag_value,
)
from opensak.gui.settings import get_settings
from opensak.gui.date_format import format_date
from opensak.coords import format_coords, format_lat, format_lon, format_lat, format_lon
from opensak.lang import tr
from opensak.utils.types import GcCode, TEXT_SIZE_MAP, TextSize
from opensak.utils.utils import normalize_geocacher_name
from opensak.utils.constants import FOUND_LOG_TYPES
from opensak.utils.timestamps import utc_to_local
from opensak.gui.icon_provider import (
    STATUS_ARCHIVED,
    STATUS_DISABLED,
    corrected_coords_menu_text,
    get_cache_type_icon,
    get_flag_icon,
    get_flag_placeholder_icon,
    get_lock_icon,
    get_lock_placeholder_icon,
    get_corrected_coords_icon,
    get_found_icon,
    get_premium_icon,
    get_favorite_points_icon,
    get_trackable_icon,
)
from opensak.gui.dialogs.column_dialog import (
    get_column_widths, set_column_widths, get_container_display, get_type_display,
    custom_columns, custom_column_name,
)
from opensak.db import custom_fields
from opensak.gui.custom_field_format import (
    CENTERED_TYPES as CUSTOM_CENTERED_TYPES,
    format_value as format_custom_value,
    is_true as is_custom_true,
    sort_key as custom_sort_key,
    toggles as toggles_custom,
)
import math


def _bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Beregn azimut (kompasretning) fra punkt 1 til punkt 2 i grader (0-360)."""
    r = math.pi / 180
    dlon = (lon2 - lon1) * r
    la1, la2 = lat1 * r, lat2 * r
    x = math.sin(dlon) * math.cos(la2)
    y = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _bearing_deg_batch(lat0: float, lon0: float, lats, lons):
    """Vectorised bearing (deg 0-360) from (lat0, lon0) to each (lats[i], lons[i]).

    numpy-accelerated counterpart of _bearing_deg, used to compute every cache's
    bearing in one array op on table refresh. Falls back to a Python loop when
    numpy is unavailable. Returns a numpy array or a list of floats.
    """
    try:
        import numpy as np
    except ImportError:
        return [_bearing_deg(lat0, lon0, la, lo) for la, lo in zip(lats, lons)]

    r = math.pi / 180
    la0 = lat0 * r
    la = np.asarray(lats, dtype=float) * r
    dlon = (np.asarray(lons, dtype=float) - lon0) * r
    x = np.sin(dlon) * np.cos(la)
    y = math.cos(la0) * np.sin(la) - math.sin(la0) * np.cos(la) * np.cos(dlon)
    return (np.degrees(np.arctan2(x, y)) + 360) % 360


def _bearing_compass(deg: float) -> str:
    dirs = tr("bearing_dirs").split()
    idx = round(deg / 45) % 8
    return f"{dirs[idx]} {int(round(deg))}°"


# ── Alle mulige kolonner ──────────────────────────────────────────────────────

def get_column_defs() -> dict:
    """Returner kolonnenavne oversat til det aktive sprog."""
    return {
        "gc_code":      (tr("col_gc_code"),           80),
        "name":         (tr("col_name"),             260),
        "cache_type":   (tr("col_type"),              40),
        "difficulty":   (tr("col_difficulty"),        50),
        "terrain":      (tr("col_terrain"),           50),
        "container":    (tr("col_container"),         80),
        "country":      (tr("col_country"),           80),
        "state":        (tr("col_state"),            120),
        "county":       (tr("col_county"),           100),
        "distance":     (tr("col_distance"),          75),
        "found":        (tr("col_found"),             55),
        "placed_by":    (tr("col_placed_by"),        120),
        "hidden_date":  (tr("col_hidden_date"),       90),
        "last_log":     (tr("col_last_log"),          90),
        "log_count":    (tr("col_log_count"),         70),
        "dnf":          (tr("col_dnf"),               45),
        "premium_only": (tr("col_premium"),           65),
        "archived":     (tr("col_archived"),          70),
        "corrected":    (tr("col_corrected"),         48),
        # ── Issue #84: Latitude og Longitude ──────────────────────────────
        "latitude":     (tr("col_latitude"),         110),
        "longitude":    (tr("col_longitude"),        110),
        # ── Issue #33: GSAK-compatible fields ─────────────────────────────
        "found_date":      (tr("col_found_date"),      90),
        "dnf_date":        (tr("col_dnf_date"),        90),
        "first_to_find":   (tr("col_first_to_find"),   45),
        "favorite_points": (tr("col_favorite_points"), 55),
        "user_flag":       (tr("col_user_flag"),    30),
        "locked":          (tr("col_locked"),       30),
        "bearing":         (tr("col_bearing"),           55),
        "user_sort":       (tr("col_user_sort"),       55),
        "user_data_1":     (tr("col_user_data_1"),    100),
        "user_data_2":     (tr("col_user_data_2"),    100),
        "user_data_3":     (tr("col_user_data_3"),    100),
        "user_data_4":     (tr("col_user_data_4"),    100),
        # ── Issue #489/#491: Trackables (travel bugs / geocoins) ──────────
        "trackables":      (tr("col_trackables"),      55),
        # ── Issue #658: additional GSAK-compatible columns ─────────────────
        "gc_cache_id":     (tr("col_gc_cache_id"),      90),
        "changed_date":    (tr("col_changed_date"),     90),
        "creation_date":   (tr("col_creation_date"),    90),
        "elevation":       (tr("col_elevation"),         70),
        "find_count":      (tr("col_find_count"),        80),
        "gc_note":         (tr("col_gc_note"),          160),
        "guid":            (tr("col_guid"),             160),
        "hints":           (tr("col_hints"),             160),
        "notes":           (tr("col_notes"),             160),
        "owner_id":        (tr("col_owner_id"),          90),
        "owner_name":      (tr("col_owner_name"),       120),
        "source":          (tr("col_source"),           120),
        "url":             (tr("col_url"),               160),
        "watch":           (tr("col_watch"),              55),
        # ── Issue #716: follow-up derived columns ───────────────────────────
        "last_found_date": (tr("col_last_found_date"),    90),
        "last_gpx_update": (tr("col_last_gpx_update"),    90),
        "last_four_logs":  (tr("col_last_four_logs"),     70),
        # ── Issue #1141: columns stored since #1139 ─────────────────────────
        "last_user_update": (tr("col_last_user_update"),  90),
        "symbol":          (tr("col_symbol"),            110),
        # ── Issue #545: GSAK's Row Number ───────────────────────────────────
        ROW_NUMBER_COLUMN: (tr("col_row_number"),         45),
        # ── #1028 step 4: one column per custom field, header = its name ──
        **{col_id: (name, width) for col_id, name, width in custom_columns()},
    }


# Issue #1000: columns with a short header, shown instead of the full title
# when the column is too narrow for it (GSAK calls "Last four logs" "L4").
SHORT_HEADER_KEYS: dict[str, str] = {
    "last_four_logs": "col_last_four_logs_short",
    "last_gpx_update": "col_last_gpx_update_short",   # #1004, GSAK's "Last GPX"
    "row_number": "col_row_number_short",             # #545, "#"
}

# Issue #545: GSAK's Row Number — the position of the row in the list as
# it is filtered and sorted now (1, 2, 3 …). Not stored and not sortable.
ROW_NUMBER_COLUMN = "row_number"

# Issue #733: the only built-in columns that are left-aligned — names and
# codes read from the first letter, and long free text. Every other column
# (numbers, dates, icons and short values such as Placed by, Owner name,
# Country or Source) is centered, as asked in #431 and #603. Custom fields
# follow their type (CUSTOM_CENTERED_TYPES).
_LEFT_ALIGNED_COLUMNS = frozenset({
    "name", "gc_code",
    "hints", "notes", "gc_note", "url", "guid",
    "user_data_1", "user_data_2", "user_data_3", "user_data_4",
})

# Room for the sort indicator next to a header's text, in pixels.
_SORT_INDICATOR_ROOM = 16

# Upper bound for an auto-fitted column, so one long cache name or note
# doesn't push every other column off-screen.
_AUTOFIT_MAX_WIDTH = 400

# Longest cell value shown in the Quick Filter menu (#195), in characters.
_QUICK_FILTER_MAX_TEXT = 40


def _get_active_columns() -> list[str]:
    from opensak.gui.dialogs.column_dialog import get_visible_columns
    # Issue #488: persisted per-database column visibility (opensak.json,
    # "columns.<db>.visible") can contain stale column IDs left over from a
    # column that was later removed from the codebase (e.g. "favorite").
    # Filter against the current column defs so such orphaned IDs silently
    # disappear instead of rendering as an empty column with an untranslated
    # raw-ID header.
    known = set(get_column_defs().keys())
    return [col_id for col_id in get_visible_columns() if col_id in known]


def _format_date(d: datetime) -> str:
    # Issue #1043: same pattern as the date pickers (opensak.gui.date_format).
    return format_date(d, get_settings().date_format)


def _gc_sort_key(gc_code: GcCode) -> str:
    """Return a zero-padded sort key so GC codes sort numerically.

    GC codes are alphanumeric (base-31), so pure alphabetical sorting gives
    wrong order, e.g. GC1DCA before GC1D.  Zero-padding the suffix to a fixed
    width produces correct ordering without needing a base-31 conversion.

    Examples:
        GC1D   → GC000000001D
        GC1DCA → GC0000001DCA   (correctly sorts after GC1D)
    """
    if not gc_code:
        return ""
    upper = gc_code.upper()
    suffix = upper[2:] if upper.startswith("GC") else upper
    return "GC" + suffix.zfill(10)


# ── Issue #90: Container size sort order ─────────────────────────────────────
#
# Container values are sorted by visual grouping:
#
#   Group 1: Physical containers (smallest → largest)
#            Micro → Small → Regular → Large
#
#   Group 2: Empty bars + letter (sorted alphabetically by the letter)
#            EarthCache  → 'E'
#            Other       → 'O'
#            Lab Cache   → 'V'  (shown as Virtual)
#            Virtual     → 'V'
#
#   Group 3: Empty bars, no letter
#            Not chosen / empty
#
# This grouping mirrors the visual layout: caches that show filled bars come
# first (sorted by physical size), then caches that show a letter (sorted
# alphabetically by the letter — predictable and easy to extend), then
# caches with no information at all.
#
# Non-physical cache types (Virtual, EarthCache, Lab) are detected via
# cache_type because Groundspeak GPX files typically set container='Other'
# or empty for these types.
#
# Note: "Nano" is not an official Geocaching.com container size. It is an
# informal community term for very small Micro caches (< 10 ml). Databases
# imported from GSAK may contain "Nano" — migration #7 converts these to
# "Micro" automatically.
#
_CONTAINER_PHYSICAL_ORDER = {
    "micro":    1,
    "small":    2,
    "regular":  3,
    "large":    4,
}

# Cache types that have no physical container — sort by their display letter
# in group 2 (the same letter shown in SizeBarDelegate). New non-physical
# types can be added here and they'll slot in alphabetically by their letter.
_NON_PHYSICAL_TYPE_LETTERS = {
    "earthcache":                   "E",
    "lab cache":                    "V",
    "virtual cache":                "V",
    "locationless (reverse) cache": "R",
}

# Empty / unknown markers — group 3 (sorts last)
_EMPTY_CONTAINERS = {"", "not chosen"}

# Text labels for the 'text' and 'both' display modes (issue #291)
_CONTAINER_TEXT_LABELS: dict[str, str] = {
    "micro":      "Micro",
    "small":      "Small",
    "regular":    "Regular",
    "large":      "Large",
    "other":      "Other",
    "not chosen": "Not chosen",
}
_NON_PHYSICAL_TEXT_LABELS: dict[str, str] = {
    "virtual cache": "Virtual",
    "earthcache":    "Earth",
    "lab cache":     "Virtual",
}


def _container_text(container: str | None, cache_type: str | None) -> str:
    type_key = (cache_type or "").lower()
    if type_key in _NON_PHYSICAL_TEXT_LABELS:
        return _NON_PHYSICAL_TEXT_LABELS[type_key]
    size_key = (container or "").lower()
    return _CONTAINER_TEXT_LABELS.get(size_key, (container or "").title())


def _type_text(cache_type: str | None) -> str:
    return (cache_type or "").replace("Unknown", "Mystery")


def _container_sort_key(container: str | None, cache_type: str | None = None) -> tuple:
    """Return sort key tuple for the Container column.

    Returns a (group, sub_key) tuple where:
      group 1 = physical container, sub_key = size order (1-5)
      group 2 = empty bars + letter, sub_key = the letter ('E', 'L', 'O', 'V')
      group 3 = empty (no letter), sub_key = ''

    Within group 1 the sub_key gives smallest → largest. Within group 2 the
    sub_key gives alphabetic order. Within group 3 sub_key is empty so
    Python's stable sort preserves existing order (e.g. distance sort).

    Non-physical types (Virtual / Earth / Lab) are detected via cache_type
    since their container value is typically 'Other' or empty in GPX data.
    """
    # Group 2a: Non-physical cache types take precedence over container value
    # (a Virtual Cache with container='Other' should sort by 'V', not 'O')
    if cache_type:
        ct = cache_type.strip().lower()
        letter = _NON_PHYSICAL_TYPE_LETTERS.get(ct)
        if letter is not None:
            return (2, letter)

    # Normalise container value
    key = (container or "").strip().lower()

    # Group 1: Physical containers (smallest → largest)
    if key in _CONTAINER_PHYSICAL_ORDER:
        return (1, _CONTAINER_PHYSICAL_ORDER[key])

    # Group 3: Empty / not chosen — no letter, sorts last
    if key in _EMPTY_CONTAINERS:
        return (3, "")

    # Group 2b: Anything else with a container value = 'Other'-like (shows 'O')
    # Includes the literal 'other' value and any unknown future container types
    return (2, "O")


from PySide6.QtWidgets import QStyledItemDelegate, QApplication
from PySide6.QtGui import QPainter, QColor
from PySide6.QtCore import QRect


class CacheTypeDelegate(QStyledItemDelegate):
    """Centers the cache-type icon in the column (icon-only mode).

    In 'text' and 'both' modes the default delegate handles rendering;
    this delegate only kicks in for 'icon' mode where Qt's default would
    left-align the decoration inside the content rect.
    """

    def paint(self, painter: QPainter, option, index) -> None:
        if get_type_display() != "icon":
            super().paint(painter, option, index)
            return

        raw = index.data(Qt.ItemDataRole.DecorationRole)
        if not raw:
            super().paint(painter, option, index)
            return

        from PySide6.QtWidgets import QStyle
        from PySide6.QtGui import QIcon, QPixmap
        if isinstance(raw, QPixmap):
            icon = QIcon(raw)
        elif isinstance(raw, QIcon):
            icon = raw
        else:
            super().paint(painter, option, index)
            return

        painter.save()
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        icon.paint(painter, option.rect, Qt.AlignmentFlag.AlignCenter)
        painter.restore()


class CorrectedCoordsDelegate(QStyledItemDelegate):
    """Centers the corrected-coordinates warning-triangle icon in the column.

    Same rationale as CacheTypeDelegate: the "corrected" column is icon-only
    (no text), and Qt's default delegate left-aligns the decoration inside
    the content rect instead of centering it.
    """

    def paint(self, painter: QPainter, option, index) -> None:
        raw = index.data(Qt.ItemDataRole.DecorationRole)
        if not raw:
            super().paint(painter, option, index)
            return

        from PySide6.QtWidgets import QStyle
        from PySide6.QtGui import QIcon, QPixmap
        if isinstance(raw, QPixmap):
            icon = QIcon(raw)
        elif isinstance(raw, QIcon):
            icon = raw
        else:
            super().paint(painter, option, index)
            return

        painter.save()
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        icon.paint(painter, option.rect, Qt.AlignmentFlag.AlignCenter)
        painter.restore()


class SizeBarDelegate(QStyledItemDelegate):
    """Tegner GSAK-stil segmenteret størrelsesindikator for container-kolonnen.

    5 firkantede segmenter fylder op fra venstre:
      Nano=1, Micro=2, Small=3, Regular=4, Large=5
    Special visning (tomme segmenter + bogstav i sidste segment):
      Other         → 'O'   (ukendt fysisk størrelse)
      Virtual Cache → 'V'   (ingen fysisk container — by cache_type)
      EarthCache    → 'E'   (ingen fysisk container — by cache_type)
      Lab Cache     → 'V'   (ingen fysisk container — vises som Virtual)
    Not chosen og tom → 5 tomme segmenter, intet bogstav
    """

    # Antal fyldte segmenter per størrelse (ud af 5)
    _SEGMENTS = {
        "micro":      1,
        "small":      2,
        "regular":    3,
        "large":      4,
        "other":      0,    # tom — bogstav vises i stedet (issue #90)
        "not chosen": 0,
        "":           0,
    }
    # Bogstaver vist i sidste segment for size-værdier (issue #90)
    _SIZE_LABELS = {
        "other":      "O",
        "not chosen": "?",
    }
    # Cache-typer der vises med tomt felt + bogstav (uanset container value)
    _LABEL_TYPES = {
        "virtual cache": "V",
        "earthcache":    "E",
        "lab cache":     "V",
    }

    _SEG_COUNT   = 5
    _SEG_GAP     = 2
    _BAR_COLOR   = QColor("#5b8dd9")   # GSAK-blå
    _EMPTY_COLOR = QColor("#c8d4ea")   # lys grå baggrund
    _LABEL_COLOR = QColor("#4a72b0")   # bogstav-farve (mørkere blå)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._icon_size = 7  # Default, opdateres via set_icon_size()

    def set_icon_size(self, size: int) -> None:
        """Opdatér icon-størrelse (bruges når settings ændres)."""
        self._icon_size = size

    def paint(self, painter: QPainter, option, index) -> None:
        from PySide6.QtWidgets import QStyle
        data = index.data(Qt.ItemDataRole.UserRole + 10) or {}
        size_key  = data.get("size", "").lower()  if isinstance(data, dict) else ""
        cache_type = data.get("type", "").lower() if isinstance(data, dict) else ""

        filled = self._SEGMENTS.get(size_key, 0)
        # cache_type label tager førsteret over size label (Virtual/Earth → V/E)
        # ellers fall back til size-baseret label (Other → O)
        label = self._LABEL_TYPES.get(cache_type, "") or self._SIZE_LABELS.get(size_key, "")

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Tegn standard baggrund (inkl. selection-highlight) inden vi tegner søjlerne
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if is_selected:
            painter.fillRect(option.rect, QColor("#3daee9"))
        else:
            # Lad standard delegate håndtere alternating rows mv.
            super().paint(painter, option, index)

        rect = option.rect
        margin_x, margin_y = 4, 3
        total_w = rect.width()  - 2 * margin_x
        total_h = rect.height() - 2 * margin_y
        x0 = rect.x() + margin_x
        y0 = rect.y() + margin_y

        seg_w = max(4, (total_w - self._SEG_GAP * (self._SEG_COUNT - 1)) // self._SEG_COUNT)

        for i in range(self._SEG_COUNT):
            sx = x0 + i * (seg_w + self._SEG_GAP)
            seg_rect = QRect(sx, y0, seg_w, total_h)

            is_filled = (i < filled) and not label
            is_last   = (i == self._SEG_COUNT - 1)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._BAR_COLOR if is_filled else self._EMPTY_COLOR)
            painter.drawRoundedRect(seg_rect, 1, 1)

            # Bogstav i det sidste segment for Virtual/Earth/Other
            if label and is_last:
                painter.setPen(self._LABEL_COLOR)
                font = painter.font()
                font.setPointSize(self._icon_size)
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(seg_rect, Qt.AlignmentFlag.AlignCenter, label)
                painter.setPen(Qt.PenStyle.NoPen)

        painter.restore()

    def sizeHint(self, option, index):
        sh = super().sizeHint(option, index)
        sh.setHeight(max(sh.height(), 20))
        return sh


class LastFourLogsDelegate(QStyledItemDelegate):
    """Issue #716 (follow-up): GSAK-style 4-square "last four logs" indicator.

    Mirrors GSAK's own display for this exact field — 4 small squares,
    most recent log first (left to right), colored by log type:
      Green  = a found-type log (FOUND_LOG_TYPES: Found it / Attended /
               Webcam Photo Taken)
      Red    = Didn't find it (DNF)
      Yellow = anything else (Write note, Owner Maintenance, etc.)
      Blank  = no log in that slot (cache has fewer than 4 logs)

    Same segmented-square structure as SizeBarDelegate above, just 4
    fixed-color squares instead of a size-proportional fill.

    Issue #1000: in a column narrower than _GRID_BELOW the squares are drawn
    as GSAK's "L4" 2×2 stack instead — 1st log top left, 2nd top right, 3rd
    bottom left, 4th bottom right — so the column can be made narrow without
    the squares turning into thin stripes.
    """

    _SQUARE_COUNT = 4
    _SQUARE_GAP = 2
    _GRID_BELOW = 54   # column width (px) below which the 2×2 stack is used
    _GRID_GAP = 1
    _COLOR_FOUND = QColor("#7dcea0")   # green
    _COLOR_DNF   = QColor("#f1948a")   # red
    _COLOR_OTHER = QColor("#f9e79f")   # yellow
    _COLOR_EMPTY = QColor("#e0e0e0")   # no log in this slot

    def _color_for(self, log_type: str) -> QColor:
        if log_type in FOUND_LOG_TYPES:
            return self._COLOR_FOUND
        if log_type == "Didn't find it":
            return self._COLOR_DNF
        return self._COLOR_OTHER

    def paint(self, painter: QPainter, option, index) -> None:
        from PySide6.QtWidgets import QStyle
        cache = index.data(Qt.ItemDataRole.UserRole)
        logs = _parse_last_four_logs(getattr(cache, "last_four_logs", None) or "") if cache else []

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if is_selected:
            painter.fillRect(option.rect, QColor("#3daee9"))
        else:
            super().paint(painter, option, index)

        for i, sq_rect in enumerate(self.square_rects(option.rect)):
            color = self._color_for(logs[i][1]) if i < len(logs) else self._COLOR_EMPTY
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(sq_rect, 1, 1)

        painter.restore()

    def square_rects(self, rect: QRect) -> list[QRect]:
        """The four squares for a cell, in log order (most recent first): a
        row of four, or the 2×2 stack in a narrow column (#1000)."""
        margin_x, margin_y = 4, 4
        total_w = rect.width() - 2 * margin_x
        total_h = rect.height() - 2 * margin_y

        if rect.width() < self._GRID_BELOW:
            gap = self._GRID_GAP
            sq = max(3, min((total_h - gap) // 2, (total_w - gap) // 2))
            x0 = rect.x() + (rect.width() - (2 * sq + gap)) // 2
            y0 = rect.y() + (rect.height() - (2 * sq + gap)) // 2
            return [
                QRect(x0 + (i % 2) * (sq + gap), y0 + (i // 2) * (sq + gap), sq, sq)
                for i in range(self._SQUARE_COUNT)
            ]

        x0 = rect.x() + margin_x
        y0 = rect.y() + margin_y
        sq_w = max(4, (total_w - self._SQUARE_GAP * (self._SQUARE_COUNT - 1)) // self._SQUARE_COUNT)
        sq_h = max(4, total_h)
        return [
            QRect(x0 + i * (sq_w + self._SQUARE_GAP), y0, sq_w, sq_h)
            for i in range(self._SQUARE_COUNT)
        ]

    def sizeHint(self, option, index):
        sh = super().sizeHint(option, index)
        sh.setHeight(max(sh.height(), 20))
        return sh


class GcCodeDelegate(QStyledItemDelegate):
    """Issue #117/#270/#366: Tegner farvet baggrund i gc_code-kolonnen (GSAK-style).

    Farve-prioritet (dæmpede pastellfarver — uændrede fra issue #270):
      1. Archived / unavailable  → rødlig  (#f1948a) — delt farve for begge
      2. Placed (brugeren er CO) → grøn    (#7dcea0)
      3. Found                   → gul     (#f9e79f)
      4. Not found               → ingen   (standard rækkefarve)

    Issue #366: tekstfarve vælges via WCAG-luminans (_text_for_bg) i stedet
    for hardkodet sort — sikrer læsbarhed uanset tema (light/dark mode).

    Issue #272: owner_name sammenlignes via normalize_geocacher_name() i
    stedet for blot strip()/lower(), så caches stadig farves korrekt selv
    når GPX-filen indeholder dobbelte mellemrum eller non-breaking spaces
    (\\xa0) i ejernavnet — set i eksporter fra visse tredjeparts-værktøjer.
    """

    _COLOR_ARCHIVED = QColor("#f1948a")   # rød   — archived OG disabled
    _COLOR_PLACED   = QColor("#7dcea0")   # grøn  — egne caches
    _COLOR_FOUND    = QColor("#f9e79f")   # gul   — fundet

    @staticmethod
    def _text_for_bg(bg: QColor) -> QColor:
        # WCAG relative luminance: threshold 0.179 → black above, white below
        r, g, b = bg.redF(), bg.greenF(), bg.blueF()
        def _lin(c: float) -> float:
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        L = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
        return QColor(Qt.GlobalColor.black) if L > 0.179 else QColor(Qt.GlobalColor.white)

    def _bg_color(self, index) -> QColor | None:
        from opensak.gui.settings import get_settings
        cache = index.data(Qt.ItemDataRole.UserRole)
        if cache is None:
            return None
        if cache.archived or not cache.available:
            return self._COLOR_ARCHIVED
        gc_username = normalize_geocacher_name(get_settings().gc_username)
        if gc_username and normalize_geocacher_name(cache.owner_name) == gc_username:
            return self._COLOR_PLACED
        if cache.found:
            return self._COLOR_FOUND
        return None

    def paint(self, painter: QPainter, option, index) -> None:
        from PySide6.QtWidgets import QStyle
        # Issue #547: initStyleOption() populates option.font from the
        # model's Qt.ItemDataRole.FontRole (see CacheTableModel.data() —
        # this is where the text-size setting's per-row font, incl. the
        # "Large" grid point size, comes from). The plain super().paint()
        # branch below gets this for free, but our custom drawText() branch
        # for coloured cells (archived/placed/found) does NOT — without this
        # call, that branch draws with whatever default font the painter
        # already had, so archived/placed/found GC codes silently ignored
        # the text-size setting while every other coloured/uncoloured cell
        # respected it. Safe to call unconditionally: it only enriches
        # `option` in place and doesn't affect option.rect/state used below.
        self.initStyleOption(option, index)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)

        painter.save()

        if is_selected:
            painter.fillRect(option.rect, QColor("#3daee9"))
        else:
            bg = self._bg_color(index)
            if bg is not None:
                painter.fillRect(option.rect, bg)
            else:
                super().paint(painter, option, index)
                painter.restore()
                return

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        text_rect = option.rect.adjusted(4, 0, -4, 0)
        cache = index.data(Qt.ItemDataRole.UserRole)

        if is_selected:
            text_color = option.palette.highlightedText().color()
        elif bg is not None:
            text_color = self._text_for_bg(bg)
        else:
            text_color = option.palette.text().color()

        painter.setFont(option.font)
        painter.setPen(text_color)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )

        if not is_selected and cache is not None and cache.archived:
            fm = painter.fontMetrics()
            text_width = fm.horizontalAdvance(text)
            mid_y = option.rect.center().y()
            x_start = text_rect.left()
            painter.setPen(text_color)
            painter.drawLine(x_start, mid_y, x_start + text_width, mid_y)

        painter.restore()


class CacheTableModel(QAbstractTableModel):
    """Qt table model backed by a list of Cache objects."""

    flags_changed = Signal()          # emitteres når user_flag toggler
    sort_changed = Signal(str, bool)  # (col_id, ascending) når brugeren sorterer
    custom_value_changed = Signal(str)  # gc_code — a custom field was toggled (#1241)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._caches: list[Cache] = []
        self._distances: dict[int, float] = {}
        self._bearings: dict[int, float] = {}
        self._columns: list[str] = _get_active_columns()
        # Issue #1000: columns currently showing their short header ("L4")
        # because the full title doesn't fit — set by CacheTableView.
        self._short_headers: set[str] = set()
        # #1028: the custom fields of the visible custom columns, per cache
        self._custom: custom_fields.Values = custom_fields.EMPTY_VALUES

    def toggles(self, col: str) -> bool:
        """Whether a click on column *col* switches its value: user flag,
        FTF, locked, and boolean custom fields without an expression (#1241)."""
        if col in ("user_flag", "first_to_find", "locked"):
            return True
        name = custom_column_name(col)
        return name is not None and toggles_custom(self._custom.field(name),
                                                   self._custom.by_expression(name))

    def flags(self, index: QModelIndex | QPersistentModelIndex):
        base = super().flags(index)
        if index.isValid() and self.toggles(self._columns[index.column()]):
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def toggle_custom(self, index: QModelIndex | QPersistentModelIndex) -> Optional[str]:
        """Switch the boolean custom field in *index*'s column for its cache
        and save it (#1241). An error message when it can't be saved."""
        name = custom_column_name(self._columns[index.column()])
        if name is None or not self.toggles(self._columns[index.column()]):
            return None
        code = self._caches[index.row()].gc_code
        try:
            custom_fields.write_active_values(
                code, {name: not is_custom_true(self._custom.raw(code, name))})
        except (custom_fields.CustomFieldError, custom_fields.CompanionError,
                sqlite3.Error, OSError) as exc:
            logging.getLogger(__name__).warning(
                "cache table: custom value %s of %s not saved: %s", name, code, exc)
            return tr("wp_custom_save_failed", error=exc)
        self.reload_custom([code])
        self.custom_value_changed.emit(code)
        return None

    def setData(self, index: QModelIndex | QPersistentModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        """Toggle user_flag, first_to_find eller locked når brugeren klikker på kolonnen."""
        if not index.isValid():
            return False
        col = self._columns[index.column()]
        if custom_column_name(col) is not None:
            return self.toggles(col) and self.toggle_custom(index) is None
        if col not in ("user_flag", "first_to_find", "locked"):
            return False
        cache = self._caches[index.row()]
        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        if col == "user_flag":
            new_val = not bool(cache.user_flag)
            with get_session() as session:
                c = session.query(CacheModel).filter_by(gc_code=cache.gc_code).first()
                if c:
                    c.user_flag = new_val
            cache.user_flag = new_val
            self.flags_changed.emit()
        elif col == "locked":
            # Issue #202: lock/unlock a cache directly from the grid.
            new_val = not bool(cache.locked)
            with get_session() as session:
                c = session.query(CacheModel).filter_by(gc_code=cache.gc_code).first()
                if c:
                    c.locked = new_val
            cache.locked = new_val
        else:  # first_to_find
            new_val = not bool(cache.first_to_find)
            with get_session() as session:
                c = session.query(CacheModel).filter_by(gc_code=cache.gc_code).first()
                if c:
                    c.first_to_find = new_val
            cache.first_to_find = new_val
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole])
        return True

    def reload_columns(self) -> None:
        """Genindlæs kolonnedefinitioner fra indstillinger."""
        self.beginResetModel()
        self._columns = _get_active_columns()
        # #1028: a custom column just turned on needs its values
        if self.needs_custom_values():
            self._custom = self._load_custom()
        self.endResetModel()

    def load(self, caches: list[Cache],
             custom: Optional[custom_fields.Values] = None) -> None:
        """Show *caches*; *custom* holds the values of the visible custom
        columns (loaded here when None and such a column is visible)."""
        self.beginResetModel()
        self._caches = caches
        self._update_distances()
        self._custom = custom if custom is not None else self._load_custom()
        self.endResetModel()

    # ── #1028: custom field columns ─────────────────────────────────────────

    def custom_names(self) -> list[str]:
        """The field names of the visible custom columns."""
        return [n for n in (custom_column_name(c) for c in self._columns) if n is not None]

    def _load_custom(self, codes: Optional[list[str]] = None) -> custom_fields.Values:
        names = self.custom_names()
        if not names:
            return custom_fields.EMPTY_VALUES
        try:
            return custom_fields.active_values(names, codes)
        except Exception:
            import logging
            logging.getLogger(__name__).warning("cache table: custom values not loaded",
                                                exc_info=True)
            return custom_fields.EMPTY_VALUES

    def needs_custom_values(self) -> bool:
        """A visible custom column whose values aren't loaded."""
        return any(self._custom.field(n) is None for n in self.custom_names())

    def reload_custom(self, codes: Optional[list[str]] = None) -> None:
        """Reload the custom values — of *codes* only, if given."""
        if codes is None:
            self._custom = self._load_custom()
        else:
            self._custom = self._custom.merged(self._load_custom(codes))
        if self._caches:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self._caches) - 1, len(self._columns) - 1))

    def _custom_text(self, cache: Cache, name: str) -> str:
        f = self._custom.field(name)
        if f is None:
            return ""
        return format_custom_value(f, self._custom.display(cache.gc_code, name),
                                   self._custom.by_expression(name))

    # ── #195: Quick Filter ──────────────────────────────────────────────────

    def quick_filter(self, cache: Cache, col: str) -> Optional[BaseFilter]:
        """The filter on *cache*'s value in column *col*, or None if that
        can't be filtered on."""
        name = custom_column_name(col)
        if name is None:
            return filter_for_column(cache, col)
        f = self._custom.field(name)
        # A filter tests the stored value, not an expression's result.
        if f is None or self._custom.by_expression(name):
            return None
        return filter_for_custom_field(f.name, f.type, self._custom.raw(cache.gc_code, name))

    def quick_filter_text(self, cache: Cache, col: str) -> str:
        """*cache*'s value in column *col* for the Quick Filter menu — also
        for the columns that show an icon or a tick."""
        on = flag_value(cache, col)
        name = custom_column_name(col)
        if name is not None:
            f = self._custom.field(name)
            if f is not None and f.type == custom_fields.TYPE_BOOLEAN:
                on = is_custom_true(self._custom.raw(cache.gc_code, name))
        if on is not None:
            return tr("yes") if on else tr("no")
        if col == "cache_type":
            return _type_text(cache.cache_type)
        if col == "container":
            return cache.container or ""
        if col == "favorite_points":
            return str(cache.favorite_points or 0)
        return self._display_value(cache, col) or tr("filter_op_empty")

    def _update_distances(self) -> None:
        self._distances = {}
        self._bearings = {}
        for c in self._caches:
            if c.distance is not None:
                self._distances[c.id] = float(c.distance)
            if c.bearing is not None:
                self._bearings[c.id] = float(c.bearing)

    def update_distance(self, cache) -> None:
        """Take *cache*'s distance and bearing again (#1307), after one row
        was reloaded from the database."""
        for values, value in ((self._distances, cache.distance), (self._bearings, cache.bearing)):
            if value is None:
                values.pop(cache.id, None)
            else:
                values[cache.id] = float(value)

    def cache_at(self, row: int) -> Optional[Cache]:
        if 0 <= row < len(self._caches):
            return self._caches[row]
        return None

    def has_lightweight_caches(self) -> bool:
        """Issue #658 follow-up: True if any currently loaded row is a
        LightweightCache — which deliberately doesn't carry
        encoded_hints/full UserNote.note text (see its docstring). Lets a
        caller decide whether toggling on the "Hints"/"Notes" column via
        the Column Chooser (which only swaps visible columns, not the
        loaded data — see reload_columns()) needs a full DB re-query to
        avoid an AttributeError on the next repaint."""
        from opensak.filters.engine import LightweightCache
        return any(isinstance(c, LightweightCache) for c in self._caches)

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._caches)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self._columns)

    def set_short_header(self, col_id: str, short: bool) -> None:
        """Show *col_id*'s short header (True) or its full title (#1000)."""
        if (col_id in self._short_headers) == short:
            return
        if short:
            self._short_headers.add(col_id)
        else:
            self._short_headers.discard(col_id)
        if col_id in self._columns:
            section = self._columns.index(col_id)
            self.headerDataChanged.emit(Qt.Orientation.Horizontal, section, section)

    def headerData(self, section: int, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                col_id = self._columns[section]
                if col_id == "corrected":
                    # Issue #354: ikon-only header (DecorationRole nedenfor).
                    # "CC"-teksten fra sprogfilerne bruges IKKE her — den ville
                    # blive klemt sammen med Qt's indbyggede sorterings-pil i
                    # den smalle 40px kolonne. col_corrected-nøglen holdes
                    # ikke-tom i sprogfilerne udelukkende for at bestå
                    # test_no_empty_values; den reelle tekst til Column Chooser
                    # kommer fra det delte detail_corrected_coords-nøgle.
                    return ""
                if col_id in ("found", "premium_only", "favorite_points", "trackables"):
                    # Issue #489: samme icon-only header-mønster som "corrected"
                    # — GSAK-stil ikoner i stedet for tekst. Fuld tekst vises
                    # stadig som tooltip (ToolTipRole nedenfor) og i Column
                    # Chooser (via get_column_defs(), uændret).
                    return ""
                if col_id in self._short_headers and col_id in SHORT_HEADER_KEYS:
                    return tr(SHORT_HEADER_KEYS[col_id])
                return get_column_defs().get(col_id, (col_id, 80))[0]
            if role == Qt.ItemDataRole.ToolTipRole:
                col_id = self._columns[section]
                if col_id in SHORT_HEADER_KEYS:
                    # Issue #1000: the full title, also when "L4" is shown.
                    return get_column_defs().get(col_id, (col_id, 80))[0]
                if col_id == "corrected":
                    return tr("col_corrected_header_tooltip")
                if col_id == "user_flag":
                    return tr("col_user_flag_header_tooltip")
                if col_id == "locked":
                    return tr("col_locked_header_tooltip")
                if col_id == "first_to_find":
                    return tr("col_first_to_find_header_tooltip")
                if col_id in ("found", "premium_only", "favorite_points", "trackables"):
                    # Issue #489: header blev icon-only — den oprindelige
                    # kolonnetekst genbruges direkte som tooltip.
                    return get_column_defs().get(col_id, (col_id, 80))[0]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignCenter
            if role == Qt.ItemDataRole.DecorationRole:
                col_id = self._columns[section]
                # Issue #556: header icons for these icon-only columns were
                # hardcoded to 14px regardless of the user's Text Size setting
                # (Settings → Appearance), making them hard to read even at
                # Medium/Large — feedback from Mike Wood. Now scaled with the
                # same "grid_icon" sizes already used for the type icon in
                # the grid rows, so header and row icons stay visually
                # consistent and both respond to the existing setting.
                icon_size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"]
                if col_id == "corrected":
                    # Issue #354: ikon-only header, samme SVG-trekant som kolonnens celler
                    return get_corrected_coords_icon(icon_size)
                if col_id == "found":
                    return get_found_icon(icon_size)
                if col_id == "premium_only":
                    return get_premium_icon(icon_size)
                if col_id == "favorite_points":
                    return get_favorite_points_icon(icon_size)
                if col_id == "trackables":
                    return get_trackable_icon(icon_size)
        return None

    def data(self, index: QModelIndex | QPersistentModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        cache = self._caches[index.row()]
        col = self._columns[index.column()]

        if role == Qt.ItemDataRole.DisplayRole:
            if col == ROW_NUMBER_COLUMN:
                # Issue #545: the model keeps the caches in the order shown,
                # so the row is the position — recomputed on every sort and
                # filter, since both reset the model.
                return str(index.row() + 1)
            return self._display_value(cache, col)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            custom_name = custom_column_name(col)
            if custom_name is not None:
                custom_field = self._custom.field(custom_name)
                if custom_field is not None and custom_field.type in CUSTOM_CENTERED_TYPES:
                    return Qt.AlignmentFlag.AlignCenter
                return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            # Issue #733: short values are centered and long free text is
            # left-aligned (#431, #603). Listing the left-aligned columns
            # rather than the centered ones keeps new columns consistent.
            if col not in _LEFT_ALIGNED_COLUMNS:
                return Qt.AlignmentFlag.AlignCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        if role == Qt.ItemDataRole.FontRole:
            text_size = getattr(get_settings(), "text_size", TextSize.MEDIUM)
            font = QFont()
            font.setPointSize(TEXT_SIZE_MAP[text_size]["grid"])
            if cache.found:
                font.setItalic(True)
            if col == "name" and (cache.waypoint_count or 0) > 0:
                font.setBold(True)
            return font

        if role == Qt.ItemDataRole.ToolTipRole:
            if col == "cache_type":
                t = cache.cache_type or ""
                return t.replace("Unknown", "Mystery")
            if col == "corrected":
                note = cache.user_note
                if (note and note.is_corrected
                        and note.corrected_lat is not None
                        and note.corrected_lon is not None):
                    fmt = get_settings().coord_format
                    coords = format_coords(note.corrected_lat, note.corrected_lon, fmt)
                    return tr("col_corrected_tooltip", coords=coords)
            if col == "user_flag":
                if not cache.user_flag:
                    return tr("col_user_flag_tooltip")
            if col == "locked":
                return tr("col_locked_tooltip") if cache.locked else tr("col_locked_tooltip_unset")
            if col in ("latitude", "longitude"):
                # Vis tooltip der angiver om koordinaterne er korrigerede
                note = cache.user_note
                if note and note.is_corrected:
                    return tr("detail_corrected_coords")
                return tr("col_coord_tooltip_original")
            if col == "last_four_logs" and cache.last_four_logs:
                # Full multi-line detail — the cell itself now shows 4
                # colored squares (LastFourLogsDelegate), not text.
                lines = []
                for date_str, log_type, finder in _parse_last_four_logs(cache.last_four_logs):
                    date_str = date_str.split("T")[0]
                    lines.append(f"{date_str}  {log_type}  —  {finder}" if finder else f"{date_str}  {log_type}")
                return "\n".join(lines)

        if role == Qt.ItemDataRole.DecorationRole:
            return self._decoration_value(cache, col)

        if role == Qt.ItemDataRole.UserRole + 10:
            # Dict med size + type til SizeBarDelegate
            return {
                "size": (cache.container or "").lower(),
                "type": (cache.cache_type or "").lower(),
            }

        if role == Qt.ItemDataRole.UserRole:
            return cache

        return None

    # ── Cache-type string → icon key ──────────────────────────────────────────

    @staticmethod
    def _type_icon_key(cache: Cache) -> str:
        """Map a Cache object to an icon_provider key (cache type only, ikke status).

        Issue #594: disabled and archived caches keep their type here; the
        status is shown by _type_icon_status() (a greyed icon) instead of
        one generic icon for every type."""
        t = (cache.cache_type or "").lower()
        mapping = {
            "traditional cache":            "traditional",
            "multi-cache":                  "multi",
            "mystery cache":                "mystery",
            "unknown cache":                "mystery",
            "letterbox hybrid":             "letterbox",
            "wherigo cache":                "wherigo",
            "earthcache":                   "earthcache",
            "virtual cache":                "virtual",
            "webcam cache":                 "webcam",
            "event cache":                  "event",
            "cache in trash out event":     "cito",
            "mega-event cache":             "mega_event",
            "giga-event cache":             "giga_event",
            "lab cache":                    "lab_cache",
            "community celebration event":  "community_celebration",
            "gps adventures maze":          "gps_adventures",
            "gps adventures maze exhibit":  "gps_adventures",
            "gps adventures exhibit":       "gps_adventures",
            "locationless (reverse) cache": "locationless",
            "project a.p.e. cache":         "project_ape",
            "groundspeak hq":               "geocaching_hq",
            # Custom waypoint types (CUSTOM_WP_TYPES) — see icon_provider.py
            # _DB_TYPE_KEY_MAP / _TYPE_FILE_MAP for the matching icon assets.
            "parking area":                 "parking_area",
            "trailhead":                    "trailhead",
            "stage":                        "stage",
            "final location":               "final_location",
            "reference point":              "reference_point",
            "waypoint":                     "waypoint",
            "hotel/poi":                    "hotel_poi",
            "custom":                       "custom_wp",
        }
        return mapping.get(t, "unknown")

    @staticmethod
    def _type_icon_status(cache: Cache) -> str | None:
        """Issue #594: how the type icon is drawn — archived wins over disabled."""
        if cache.archived:
            return STATUS_ARCHIVED
        if not cache.available:
            return STATUS_DISABLED
        return None

    def _decoration_value(self, cache: Cache, col: str):
        """Return QIcon for columns that show icons."""
        if col == "cache_type":
            if get_type_display() == "text":
                return None
            icon_size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"]
            return get_cache_type_icon(
                self._type_icon_key(cache), size=icon_size,
                status=self._type_icon_status(cache),
            )
        if col == "container":
            # "bar" mode: SizeBarDelegate paints the segments; returning an icon
            # here would cause super().paint() to draw it behind the first bar
            # segment, producing a visual artifact (issue #416).
            # "text" mode: display value is plain text, no decoration needed.
            return None
        if col == "user_flag":
            return get_flag_icon(16) if cache.user_flag else get_flag_placeholder_icon(16)
        if col == "locked":
            return get_lock_icon(16) if cache.locked else get_lock_placeholder_icon(16)
        if col == "corrected":
            note = cache.user_note
            if note and note.is_corrected:
                # Issue #557: was hardcoded to 16px — didn't follow the Text
                # Size setting at all, so at TextSize.SMALL this cell icon
                # ended up visibly *bigger* than the (now correctly scaled)
                # header icon above it. Matches the "grid_icon" size used
                # for the cache-type icon in the same row.
                icon_size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"]
                return get_corrected_coords_icon(icon_size)
            return None
        if col == "found":
            if not cache.found:
                return None
            icon_size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"]
            return get_found_icon(icon_size)
        if col == "premium_only":
            if not cache.premium_only:
                return None
            icon_size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"]
            return get_premium_icon(icon_size)
        return None

    @staticmethod
    def _effective_coords(cache: Cache) -> tuple[float | None, float | None]:
        """Returnér de effektive koordinater (corrected hvis sat, ellers original).

        Bruges af latitude/longitude-kolonnerne så visningen matcher kortet,
        som også viser corrected hvis tilgængelige.
        """
        note = cache.user_note
        if (note and note.is_corrected
                and note.corrected_lat is not None
                and note.corrected_lon is not None):
            return note.corrected_lat, note.corrected_lon
        return cache.latitude, cache.longitude

    def _display_value(self, cache: Cache, col: str) -> str:
        if col == "gc_code":
            return cache.gc_code or ""
        if col == "name":
            return cache.name or ""
        if col == "cache_type":
            if get_type_display() in ("text", "both"):
                return _type_text(cache.cache_type)
            return ""  # icon-only: DecorationRole, full name in tooltip
        if col == "difficulty":
            return f"{cache.difficulty:.1f}" if cache.difficulty else "?"
        if col == "terrain":
            return f"{cache.terrain:.1f}" if cache.terrain else "?"
        if col == "container":
            if get_container_display() == "text":
                return _container_text(cache.container, cache.cache_type)
            return ""   # bar: delegate draws
        if col == "country":
            return cache.country or ""
        if col == "state":
            return cache.state or ""
        if col == "county":
            return cache.county or ""
        if col == "distance":
            dist = self._distances.get(cache.id)
            if dist is None:
                return "?"
            if get_settings().use_miles:
                return f"{dist * 0.621371:.1f} mi"
            return f"{dist:.1f} km"
        if col == "bearing":
            deg = self._bearings.get(cache.id)
            if deg is None:
                return "?"
            return _bearing_compass(deg)
        if col == "found":
            # Issue #489: icon-only (DecorationRole) — smiley i stedet for "✓".
            return ""
        if col == "placed_by":
            return cache.placed_by or ""
        if col == "hidden_date":
            return _format_date(cache.hidden_date) if cache.hidden_date else ""
        if col == "last_log":
            return _format_date(cache.last_log_date) if cache.last_log_date else ""
        if col == "log_count":
            # Issue #87: use cached log_count column instead of len(cache.logs)
            # because logs aren't loaded here for performance (accessing them
            # raises since #898). log_count is maintained on import.
            return str(cache.log_count or 0)
        if col == "dnf":
            return "DNF" if cache.dnf else ""
        if col == "premium_only":
            # Issue #489: icon-only (DecorationRole) — checkered-circle-ikon i stedet for "P".
            return ""
        if col == "archived":
            return "✓" if cache.archived else ""
        if col == "corrected":
            # Issue #354: icon-only (DecorationRole) — the old "📍" emoji
            # rendered too small / low-contrast on some platforms.
            return ""
        # ── Issue #84: Latitude og Longitude (i brugerens valgte format) ──────
        if col == "latitude":
            lat, _ = self._effective_coords(cache)
            if lat is None:
                return ""
            fmt = get_settings().coord_format
            return format_lat(lat, fmt)
        if col == "longitude":
            _, lon = self._effective_coords(cache)
            if lon is None:
                return ""
            fmt = get_settings().coord_format
            return format_lon(lon, fmt)
        # ── Issue #33: GSAK-compatible fields ─────────────────────────────────
        if col == "found_date":
            return _format_date(cache.found_date) if cache.found_date else ""
        if col == "dnf_date":
            return _format_date(cache.dnf_date) if cache.dnf_date else ""
        if col == "first_to_find":
            return "FTF" if cache.first_to_find else ""
        if col == "favorite_points":
            return str(cache.favorite_points) if cache.favorite_points is not None else ""
        if col == "trackables":
            # Issue #489/#491: blank when 0/None rather than always showing
            # "0" (unlike log_count) — most caches have no trackables, and a
            # column full of zeroes would be visual noise for little benefit.
            return str(cache.trackable_count) if cache.trackable_count else ""
        if col == "user_flag":
            # Issue #509: icon-only (DecorationRole) — the old "🚩" emoji got
            # visually distorted on found rows, whose FontRole is italicized;
            # emoji glyphs have no real italic form and some platforms
            # (Windows' Segoe UI Emoji) synthesize/clip one instead.
            return ""
        if col == "locked":
            # Issue #509 (follow-up): icon-only, same reasoning as user_flag above.
            return ""
        if col == "user_sort":
            return str(cache.user_sort) if cache.user_sort is not None else ""
        if col == "user_data_1":
            return cache.user_data_1 or ""
        if col == "user_data_2":
            return cache.user_data_2 or ""
        if col == "user_data_3":
            return cache.user_data_3 or ""
        if col == "user_data_4":
            return cache.user_data_4 or ""
        # ── Issue #658: additional GSAK-compatible columns ─────────────────────
        if col == "gc_cache_id":
            return cache.gc_cache_id or ""
        if col == "changed_date":
            return _format_date(cache.last_updated) if cache.last_updated else ""
        if col == "creation_date":
            # #1097: a recorded timestamp, stored as UTC — show the local day.
            return _format_date(utc_to_local(cache.imported_at)) if cache.imported_at else ""
        if col == "elevation":
            if cache.elevation is None:
                return ""
            suffix = "ft" if get_settings().use_miles else "m"
            value = cache.elevation * 3.28084 if get_settings().use_miles else cache.elevation
            return f"{value:.0f} {suffix}"
        if col == "find_count":
            return str(cache.find_count) if cache.find_count is not None else ""
        if col == "gc_note":
            return (cache.gc_note or "").replace("\n", " ").strip()
        if col == "guid":
            return cache.guid or ""
        if col == "hints":
            return (cache.encoded_hints or "").replace("\n", " ").strip()
        if col == "notes":
            note = cache.user_note
            return (note.note or "").replace("\n", " ").strip() if note else ""
        if col == "owner_id":
            return cache.owner_id or ""
        if col == "owner_name":
            return cache.owner_name or ""
        if col == "source":
            return cache.source_file or ""
        if col == "url":
            return cache.url or ""
        if col == "watch":
            return "✓" if cache.watch else ""
        # ── Issue #716: follow-up derived columns ───────────────────────────
        if col == "last_found_date":
            return _format_date(cache.last_found_date) if cache.last_found_date else ""
        if col == "last_gpx_update":
            # #1097: a recorded timestamp, stored as UTC — show the local day.
            return _format_date(utc_to_local(cache.last_gpx_update)) if cache.last_gpx_update else ""
        # ── Issue #1141: columns stored since #1139 ─────────────────────────
        if col == "last_user_update":
            # A recorded timestamp, stored as UTC (#1097) — show the local day.
            user_update = getattr(cache, "last_user_update", None)
            return _format_date(utc_to_local(user_update)) if user_update else ""
        if col == "symbol":
            return getattr(cache, "symbol", None) or ""
        if col == "last_four_logs":
            # Issue #716 (follow-up): drawn by LastFourLogsDelegate as 4
            # GSAK-style colored squares — no cell text, same as the other
            # icon-only columns (corrected/found/premium_only).
            return ""
        custom_name = custom_column_name(col)
        if custom_name is not None:
            return self._custom_text(cache, custom_name)
        return ""

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        if column >= len(self._columns):
            return
        col = self._columns[column]
        if col == ROW_NUMBER_COLUMN:
            return   # issue #545: a position, not a value to sort by
        reverse = (order == Qt.SortOrder.DescendingOrder)
        self.beginResetModel()
        if col == "difficulty":
            self._caches.sort(key=lambda c: c.difficulty or 0, reverse=reverse)
        elif col == "terrain":
            self._caches.sort(key=lambda c: c.terrain or 0, reverse=reverse)
        elif col == "distance":
            self._caches.sort(
                key=lambda c: self._distances.get(c.id, 99999), reverse=reverse
            )
        elif col == "bearing":
            self._caches.sort(
                key=lambda c: self._bearings.get(c.id, 999), reverse=reverse
            )
        elif col == "found":
            self._caches.sort(key=lambda c: int(c.found), reverse=reverse)
        elif col == "corrected":
            self._caches.sort(
                key=lambda c: int(
                    bool(c.user_note and c.user_note.is_corrected)
                ),
                reverse=reverse,
            )
        elif col == "log_count":
            # Issue #87: sort on cached log_count column (logs aren't loaded)
            self._caches.sort(
                key=lambda c: c.log_count or 0, reverse=reverse
            )
        elif col == "last_log":
            # Issue #186: sort on cached last_log_date column (logs aren't loaded)
            self._caches.sort(
                key=lambda c: c.last_log_date or datetime.min, reverse=reverse
            )
        elif col == "hidden_date":
            self._caches.sort(
                key=lambda c: c.hidden_date or datetime.min, reverse=reverse
            )
        elif col == "found_date":
            self._caches.sort(
                key=lambda c: c.found_date or datetime.min, reverse=reverse
            )
        elif col == "dnf_date":
            self._caches.sort(
                key=lambda c: c.dnf_date or datetime.min, reverse=reverse
            )
        elif col == "first_to_find":
            self._caches.sort(key=lambda c: int(c.first_to_find or False), reverse=reverse)
        elif col == "user_flag":
            self._caches.sort(key=lambda c: int(c.user_flag or False), reverse=reverse)
        elif col == "locked":
            self._caches.sort(key=lambda c: int(c.locked or False), reverse=reverse)
        elif col == "user_sort":
            self._caches.sort(key=lambda c: c.user_sort if c.user_sort is not None else 999999, reverse=reverse)
        elif col == "favorite_points":
            self._caches.sort(key=lambda c: c.favorite_points or 0, reverse=reverse)
        elif col == "trackables":
            self._caches.sort(key=lambda c: c.trackable_count or 0, reverse=reverse)
        elif col == "container":
            # Issue #90: Sort by logical container size, not alphabetically
            self._caches.sort(
                key=lambda c: _container_sort_key(c.container, c.cache_type),
                reverse=reverse,
            )
        elif col == "latitude":
            # Numerisk sortering på rå float — ikke formateret tekst
            # Bruger effektive koordinater (corrected hvis sat)
            self._caches.sort(
                key=lambda c: (v if (v := self._effective_coords(c)[0]) is not None
                               else -999.0),
                reverse=reverse,
            )
        elif col == "longitude":
            self._caches.sort(
                key=lambda c: (v if (v := self._effective_coords(c)[1]) is not None
                               else -999.0),
                reverse=reverse,
            )
        elif col == "name":
            self._caches.sort(
                key=lambda c: (c.name or "").lower(), reverse=reverse
            )
        elif col == "gc_code":
            self._caches.sort(key=lambda c: _gc_sort_key(c.gc_code or ""), reverse=reverse)
        # ── Issue #658: additional GSAK-compatible columns ──────────────────
        elif col == "changed_date":
            self._caches.sort(key=lambda c: c.last_updated or datetime.min, reverse=reverse)
        elif col == "creation_date":
            self._caches.sort(key=lambda c: c.imported_at or datetime.min, reverse=reverse)
        elif col == "notes":
            # Not a direct Cache attribute — lives on the user_note
            # relationship, so the generic fallback below (getattr(c, col))
            # would silently sort everything as "0".
            self._caches.sort(
                key=lambda c: ((c.user_note.note or "") if c.user_note else "").lower(),
                reverse=reverse,
            )
        elif col == "elevation":
            # Optional[float] — the generic fallback mixes "" (str, for
            # None rows) with float (for set rows), which crashes on
            # comparison. Same reasoning as favorite_points/user_sort below.
            self._caches.sort(key=lambda c: c.elevation if c.elevation is not None else -999999.0, reverse=reverse)
        elif col == "find_count":
            self._caches.sort(key=lambda c: c.find_count if c.find_count is not None else -1, reverse=reverse)
        elif col == "hints":
            # Column id "hints" maps to Cache.encoded_hints, not a same-named
            # attribute — the generic fallback would raise AttributeError.
            self._caches.sort(key=lambda c: (c.encoded_hints or "").lower(), reverse=reverse)
        elif col == "source":
            # Column id "source" maps to Cache.source_file.
            self._caches.sort(key=lambda c: (c.source_file or "").lower(), reverse=reverse)
        elif col == "last_found_date":
            self._caches.sort(key=lambda c: c.last_found_date or datetime.min, reverse=reverse)
        elif col == "last_gpx_update":
            self._caches.sort(key=lambda c: c.last_gpx_update or datetime.min, reverse=reverse)
        elif col == "last_four_logs":
            # Issue #1154: by the pattern the squares show, not the stored text
            sort_by_last_four_logs(self._caches, reverse=reverse)
        elif col == "last_user_update":
            self._caches.sort(
                key=lambda c: getattr(c, "last_user_update", None) or datetime.min,
                reverse=reverse,
            )
        elif (custom_name := custom_column_name(col)) is not None:
            # #1028: by the stored value, as GSAK sorts (not the display text)
            custom_field = self._custom.field(custom_name)
            if custom_field is not None:
                values, field_ = self._custom, custom_field
                self._caches.sort(
                    key=lambda c: custom_sort_key(field_, values.raw(c.gc_code, custom_name)),
                    reverse=reverse,
                )
        else:
            self._caches.sort(
                key=lambda c: (getattr(c, col) or "").lower()
                if isinstance(getattr(c, col), (str, type(None))) else getattr(c, col, 0) or 0,
                reverse=reverse
            )
        self.endResetModel()
        self.sort_changed.emit(col, not reverse)

    def refresh_visuals(self) -> None:
        """Force re-painting of all visible cells after UI size change."""
        if self._caches:
            first = self.index(0, 0)
            last = self.index(len(self._caches) - 1, len(self._columns) - 1)
            self.dataChanged.emit(first, last)


# Issue #557: vertical padding added around the header icon to get the
# horizontal header's fixed height (see _header_height_for() below). 20px
# for TextSize.SMALL (14px icon) matches the pre-#556 default header height,
# so SMALL users see no visual change; MEDIUM/LARGE grow from there.
_HEADER_ICON_VPAD = 6


def _header_height_for(text_size: TextSize) -> int:
    """Fixed horizontal-header height that comfortably fits the icon-only
    column headers at the given TextSize (issue #557 — Qt does not grow the
    header's own height just because headerData() returns a bigger icon;
    the previous flat height clipped the icon at TextSize.LARGE)."""
    return TEXT_SIZE_MAP[text_size]["grid_icon"] + _HEADER_ICON_VPAD


class _CacheTableHeaderView(QHeaderView):
    """Horizontal header for the cache table.

    Qt's default QHeaderView layout draws a section's decoration icon on one
    side and the sort-indicator arrow pinned to the opposite edge. For an
    icon-only column (no text) like "corrected", that means the icon and the
    arrow drift apart as the column is widened, instead of staying together
    as a pair (feedback on the Corrected coordinates column). This subclass
    only changes painting for icon-only columns; every other column falls
    back to the normal Qt painting untouched.
    """

    # Column ids that show only an icon in the header (no text) and should
    # therefore have their icon + sort arrow centered together as a pair.
    _ICON_ONLY_COLUMNS = {"corrected", "found", "premium_only", "favorite_points", "trackables"}

    # Issue #489: each icon-only column's header icon getter (14px, matching
    # the original "corrected" triangle). Looked up dynamically in
    # paintSection() below instead of hardcoding a single icon.
    _HEADER_ICON_GETTERS = {
        "corrected":       get_corrected_coords_icon,
        "found":           get_found_icon,
        "premium_only":    get_premium_icon,
        "favorite_points": get_favorite_points_icon,
        "trackables":      get_trackable_icon,
    }

    def __init__(self, columns_provider, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._columns_provider = columns_provider
        # A freshly constructed QHeaderView defaults to sectionsClickable=False.
        # QTableView's own auto-created header starts out True, which is why
        # swapping in this custom header silently broke click-to-sort until
        # this was added explicitly (setSortingEnabled() does not set it).
        self.setSectionsClickable(True)

    def paintSection(self, painter, rect, logicalIndex) -> None:
        columns = self._columns_provider()
        if (
            logicalIndex >= len(columns)
            or columns[logicalIndex] not in self._ICON_ONLY_COLUMNS
            or rect.width() <= 0 or rect.height() <= 0
        ):
            super().paintSection(painter, rect, logicalIndex)
            return

        painter.save()

        # Draw the section background/border only — no text, no icon, and no
        # native sort arrow (we position the icon and arrow ourselves below).
        opt = QStyleOptionHeader()
        self.initStyleOption(opt)
        opt.rect = rect
        opt.section = logicalIndex
        opt.text = ""
        opt.icon = QIcon()
        opt.sortIndicator = QStyleOptionHeader.SortIndicator.None_
        self.style().drawControl(QStyle.ControlElement.CE_Header, opt, painter, self)

        col_id = columns[logicalIndex]
        icon_getter = self._HEADER_ICON_GETTERS.get(col_id, get_corrected_coords_icon)
        # Issue #556: icon size now follows the Text Size setting (same
        # "grid_icon" scale as the type icon in the grid) instead of a fixed
        # 14px — the flat size was reported as hard to read. The sort arrow
        # is scaled proportionally so it stays balanced against the icon at
        # every size instead of looking oversized/undersized next to it.
        icon_size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"]
        icon = icon_getter(icon_size).pixmap(icon_size, icon_size)
        is_sorted = self.sortIndicatorSection() == logicalIndex

        arrow = None
        if is_sorted:
            arrow_size = max(7, round(icon_size * 0.64))
            arrow = QPixmap(arrow_size, arrow_size)
            arrow.fill(Qt.GlobalColor.transparent)
            arrow_opt = QStyleOptionHeader()
            self.initStyleOption(arrow_opt)
            arrow_opt.rect = arrow.rect()
            arrow_opt.sortIndicator = (
                QStyleOptionHeader.SortIndicator.SortDown
                if self.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
                else QStyleOptionHeader.SortIndicator.SortUp
            )
            arrow_painter = QPainter(arrow)
            self.style().drawPrimitive(
                QStyle.PrimitiveElement.PE_IndicatorHeaderArrow, arrow_opt, arrow_painter, self
            )
            arrow_painter.end()

        spacing = 3
        total_width = icon.width() + (spacing + arrow.width() if arrow else 0)
        x = rect.x() + (rect.width() - total_width) // 2
        painter.drawPixmap(x, rect.y() + (rect.height() - icon.height()) // 2, icon)
        if arrow:
            arrow_x = x + icon.width() + spacing
            painter.drawPixmap(arrow_x, rect.y() + (rect.height() - arrow.height()) // 2, arrow)

        painter.restore()


class CacheTableView(QTableView):
    """The main cache list widget."""

    cache_selected = Signal(object)
    flags_changed = Signal()          # videresendes fra model
    sort_changed = Signal(str, bool)  # (col_id, ascending) videresendes fra model
    location_updated = Signal()       # emitted after right-click location update
    edit_requested = Signal(object)   # emitted when user requests edit of a cache
    delete_requested = Signal(object)  # Cache — "Delete cache…" in the context menu (#693)
    quick_filter_requested = Signal(object, bool)  # (filter, add to the active filter?) (#195)
    center_point_requested = Signal(object)  # emitted with a Cache — "Sæt som centerpunkt" (#511)
    corrected_coords_changed = Signal(str)  # gc_code — emitted after Add/Edit/Clear
    found_status_changed = Signal(str)  # gc_code — emitted after Mark as Found (#649)
    custom_value_changed = Signal(str)  # gc_code — forwarded from the model (#1241)
                                             # corrected coordinates via the context menu
                                             # (issue #474: map wasn't refreshed until now)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._model = CacheTableModel()
        self.setModel(self._model)
        self._model.flags_changed.connect(self.flags_changed)
        self._model.custom_value_changed.connect(self.custom_value_changed)
        self._model.sort_changed.connect(self._on_model_sort_changed)
        # Gemmes som col_id, ikke indeks — indekset bliver forældet når
        # kolonner flyttes eller en database med andre kolonner åbnes.
        self._last_sort_col_id: Optional[str] = None
        self._last_sort_asc: bool = True
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setHorizontalHeader(_CacheTableHeaderView(lambda: self._model._columns, self))
        self.setSortingEnabled(True)
        self.verticalHeader().setVisible(False)
        self.setWordWrap(False)
        text_size = getattr(get_settings(), "text_size", TextSize.MEDIUM)
        # Issue #490: Qt derives QHeaderView's minimumSectionSize from the
        # header font's metrics, which varies by platform/font/DPI. If that
        # computed minimum exceeds our smallest configured row_height (20px
        # for TextSize.SMALL), setDefaultSectionSize() below gets silently
        # clamped up — the SMALL setting would then not actually apply.
        # Pin the minimum to our own smallest row_height so it never wins.
        self.verticalHeader().setMinimumSectionSize(
            min(v["row_height"] for v in TEXT_SIZE_MAP.values())
        )
        self.verticalHeader().setDefaultSectionSize(TEXT_SIZE_MAP[text_size]["row_height"])
        self._apply_header_height()
        self._applying_widths = False
        self._apply_column_widths()
        self.horizontalHeader().setSortIndicatorShown(True)
        # Issue #545: a click on Row Number sorts nothing; put the indicator
        # back on the column the list is sorted by. Connected after
        # QTableView's own handler, which has already called model.sort().
        self.horizontalHeader().sortIndicatorChanged.connect(self._on_sort_indicator_changed)
        self.horizontalHeader().setSectionsMovable(True)
        self.horizontalHeader().sectionResized.connect(self._on_column_resized)
        self.horizontalHeader().sectionMoved.connect(self._on_column_moved)
        self.selectionModel().currentRowChanged.connect(self._on_row_changed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)
        self.doubleClicked.connect(self._on_double_clicked)
        # Ensartet selection-farve på alle platforme (Windows bruger ellers grå)
        self.setStyleSheet("""
            QTableView {
                selection-background-color: #3daee9;
                selection-color: white;
            }
        """)

    def paintEvent(self, event) -> None:
        """
        Issue #463: vertikale gridlines mellem kolonner.

        Rækkerne bruger allerede alternating row colours til at adskille dem
        horisontalt, så setShowGrid() forbliver False (det ville også tegne
        vandrette linjer). Her tegnes kun en lodret linje ved højre kant af
        hver synlig kolonne (undtagen den sidste), oven på den normale
        rendering.

        Bemærk: en tidligere version af denne metode overrode drawRow() i
        stedet, men PySide6 eksponerer ikke drawRow som en overridable
        virtual (bekræftet med et instrumenteret render-tjek: metoden blev
        aldrig kaldt), så linjerne blev aldrig tegnet. paintEvent() er
        standardmetoden til den slags custom item-view-dekoration i
        PySide6/PyQt og bliver pålideligt kaldt.
        """
        super().paintEvent(event)
        row_count = self._model.rowCount()
        if row_count == 0:
            return
        viewport = self.viewport()
        bottom = min(
            self.rowViewportPosition(row_count - 1) + self.rowHeight(row_count - 1),
            viewport.height(),
        )
        if bottom <= 0:
            return
        painter = QPainter(viewport)
        painter.setPen(self.palette().color(QPalette.ColorRole.Mid))
        column_count = self._model.columnCount()
        for col in range(column_count - 1):
            if self.isColumnHidden(col):
                continue
            x = self.columnViewportPosition(col) + self.columnWidth(col)
            if 0 <= x <= viewport.width():
                painter.drawLine(x, 0, x, bottom)
        painter.end()

    def mousePressEvent(self, event) -> None:
        """Klik på user_flag-, first_to_find- eller locked-kolonnen toggler feltet direkte."""
        index = self.indexAt(event.pos())
        if index.isValid():
            col = self._model._columns[index.column()]
            if col in ("user_flag", "first_to_find", "locked") and event.button() == Qt.MouseButton.LeftButton:
                self._model.setData(index, None)
                return
            # #1241: a boolean custom field switches on a click too
            if self._model.toggles(col) and event.button() == Qt.MouseButton.LeftButton:
                error = self._model.toggle_custom(index)
                if error:
                    from PySide6.QtWidgets import QMessageBox
                    QMessageBox.warning(self, tr("warning"), error)
                return
        super().mousePressEvent(event)

    def _on_double_clicked(self, index) -> None:
        """
        Dobbeltklik på corrected-kolonnen åbner koordinatdialogen direkte.

        Issue #471: dobbeltklik alle andre steder i en cache-række åbner nu
        cachen på geocaching.com (samme adfærd som GSAK) — undtagen på
        user_flag/first_to_find/locked-kolonnerne, som allerede har deres
        egen single-click-toggle via mousePressEvent ovenfor; et
        dobbeltklik der også åbnede browseren dér ville være overraskende.
        """
        if not index.isValid():
            return
        col = self._model._columns[index.column()]
        cache = self._model.cache_at(index.row())
        if not cache:
            return
        if col == "corrected":
            self._edit_corrected(cache)
        elif not self._model.toggles(col):
            webbrowser.open(f"https://coord.info/{cache.gc_code}")

    def _apply_header_height(self) -> None:
        # Issue #557: see _header_height_for() — Qt's own sizeHint for the
        # header does not grow just because a section's DecorationRole icon
        # got bigger, so without this the icon-only headers clip at
        # TextSize.LARGE. Explicitly fixing the height keeps it in sync.
        text_size = getattr(get_settings(), "text_size", TextSize.MEDIUM)
        self.horizontalHeader().setFixedHeight(_header_height_for(text_size))

    def _apply_column_widths(self) -> None:
        self._applying_widths = True
        try:
            header = self.horizontalHeader()
            columns = self._model._columns
            saved = get_column_widths()
            for i, col_id in enumerate(columns):
                default_width = get_column_defs().get(col_id, (col_id, 80))[1]
                width = saved.get(col_id, default_width)
                self.setColumnWidth(i, width)
                # setColumnWidth() emits no sectionResized when the width
                # doesn't change, so set the short header here too (#1000).
                self._update_short_header(col_id, width)
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
                if col_id == "container":
                    if get_container_display() == "text":
                        self.setItemDelegateForColumn(i, None)  # type: ignore[arg-type]
                    else:
                        self._size_bar_delegate = SizeBarDelegate(self)
                        text_size = getattr(get_settings(), 'text_size', TextSize.MEDIUM)
                        sizes = TEXT_SIZE_MAP[text_size]
                        self._size_bar_delegate.set_icon_size(sizes["icon"])
                        self.setItemDelegateForColumn(i, self._size_bar_delegate)
                elif col_id == "cache_type":
                    self._cache_type_delegate = CacheTypeDelegate(self)
                    self.setItemDelegateForColumn(i, self._cache_type_delegate)
                elif col_id == "gc_code":
                    self._gc_code_delegate = GcCodeDelegate(self)
                    self.setItemDelegateForColumn(i, self._gc_code_delegate)
                elif col_id in ("corrected", "found", "premium_only"):
                    # Issue #489: samme generiske centrerings-delegate som
                    # "corrected" (#354) — den er stateless og læser blot
                    # DecorationRole, så den genbruges uændret her.
                    self._icon_only_delegate = CorrectedCoordsDelegate(self)
                    self.setItemDelegateForColumn(i, self._icon_only_delegate)
                elif col_id == "last_four_logs":
                    self._last_four_logs_delegate = LastFourLogsDelegate(self)
                    self.setItemDelegateForColumn(i, self._last_four_logs_delegate)
                else:
                    # None clears the column delegate (stub types it non-optional)
                    self.setItemDelegateForColumn(i, None)  # type: ignore[arg-type]
            if "name" in columns:
                name_idx = columns.index("name")
                header.setSectionResizeMode(
                    name_idx, QHeaderView.ResizeMode.Interactive
                )
            # Genskab visuel kolonne-rækkefølge fra opensak.json (issue #199).
            # `columns` er allerede i gemt rækkefølge — sørg for at header-sektionerne
            # følger samme rækkefølge visuelt (logisk indeks 0..n-1 i den orden).
            for visual_pos, _col_id in enumerate(columns):
                current_visual = header.visualIndex(visual_pos)
                if current_visual != visual_pos:
                    header.moveSection(current_visual, visual_pos)
        finally:
            self._applying_widths = False

    def _on_column_resized(self, logical_index: int, _old: int, new_size: int) -> None:
        columns = self._model._columns
        if logical_index >= len(columns):
            return
        col_id = columns[logical_index]
        # Before the _applying_widths check, so the header also follows the
        # widths applied from a column view or at start-up (#1000).
        self._update_short_header(col_id, new_size)
        if self._applying_widths:
            return
        widths = get_column_widths()
        widths[col_id] = new_size
        set_column_widths(widths)

    def autofit_columns(self) -> None:
        """Size each visible column to fit its contents and save the widths.

        Qt measures the header too, so a column with a short header (#1000)
        is measured with that short header: its data decides the width, and
        the full title comes back if it fits. Saved once at the end instead
        of once per column via _on_column_resized().
        """
        columns = self._model._columns
        widths = get_column_widths()
        self._applying_widths = True
        try:
            for i, col_id in enumerate(columns):
                if self.isColumnHidden(i):
                    continue
                if col_id in SHORT_HEADER_KEYS:
                    self._model.set_short_header(col_id, True)
                self.resizeColumnToContents(i)
                width = min(self.columnWidth(i), _AUTOFIT_MAX_WIDTH)
                self.setColumnWidth(i, width)
                # No sectionResized if the width came out unchanged.
                self._update_short_header(col_id, width)
                widths[col_id] = width
        finally:
            self._applying_widths = False
        set_column_widths(widths)

    def _update_short_header(self, col_id: str, width: int) -> None:
        """Show the short header ("L4") when the full title wouldn't fit in a
        column *width* pixels wide, instead of a cut-off title (#1000)."""
        if col_id not in SHORT_HEADER_KEYS:
            return
        header = self.horizontalHeader()
        title = get_column_defs().get(col_id, (col_id, 80))[0]
        margin = header.style().pixelMetric(QStyle.PixelMetric.PM_HeaderMargin, None, header)
        needed = (header.fontMetrics().horizontalAdvance(title)
                  + 2 * margin + _SORT_INDICATOR_ROOM)
        self._model.set_short_header(col_id, width < needed)

    def _on_column_moved(self, _logical_index: int, old_visual: int, new_visual: int) -> None:
        """Gem ny kolonne-rækkefølge når brugeren trækker en kolonne (issue #199)."""
        if self._applying_widths:
            return
        from opensak.gui.dialogs.column_dialog import set_visible_columns
        header = self.horizontalHeader()
        columns = self._model._columns
        # Byg ny rækkefølge af col_id'er baseret på aktuel visuel position
        new_order = [
            columns[header.logicalIndex(visual_pos)]
            for visual_pos in range(len(columns))
        ]
        set_visible_columns(new_order)
        # Model-reset nulstiller rækkevalget — husk valgt cache og vælg den
        # igen bagefter uden at trigge cache_selected (samme som
        # _reset_model_preserving_selection).
        current = self._model.cache_at(self.currentIndex().row())
        selected_gc = current.gc_code if current else None
        self.selectionModel().blockSignals(True)
        # Genindlæs model med ny logisk rækkefølge, og nulstil header til
        # identitets-rækkefølge (0..n-1) så fremtidige resizes/sorts matcher.
        self._applying_widths = True
        try:
            self._model.reload_columns()
            self._apply_column_widths()
            self._reapply_last_sort()
        finally:
            self._applying_widths = False
            if selected_gc:
                self.select_by_gc_code(selected_gc)
            self.selectionModel().blockSignals(False)

    def reload_columns(self) -> None:
        """Opdatér kolonner fra indstillinger."""
        self._model.reload_columns()
        self._apply_column_widths()
        self._reapply_last_sort()

    def _on_sort_indicator_changed(self, section: int, _order) -> None:
        """Issue #545: Row Number isn't sortable — restore the indicator."""
        cols = self._model._columns
        if section >= len(cols) or cols[section] != ROW_NUMBER_COLUMN:
            return
        header = self.horizontalHeader()
        header.blockSignals(True)
        if self._last_sort_col_id in cols:
            header.setSortIndicator(
                cols.index(self._last_sort_col_id),
                Qt.SortOrder.AscendingOrder if self._last_sort_asc
                else Qt.SortOrder.DescendingOrder,
            )
        else:
            header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        header.blockSignals(False)

    def _on_model_sort_changed(self, col_id: str, ascending: bool) -> None:
        """Store last sort so we can re-apply after reload."""
        self._last_sort_col_id = col_id
        self._last_sort_asc = ascending
        self.sort_changed.emit(col_id, ascending)

    def apply_sort(self, col_id: str, ascending: bool) -> None:
        """Genanvend sortering - kaldes fra mainwindow ved opstart/db-skift."""
        # Husk sorteringen selv om kolonnen ikke er synlig endnu (fx ved
        # db-skift, hvor apply_sort kaldes før reload_columns).
        self._last_sort_col_id = col_id
        self._last_sort_asc = ascending
        self._reapply_last_sort()

    def _reapply_last_sort(self) -> None:
        """Sortér modellen efter den huskede kolonne uden at udsende sort_changed."""
        cols = self._model._columns
        if self._last_sort_col_id not in cols:
            return
        col_idx = cols.index(self._last_sort_col_id)
        order = (Qt.SortOrder.AscendingOrder if self._last_sort_asc
                 else Qt.SortOrder.DescendingOrder)
        # Bloker sort_changed så gendan-kald ikke trigger _save_sort_for_active_db
        # (dette er et internt gendan-kald, ikke en bruger-handling)
        self._model.blockSignals(True)
        self._model.sort(col_idx, order)
        self._model.blockSignals(False)
        self.horizontalHeader().blockSignals(True)
        self.horizontalHeader().setSortIndicator(col_idx, order)
        self.horizontalHeader().blockSignals(False)

    def load_caches(self, caches: list[Cache],
                    custom: Optional[custom_fields.Values] = None) -> None:
        """*custom*: the values of the visible custom columns, if the caller
        has them (RefreshWorker loads them off the GUI thread)."""
        # Bloker row-changed signalet under load så første cache ikke
        # auto-selekteres og vises på kortet (Qt sætter current til række 0
        # efter beginResetModel/endResetModel)
        self.selectionModel().blockSignals(True)
        self._model.load(caches, custom)
        # Genanvend sortering - beginResetModel() nulstiller Qt sort-indikatoren
        self._reapply_last_sort()
        self.clearSelection()
        self.setCurrentIndex(self._model.index(-1, -1))
        self.selectionModel().blockSignals(False)

    def _on_row_changed(self, current, previous) -> None:
        cache = self._model.cache_at(current.row())
        if cache:
            self.cache_selected.emit(cache)

    def _show_context_menu(self, pos: QPoint) -> None:
        """Vis højreklik kontekstmenu for den valgte cache."""
        index = self.indexAt(pos)
        cache = self._model.cache_at(index.row())
        if not cache:
            return

        menu = QMenu(self)
        self._add_quick_filter_menu(menu, cache, self._model._columns[index.column()])
        menu.addSeparator()

        # Åbn på geocaching.com
        act_open = menu.addAction(tr("ctx_open_geocaching"))
        act_open.triggered.connect(
            lambda: webbrowser.open(f"https://coord.info/{cache.gc_code}")
        )

        # Åbn i kortapp — issue #951: brug de effektive koordinater
        # (corrected hvis sat, ellers original), samme regel som lat/lon-
        # kolonnerne, kortet og GPS-eksport. Har cachen korrigerede
        # koordinater, tilbydes de originale som et ekstra menupunkt.
        if cache.latitude and cache.longitude:
            s = get_settings()
            map_name = "OpenStreetMap" if s.map_provider == "osm" else "Google Maps"
            lat, lon = CacheTableModel._effective_coords(cache)
            act_maps = menu.addAction(tr("ctx_open_maps", map_name=map_name))
            act_maps.triggered.connect(
                lambda checked=False, la=lat, lo=lon: self._open_in_maps(la, lo)
            )
            if (lat, lon) != (cache.latitude, cache.longitude):
                act_maps_orig = menu.addAction(
                    tr("ctx_open_maps_original", map_name=map_name)
                )
                orig_lat, orig_lon = cache.latitude, cache.longitude
                act_maps_orig.triggered.connect(
                    lambda checked=False, la=orig_lat, lo=orig_lon:
                        self._open_in_maps(la, lo)
                )

            # Sæt som centerpunkt (issue #511 — GSAK's CenterPoint > Current
            # Cache). Genberegner Distance-kolonnen for alle caches ud fra
            # denne cache, indtil et andet punkt vælges.
            act_set_center = menu.addAction(tr("ctx_set_as_center"))
            act_set_center.triggered.connect(
                lambda checked=False, c=cache: self.center_point_requested.emit(c)
            )

        menu.addSeparator()

        # Kopiér GC kode
        act_copy_gc = menu.addAction(tr("ctx_copy_gc"))
        act_copy_gc.triggered.connect(lambda: self._copy_to_clipboard(cache.gc_code))

        # Kopiér koordinater — i det valgte format. Issue #1003: som "Åbn i
        # kortapp" (#951) bruges de effektive koordinater (corrected hvis
        # sat), og de originale får et ekstra punkt når cachen er korrigeret.
        if cache.latitude and cache.longitude:
            fmt = get_settings().coord_format
            eff_lat, eff_lon = CacheTableModel._effective_coords(cache)
            if eff_lat is None or eff_lon is None:   # not reached: originals are set
                eff_lat, eff_lon = cache.latitude, cache.longitude
            coords = format_coords(eff_lat, eff_lon, fmt)
            act_copy_coords = menu.addAction(tr("ctx_copy_coords"))
            act_copy_coords.triggered.connect(
                lambda checked=False, text=coords: self._copy_to_clipboard(text)
            )
            if (eff_lat, eff_lon) != (cache.latitude, cache.longitude):
                orig_coords = format_coords(cache.latitude, cache.longitude, fmt)
                act_copy_orig = menu.addAction(tr("ctx_copy_coords_original"))
                act_copy_orig.triggered.connect(
                    lambda checked=False, text=orig_coords:
                        self._copy_to_clipboard(text)
                )

            # Åbn koordinatkonverter — med de effektive koordinater (#1003)
            act_converter = menu.addAction(tr("ctx_coord_converter"))
            act_converter.triggered.connect(
                lambda checked=False, la=eff_lat, lo=eff_lon:
                    self._open_converter(la, lo)
            )

        menu.addSeparator()

        # Korrigerede koordinater. Issue #1410: no QIcon here — the label
        # carries its own emoji like every other entry. A single QIcon makes
        # Qt reserve an icon gutter for the whole menu, which pushed all the
        # other (emoji-prefixed) labels to the right.
        note = cache.user_note
        has_corrected = note and note.is_corrected
        # Issue #1444: ⚠️ becomes 🧩 with the Official Geocaching icon set.
        if has_corrected:
            act_edit_corrected = menu.addAction(
                corrected_coords_menu_text(tr("ctx_edit_corrected")))
        else:
            act_edit_corrected = menu.addAction(
                corrected_coords_menu_text(tr("ctx_add_corrected")))
        act_edit_corrected.triggered.connect(
            lambda checked=False, c=cache: self._edit_corrected(c)
        )
        if has_corrected:
            act_clear_corrected = menu.addAction(tr("ctx_clear_corrected"))
            act_clear_corrected.triggered.connect(
                lambda checked=False, c=cache: self._clear_corrected(c)
            )

        menu.addSeparator()

        # Rediger cache
        act_edit = menu.addAction(tr("ctx_edit_cache"))
        act_edit.triggered.connect(
            lambda checked=False, c=cache: self.edit_requested.emit(c)
        )
        # Issue #693: the cache under the mouse, which is not necessarily
        # the selected one — a right-click doesn't change the selection.
        act_delete = menu.addAction(tr("ctx_delete_cache"))
        act_delete.triggered.connect(
            lambda checked=False, c=cache: self.delete_requested.emit(c)
        )

        menu.addSeparator()

        # Marker som fundet / ikke fundet
        if cache.found:
            act_edit_date = menu.addAction(tr("ctx_edit_found_date"))
            act_edit_date.triggered.connect(lambda: self._toggle_found(cache, True))
            act_found = menu.addAction(tr("ctx_mark_not_found"))
            act_found.triggered.connect(lambda: self._toggle_found(cache, False))
        else:
            act_found = menu.addAction(tr("ctx_mark_found"))
            act_found.triggered.connect(lambda: self._toggle_found(cache, True))

        from opensak.utils import flags
        if flags.reverse_geocoding:
            menu.addSeparator()

            act_update_loc = menu.addAction(tr("ctx_update_location"))
            gc = cache.gc_code
            act_update_loc.triggered.connect(
                lambda checked=False, code=gc: self._update_location(code)
            )

        menu.exec(self.viewport().mapToGlobal(pos))

    def _add_quick_filter_menu(self, menu: QMenu, cache: Cache, col: str) -> None:
        """#195: GSAK's Quick Filter — filter on the value of the clicked cell."""
        # The header of this column is short for its narrow cells.
        cell = (tr("detail_corrected_coords") if col == "corrected"
                else get_column_defs().get(col, (col, 0))[0])
        quick_filter = self._model.quick_filter(cache, col)
        if quick_filter is not None:
            value = " ".join(self._model.quick_filter_text(cache, col).split())
            if len(value) > _QUICK_FILTER_MAX_TEXT:
                value = value[:_QUICK_FILTER_MAX_TEXT - 1] + "…"
            cell = f"{cell} = {value}"
        # "&" would underline the next letter
        submenu = menu.addMenu(tr("ctx_quick_filter", cell=cell.replace("&", "&&")))
        submenu.setEnabled(quick_filter is not None)
        for text, add in ((tr("filter_lp_replace"), False),
                          (tr("ctx_quick_filter_add"), True)):
            submenu.addAction(text).triggered.connect(
                lambda checked=False, a=add: self.quick_filter_requested.emit(quick_filter, a)
            )

    @staticmethod
    def _open_in_maps(lat: float, lon: float) -> None:
        """Åbn koordinaterne i den valgte kortudbyder (Settings → Map)."""
        webbrowser.open(get_settings().get_maps_url(lat, lon))

    def _edit_corrected(self, cache: Cache) -> None:
        """Åbn dialog til at sætte/redigere korrigerede koordinater."""
        from opensak.gui.dialogs.corrected_coords_dialog import CorrectedCoordsDialog
        note = cache.user_note
        cur_lat = note.corrected_lat if (note and note.is_corrected) else None
        cur_lon = note.corrected_lon if (note and note.is_corrected) else None
        dlg = CorrectedCoordsDialog(
            gc_code=cache.gc_code,
            orig_lat=cache.latitude,
            orig_lon=cache.longitude,
            corrected_lat=cur_lat,
            corrected_lon=cur_lon,
            parent=self,
        )
        if dlg.exec():
            lat, lon = dlg.get_coords()
            self._save_corrected(cache, lat, lon)

    def _clear_corrected(self, cache: Cache) -> None:
        """Slet korrigerede koordinater."""
        self._save_corrected(cache, None, None)

    def _save_corrected(self, cache: Cache, lat, lon) -> None:
        from opensak.db.corrected_coords import set_corrected_coords
        if not set_corrected_coords(cache.gc_code, lat, lon):
            return
        # Issue #474: mainwindow refreshes the table row (refresh_cache_row),
        # map pin and detail panel from this signal — the same handler for
        # every entry point, so no row reload here.
        self.corrected_coords_changed.emit(cache.gc_code)

    def _open_converter(self, lat: float, lon: float) -> None:
        """Åbn koordinatkonverter popup."""
        from opensak.gui.dialogs.coord_converter_dialog import CoordConverterDialog
        dlg = CoordConverterDialog(lat, lon, parent=self)
        dlg.exec()

    def _copy_to_clipboard(self, text: str) -> None:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(text)

    def _toggle_found(self, cache, found: bool) -> None:
        # Issue #649: marking a cache as found used to be a silent
        # cache.found = True flip with no found_date and no Log row. Since
        # GPX export only ever serializes existing cache.logs, that meant a
        # manually-found cache exported with no "Found it" entry at all —
        # GSAK (or any re-import) then saw no matching log and didn't treat
        # it as found either, even though OpenSAK's own list showed it as
        # found. This is a real gap for Adventure Lab Caches specifically,
        # where geocaching.com auto-logs the parent AD Lab found with no
        # real per-stage log to import, so manual marking is the only way
        # in — and it produced nothing exportable.
        #
        # "Mark as found" / "Edit found date" opens a dialog for the found
        # date (default today, or the cache's current found_date when
        # editing) and creates or updates a matching Log row (type
        # "Found it", or "Attended" for event-type caches — see
        # EVENT_LOG_CACHE_TYPES/FOUND_LOG_TYPES — finder = configured GC
        # username, date = chosen date), so the find round-trips correctly
        # through GPX export. Re-running this on an already-found cache
        # (the "Edit found date…" menu entry) updates the existing own
        # found-type log's date in place instead of adding a duplicate.
        #
        # "Mark as not found" clears found_date along with found — GSAK
        # links the two the same way (clearing the date clears found
        # status and vice versa), and leaving a found_date behind on an
        # unfound cache is confusing, dangling state. It deliberately does
        # NOT touch existing Log rows though: deleting/rewriting log
        # history risks destroying real, imported found logs (e.g. a
        # genuine earlier find from before this cache was re-marked), and
        # there's no reliable way to tell "the log this feature created"
        # apart from "a real imported log" well enough to safely delete
        # just the former.
        if found:
            gc_username = (get_settings().gc_username or "").strip()
            if not gc_username:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(
                    self, tr("mark_found_dialog_title"),
                    tr("mark_found_no_username_warning"),
                )
                return

            current_date = cache.found_date.date() if (cache.found and cache.found_date) else None

            from opensak.gui.dialogs.mark_found_dialog import MarkFoundDialog
            dlg = MarkFoundDialog(cache.gc_code, cache.name or "", current_date=current_date, parent=self)
            if not dlg.exec():
                return
            found_date = dlg.get_date()
            if found_date is None:
                return

            from datetime import datetime, time as dt_time
            found_dt = datetime.combine(found_date, dt_time())

            from opensak.db.database import get_session
            from opensak.db.models import Cache as CacheModel, Log
            from opensak.utils.constants import EVENT_LOG_CACHE_TYPES, FOUND_LOG_TYPES

            with get_session() as session:
                c = session.query(CacheModel).filter_by(gc_code=cache.gc_code).first()
                if not c:
                    return
                log_type = "Attended" if (c.cache_type in EVENT_LOG_CACHE_TYPES) else "Found it"
                gc_finder_id = (get_settings().gc_finder_id or "").strip() or None

                # Editing an already-found cache: update the most recent
                # own found-type log's date in place rather than adding
                # another one each time the date is adjusted.
                own_log = None
                for lg in sorted(c.logs, key=lambda l: l.log_date or datetime.min, reverse=True):
                    if lg.log_type not in FOUND_LOG_TYPES:
                        continue
                    if gc_finder_id and lg.finder_id == gc_finder_id:
                        own_log = lg
                        break
                    if not gc_finder_id and (lg.finder or "").strip().lower() == gc_username.lower():
                        own_log = lg
                        break

                if own_log is not None:
                    own_log.log_type = log_type
                    own_log.log_date = found_dt
                else:
                    session.add(Log(
                        cache_id=c.id,
                        log_type=log_type,
                        log_date=found_dt,
                        finder=gc_username,
                        finder_id=gc_finder_id,
                        text="",
                        logged_by_owner=False,
                    ))

                c.found = True
                c.found_date = found_dt

                # Issue #1421: the new or moved log changes the cached log
                # summaries (Last 4 Logs, log count, last log date, last
                # found date, own found-log count). Recalculate them the way
                # the importer derives them, as macro writes already do —
                # last_found_date included, so moving a find to an earlier
                # date no longer leaves the old, later date behind.
                from opensak.macro.cache_write import _session_executor, refresh_derived
                session.flush()
                refresh_derived(_session_executor(session), {c.id: {"logs"}})

            # Issue #649 follow-up: don't mutate the passed-in `cache`
            # object directly — the table's model may hold LightweightCache
            # rows (the #627 fast query path, now unconditional), which are
            # read-only for everything except a small quick-toggle
            # whitelist and raise AttributeError on `.found = ...` exactly
            # like this used to. refresh_cache_row() re-fetches a real,
            # full Cache ORM object from DB and replaces the model's row
            # with it — the same pattern setData()'s quick-toggle columns
            # already rely on — which also preserves the current selection
            # (a plain beginResetModel()/endResetModel() resets it to row 0).
            self.refresh_cache_row(cache.gc_code)
            self.found_status_changed.emit(cache.gc_code)
            return

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as session:
            c = session.query(CacheModel).filter_by(gc_code=cache.gc_code).first()
            if c:
                c.found = False
                c.found_date = None
        self.refresh_cache_row(cache.gc_code)
        self.found_status_changed.emit(cache.gc_code)

    def _update_location(self, gc_code: str) -> None:
        """Open UpdateLocationDialog targeted at a single cache."""
        from opensak.gui.dialogs.update_location_dialog import UpdateLocationDialog
        dlg = UpdateLocationDialog(self, gc_codes=[gc_code])
        dlg.location_updated.connect(self.location_updated)
        dlg.exec()

    def selected_cache(self) -> Optional[Cache]:
        indexes = self.selectedIndexes()
        if indexes:
            return self._model.cache_at(indexes[0].row())
        return None

    def select_by_gc_code(self, gc_code: str) -> bool:
        """Vælg og scroll til rækken med det givne gc_code. Bruges når
        brugeren klikker på en pin på kortet, så listen synkroniseres.
        False if no row has that code."""
        for row in range(self._model.rowCount()):
            cache = self._model.cache_at(row)
            if cache and cache.gc_code == gc_code:
                index = self._model.index(row, 0)
                self.setCurrentIndex(index)
                self.scrollTo(index, self.ScrollHint.PositionAtCenter)
                return True
        return False

    def _reset_model_preserving_selection(self) -> None:
        """Kør beginResetModel()/endResetModel() uden at forstyrre brugerens
        aktuelle rækkevalg eller uventet trigge cache_selected.

        Issue #474: Qt sætter 'current index' til række 0 efter en
        model-reset (samme kvirk load_caches() allerede beskytter mod —
        se kommentaren der). For en enkelt-række-genindlæsning (fx efter
        at korrigerede koordinater er sat via context-menuen) må dette
        IKKE ændre hvilken cache der er valgt/vist i detaljepanelet —
        kun selve rækkens data skal opdateres.
        """
        current = self._model.cache_at(self.currentIndex().row())
        selected_gc = current.gc_code if current else None
        self.selectionModel().blockSignals(True)
        self._model.beginResetModel()
        self._model.endResetModel()
        if selected_gc:
            self.select_by_gc_code(selected_gc)
        else:
            self.setCurrentIndex(self._model.index(-1, -1))
        self.selectionModel().blockSignals(False)

    def refresh_cache_row(self, gc_code: str) -> None:
        """Genindlæs ét cache-objekt fra DB og opdatér rækken i modellen.

        Bruges fx efter at korrigerede koordinater er sat via kortets
        højreklik-menu, så CC-ikonet vises uden at brugeren skal klikke Refresh.
        """
        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        from sqlalchemy.orm import joinedload, selectinload

        with get_session() as session:
            fresh = session.query(CacheModel).options(
                joinedload(CacheModel.user_note),
                selectinload(CacheModel.waypoints),
                selectinload(CacheModel.attributes),
                selectinload(CacheModel.trackables),
            ).filter_by(gc_code=gc_code).first()
            if fresh is None:
                return

        caches = self._model._caches
        for i, c in enumerate(caches):
            if c.gc_code == gc_code:
                caches[i] = fresh
                break
        else:
            return  # cachen er ikke i den aktuelle visning — intet at opdatere
        # #1307: setting or clearing corrected coordinates moves the cache's
        # distance and bearing, so the Distance/Bearing cells follow at once.
        self._model.update_distance(fresh)

        if self._model.custom_names():
            self._model.reload_custom([gc_code])
        self._reset_model_preserving_selection()

    def refresh_custom(self, gc_code: str) -> None:
        """Show the custom values of *gc_code* again (#1241)."""
        if self._model.custom_names():
            self._model.reload_custom([gc_code])

    def refresh_visuals(self) -> None:
        """Re-paint all visible cells after UI size change (font-size, etc.)."""
        text_size = getattr(get_settings(), "text_size", TextSize.MEDIUM)
        sizes = TEXT_SIZE_MAP[text_size]
        if hasattr(self, "_size_bar_delegate"):
            self._size_bar_delegate.set_icon_size(sizes["icon"])
        # Issue #490: see _setup_ui() — keep the minimum pinned below our
        # smallest row_height so a platform-derived minimum can't clamp it.
        self.verticalHeader().setMinimumSectionSize(
            min(v["row_height"] for v in TEXT_SIZE_MAP.values())
        )
        self.verticalHeader().setDefaultSectionSize(sizes["row_height"])
        self._apply_header_height()
        self._model.refresh_visuals()
        # Issue #556: headerData()'s DecorationRole icons are now sized from
        # TEXT_SIZE_MAP too — tell the header its data changed so Qt
        # recomputes each icon-only column's sizeHint (and repaints) right
        # away, instead of only picking up the new size after a restart.
        last_col = self._model.columnCount() - 1
        if last_col >= 0:
            self._model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, last_col)

    def row_count(self) -> int:
        return self._model.rowCount()

    def get_all_caches(self) -> list[Cache]:
        """Returner alle caches i det aktive filter (som vist i tabellen)."""
        return [
            self._model.cache_at(i)
            for i in range(self._model.rowCount())
            if self._model.cache_at(i) is not None
        ]

    def get_flagged_caches(self) -> list[Cache]:
        """Returner alle flaggede caches i det aktive filter."""
        return [c for c in self.get_all_caches() if c.user_flag]
