# tests/unit-tests/test_cache_table.py — cache list model, delegates, view.

import sys
from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt, QModelIndex, QRect
from PySide6.QtGui import QPixmap, QPainter, QFont

from opensak.gui import cache_table as ct
from opensak.gui.cache_table import (
    CacheTableModel,
    CacheTableView,
    CacheTypeDelegate,
    CorrectedCoordsDelegate,
    SizeBarDelegate,
    GcCodeDelegate,
    _bearing_deg,
    _bearing_deg_batch,
    _bearing_compass,
    _gc_sort_key,
    _CacheTableHeaderView,
    get_column_defs,
)
from opensak.db.models import Cache, UserNote
from opensak.lang import AVAILABLE_LANGUAGES
from opensak.utils.types import CoordFormat, DateFormat, TextSize, TEXT_SIZE_MAP

ALL_COLUMNS = [
    "gc_code", "name", "cache_type", "difficulty", "terrain", "container",
    "country", "state", "county", "distance", "found", "placed_by",
    "hidden_date", "last_log", "log_count", "dnf", "premium_only", "archived",
    "corrected", "latitude", "longitude", "found_date", "dnf_date",
    "first_to_find", "favorite_points", "user_flag", "locked", "bearing", "user_sort",
    "user_data_1", "user_data_2", "user_data_3", "user_data_4",
    "trackables",
]


def _cache(**kw):
    c = Cache(gc_code=kw.pop("gc_code", "GC1"), name=kw.pop("name", "Name"))
    # Transient instances do not get DB-level defaults; set sane visible defaults.
    c.available = kw.pop("available", True)
    c.archived = kw.pop("archived", False)
    c.found = kw.pop("found", False)
    c.locked = kw.pop("locked", False)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def _note(lat=56.0, lon=13.0, corrected=True):
    return UserNote(corrected_lat=lat, corrected_lon=lon, is_corrected=corrected)


@pytest.fixture(autouse=True)
def fake_settings(monkeypatch, qapp):
    s = SimpleNamespace(
        home_lat=55.0, home_lon=12.0, use_miles=False,
        coord_format=CoordFormat.DMM, date_format=DateFormat.DMY,
        gc_username="", gc_finder_id="", map_provider="google", text_size=TextSize.MEDIUM,
        # #1307: saving corrected coordinates recalculates the distance.
        distance_method="haversine",
    )
    s.get_maps_url = lambda lat, lon: f"https://maps?{lat},{lon}"
    monkeypatch.setattr(ct, "get_settings", lambda: s)
    monkeypatch.setattr("opensak.gui.settings.get_settings", lambda: s)
    monkeypatch.setattr(ct, "get_cache_type_icon", lambda *a, **k: QPixmap(4, 4))
    return s


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(ct, "_get_active_columns", lambda: list(ALL_COLUMNS))
    return CacheTableModel()


# ── pure helpers ────────────────────────────────────────────────────────────────

class TestActiveColumns:
    def test_orphaned_saved_column_id_filtered_out(self, monkeypatch):
        # Issue #488: get_visible_columns() persists raw column IDs per
        # database in opensak.json. If a column is later removed from the
        # codebase (e.g. "favorite"), a stale ID could linger in an existing
        # user's settings file. _get_active_columns() must filter such IDs
        # out rather than render an orphaned, untranslated column.
        monkeypatch.setattr(
            "opensak.gui.dialogs.column_dialog.get_visible_columns",
            lambda: ["gc_code", "favorite", "name", "not_a_real_column"],
        )
        assert ct._get_active_columns() == ["gc_code", "name"]

    def test_known_saved_columns_all_kept(self, monkeypatch):
        monkeypatch.setattr(
            "opensak.gui.dialogs.column_dialog.get_visible_columns",
            lambda: ["gc_code", "name", "favorite_points"],
        )
        assert ct._get_active_columns() == ["gc_code", "name", "favorite_points"]


class TestHelpers:
    def test_bearing_deg_cardinal(self):
        # due north -> ~0, due east -> ~90
        assert _bearing_deg(0, 0, 1, 0) == pytest.approx(0, abs=1)
        assert _bearing_deg(0, 0, 0, 1) == pytest.approx(90, abs=1)

    def test_bearing_compass_format(self):
        out = _bearing_compass(0)
        assert "0°" in out

    def test_bearing_batch_numpy(self):
        out = _bearing_deg_batch(0, 0, [1, 0], [0, 1])
        assert len(out) == 2
        assert float(out[0]) == pytest.approx(0, abs=1)

    def test_bearing_batch_fallback_without_numpy(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "numpy", None)
        out = _bearing_deg_batch(0, 0, [1.0], [0.0])
        assert isinstance(out, list)
        assert out[0] == pytest.approx(0, abs=1)

    def test_gc_sort_key_pads(self):
        assert _gc_sort_key("GC1D") < _gc_sort_key("GC1DCA")
        assert _gc_sort_key("") == ""
        assert _gc_sort_key("ABC").startswith("GC")

    def test_container_text_physical_sizes(self):
        from opensak.gui.cache_table import _container_text
        assert _container_text("micro",      "Traditional Cache") == "Micro"
        assert _container_text("small",      None)                == "Small"
        assert _container_text("regular",    None)                == "Regular"
        assert _container_text("large",      None)                == "Large"
        assert _container_text("other",      None)                == "Other"
        assert _container_text("not chosen", None)                == "Not chosen"
        assert _container_text(None,         None)                == ""

    def test_container_text_non_physical_types(self):
        from opensak.gui.cache_table import _container_text
        assert _container_text("other", "Virtual Cache") == "Virtual"
        assert _container_text("other", "EarthCache")    == "Earth"
        assert _container_text("other", "Lab Cache")     == "Virtual"

    def test_type_text_passthrough(self):
        from opensak.gui.cache_table import _type_text
        assert _type_text("Traditional Cache") == "Traditional Cache"
        assert _type_text("Multi-cache")       == "Multi-cache"
        assert _type_text(None)                == ""

    def test_type_text_normalises_unknown(self):
        from opensak.gui.cache_table import _type_text
        assert _type_text("Unknown Cache") == "Mystery Cache"


# ── model basics ────────────────────────────────────────────────────────────────

class TestModelBasics:
    def test_dimensions(self, model):
        model.load([_cache(gc_code="GC1"), _cache(gc_code="GC2")])
        assert model.rowCount() == 2
        assert model.columnCount() == len(ALL_COLUMNS)

    def test_cache_at_bounds(self, model):
        model.load([_cache()])
        assert model.cache_at(0) is not None
        assert model.cache_at(5) is None

    def test_cache_type_default_width_is_not_too_narrow(self):
        # Issue #414: 28px truncated the "Type" header; default must be >= 40.
        from opensak.gui.cache_table import get_column_defs
        assert get_column_defs()["cache_type"][1] >= 40

    def test_header_display_and_alignment(self, model):
        name = model.headerData(1, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
        assert isinstance(name, str) and name
        align = model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.TextAlignmentRole)
        assert align == Qt.AlignmentFlag.AlignCenter
        assert model.headerData(0, Qt.Orientation.Vertical) is None

    def test_icon_only_headers_blank_text_with_icon_and_tooltip(self, model):
        # Issue #489: Found/Premium/Fav.points/Trackables (and the older
        # Corrected, #354) use icon-only headers — blank DisplayRole text,
        # a DecorationRole icon, and the full name moved to ToolTipRole so
        # the column stays identifiable.
        for col_id in ("found", "premium_only", "favorite_points", "trackables", "corrected"):
            section = ALL_COLUMNS.index(col_id)
            display = model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
            icon = model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.DecorationRole)
            tooltip = model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
            assert display == "", col_id
            assert icon is not None, col_id
            assert isinstance(tooltip, str) and tooltip, col_id

    def test_data_invalid_index(self, model):
        assert model.data(QModelIndex()) is None

    def test_reload_columns(self, model, monkeypatch):
        monkeypatch.setattr(ct, "_get_active_columns", lambda: ["gc_code"])
        model.reload_columns()
        assert model._columns == ["gc_code"]


# ── display values per column ───────────────────────────────────────────────────

class TestDisplayValues:
    def test_text_columns(self, model):
        c = _cache(gc_code="GC9", name="Hello", country="DK", state="Z",
                   county="Cty", placed_by="Owner")
        dv = model._display_value
        assert dv(c, "gc_code") == "GC9"
        assert dv(c, "name") == "Hello"
        assert dv(c, "country") == "DK"
        assert dv(c, "state") == "Z"
        assert dv(c, "county") == "Cty"
        assert dv(c, "placed_by") == "Owner"
        assert dv(c, "cache_type") == ""   # icon only
        assert dv(c, "container") == ""    # bar mode: delegate draws
        assert dv(c, "unknown_col") == ""

    def test_container_text_mode_display(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_container_display", lambda: "text")
        assert model._display_value(_cache(container="regular", cache_type="Traditional Cache"), "container") == "Regular"
        assert model._display_value(_cache(container="other",   cache_type="Virtual Cache"),     "container") == "Virtual"
        assert model._display_value(_cache(container="micro",   cache_type=None),                "container") == "Micro"

    def test_container_text_mode_suppresses_icon(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_container_display", lambda: "text")
        assert model._decoration_value(_cache(container="micro"), "container") is None

    def test_container_bar_mode_no_decoration_icon(self, model, monkeypatch):
        # Issue #416: in "bar" mode SizeBarDelegate paints the cell entirely;
        # returning a DecorationRole icon here caused it to show as an artifact
        # behind the first bar segment via super().paint().
        monkeypatch.setattr(ct, "get_container_display", lambda: "bar")
        assert model._decoration_value(_cache(container="micro"), "container") is None

    def test_type_icon_mode_no_text(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_type_display", lambda: "icon")
        assert model._display_value(_cache(cache_type="Traditional Cache"), "cache_type") == ""

    def test_type_text_mode_shows_text_no_icon(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_type_display", lambda: "text")
        assert model._display_value(_cache(cache_type="Traditional Cache"), "cache_type") == "Traditional Cache"
        assert model._display_value(_cache(cache_type="Unknown Cache"),     "cache_type") == "Mystery Cache"
        assert model._display_value(_cache(cache_type=None),                "cache_type") == ""
        assert model._decoration_value(_cache(cache_type="Traditional Cache"), "cache_type") is None

    def test_type_both_mode_shows_text_and_icon(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_type_display", lambda: "both")
        assert model._display_value(_cache(cache_type="Multi-cache"), "cache_type") == "Multi-cache"
        assert model._decoration_value(_cache(cache_type="Multi-cache"), "cache_type") is not None

    def test_difficulty_terrain(self, model):
        assert model._display_value(_cache(difficulty=2.5), "difficulty") == "2.5"
        assert model._display_value(_cache(difficulty=None), "difficulty") == "?"
        assert model._display_value(_cache(terrain=3.0), "terrain") == "3.0"
        assert model._display_value(_cache(terrain=None), "terrain") == "?"

    def test_distance_km_and_miles(self, model, fake_settings):
        c = _cache()
        c.id = 1
        model._distances = {1: 10.0}
        assert model._display_value(c, "distance") == "10.0 km"
        fake_settings.use_miles = True
        assert "mi" in model._display_value(c, "distance")
        assert model._display_value(_cache(), "distance") == "?"  # id not in dist

    def test_bearing(self, model, monkeypatch):
        monkeypatch.setattr(
            ct, "tr",
            lambda key, **kw: "N NE E SE S SW W NW" if key == "bearing_dirs" else key,
        )
        c = _cache()
        c.id = 2
        model._bearings = {2: 90.0}
        assert "°" in model._display_value(c, "bearing")
        assert model._display_value(_cache(), "bearing") == "?"

    def test_boolean_markers(self, model):
        # Issue #489: found/premium_only became icon-only (DecorationRole) —
        # DisplayRole is now always blank for these two, regardless of value.
        # Issue #509: user_flag joined them — the old "🚩" emoji got visually
        # distorted on found rows (whose FontRole is italicized).
        assert model._display_value(_cache(found=True), "found") == ""
        assert model._display_value(_cache(found=False), "found") == ""
        assert model._display_value(_cache(dnf=True), "dnf") == "DNF"
        assert model._display_value(_cache(premium_only=True), "premium_only") == ""
        assert model._display_value(_cache(archived=True), "archived") == "✓"
        assert model._display_value(_cache(first_to_find=True), "first_to_find") == "FTF"
        assert model._display_value(_cache(user_flag=True), "user_flag") == ""
        assert model._display_value(_cache(user_flag=False), "user_flag") == ""

    def test_boolean_marker_icons(self, model):
        # Issue #489: found/premium_only show a GSAK-style icon (via
        # DecorationRole) instead of the old plain-text markers, only when
        # the flag is set.
        assert model._decoration_value(_cache(found=True), "found") is not None
        assert model._decoration_value(_cache(found=False), "found") is None
        assert model._decoration_value(_cache(premium_only=True), "premium_only") is not None
        assert model._decoration_value(_cache(premium_only=False), "premium_only") is None

    def test_user_flag_icon_set_vs_placeholder(self, model):
        # Issue #509: user_flag now always shows an icon — the solid flag
        # when set, the faint placeholder when unset — never emoji text.
        set_icon = model._decoration_value(_cache(user_flag=True), "user_flag")
        unset_icon = model._decoration_value(_cache(user_flag=False), "user_flag")
        assert set_icon is not None
        assert unset_icon is not None
        assert set_icon.cacheKey() != unset_icon.cacheKey()

    def test_dates(self, model, fake_settings):
        d = datetime(2024, 3, 1)
        # DMY (default in fake_settings)
        assert model._display_value(_cache(hidden_date=d), "hidden_date") == "01.03.2024"
        assert model._display_value(_cache(last_log_date=d), "last_log") == "01.03.2024"
        assert model._display_value(_cache(found_date=d), "found_date") == "01.03.2024"
        assert model._display_value(_cache(dnf_date=d), "dnf_date") == "01.03.2024"
        assert model._display_value(_cache(), "hidden_date") == ""
        # MDY
        fake_settings.date_format = DateFormat.MDY
        assert model._display_value(_cache(hidden_date=d), "hidden_date") == "03/01/2024"
        # YMD
        fake_settings.date_format = DateFormat.YMD
        assert model._display_value(_cache(hidden_date=d), "hidden_date") == "2024-03-01"
        # LOCALE — verify non-empty and zero-padded (regression for issue #369)
        fake_settings.date_format = DateFormat.LOCALE
        result = model._display_value(_cache(hidden_date=d), "hidden_date")
        assert result
        # March 1 — both day and month are single digits; must appear with leading zero.
        assert "01" in result and "03" in result

    def test_counts_and_user_fields(self, model):
        assert model._display_value(_cache(log_count=7), "log_count") == "7"
        assert model._display_value(_cache(favorite_points=12), "favorite_points") == "12"
        assert model._display_value(_cache(user_sort=3), "user_sort") == "3"
        assert model._display_value(_cache(user_data_1="x"), "user_data_1") == "x"
        assert model._display_value(_cache(user_data_4="z"), "user_data_4") == "z"

    def test_trackables_count(self, model):
        # Issue #489/#491: blank when 0/None (most caches have none — a
        # column full of zeroes would be noise), count shown otherwise.
        assert model._display_value(_cache(trackable_count=3), "trackables") == "3"
        assert model._display_value(_cache(trackable_count=0), "trackables") == ""
        assert model._display_value(_cache(trackable_count=None), "trackables") == ""

    def test_corrected_marker(self, model):
        # Issue #354: "corrected" col is icon-only — _display_value always
        # returns "" and the marker is rendered via _decoration_value instead.
        plain = _cache()
        plain.user_note = None
        assert model._display_value(plain, "corrected") == ""
        assert model._decoration_value(plain, "corrected") is None

        corr = _cache()
        corr.user_note = _note()
        assert model._display_value(corr, "corrected") == ""
        assert model._decoration_value(corr, "corrected") is not None

    def test_lat_lon_uses_corrected(self, model):
        c = _cache(latitude=55.0, longitude=12.0)
        c.user_note = _note(56.0, 13.0)
        assert model._display_value(c, "latitude") != ""
        assert model._display_value(c, "longitude") != ""
        empty = _cache(latitude=None, longitude=None)
        empty.user_note = None
        assert model._display_value(empty, "latitude") == ""
        assert model._display_value(empty, "longitude") == ""


# ── data() roles ────────────────────────────────────────────────────────────────

class TestDataRoles:
    def test_display_role(self, model):
        model.load([_cache(gc_code="GCABC")])
        idx = model.index(0, 0)
        assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "GCABC"

    # Issue #733: names, codes and long free text are left-aligned; every
    # other column — numbers, dates, icons and short values — is centered
    # (#431, #603).
    _LEFT = {"name", "gc_code", "hints", "notes", "gc_note", "url", "guid",
             "user_data_1", "user_data_2", "user_data_3", "user_data_4"}

    @pytest.fixture
    def every_column(self, monkeypatch):
        from opensak.gui.dialogs.column_dialog import _ALL_COLUMNS_DEF
        cols = [c[0] for c in _ALL_COLUMNS_DEF]
        monkeypatch.setattr(ct, "_get_active_columns", lambda: list(cols))
        m = CacheTableModel()
        m.load([_cache()])
        return m, cols

    @staticmethod
    def _align(m, cols, col):
        return m.data(m.index(0, cols.index(col)), Qt.ItemDataRole.TextAlignmentRole)

    def test_alignment_role(self, every_column):
        m, cols = every_column
        for col in ("cache_type", "difficulty", "terrain", "distance", "found",
                    "container", "hidden_date", "last_log",
                    "found_date", "dnf_date", "placed_by",
                    "country", "state", "county",
                    # Issue #733: short values that were left-aligned.
                    "owner_name", "source", "symbol"):
            assert self._align(m, cols, col) == Qt.AlignmentFlag.AlignCenter, col
        for col in self._LEFT:
            assert self._align(m, cols, col) == (
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), col

    def test_every_column_is_centered_unless_free_text(self, every_column):
        m, cols = every_column
        assert self._LEFT <= set(cols)
        for col in cols:
            centered = self._align(m, cols, col) == Qt.AlignmentFlag.AlignCenter
            assert centered == (col not in self._LEFT), col

    def test_font_role_italic_when_found(self, model):
        model.load([_cache(found=True)])
        font = model.data(model.index(0, 0), Qt.ItemDataRole.FontRole)
        assert font is not None and font.italic()

    def test_font_role_uses_grid_pt(self, model, fake_settings):
        # FontRole always returns a font sized to the current text_size grid_pt.
        for size in TextSize:
            fake_settings.text_size = size
            model.load([_cache(found=False)])
            font = model.data(model.index(0, 0), Qt.ItemDataRole.FontRole)
            assert font is not None
            assert font.pointSize() == TEXT_SIZE_MAP[size]["grid"]

    def test_font_role_found_italic_keeps_grid_pt(self, model, fake_settings):
        # Found caches: italic AND correct point size.
        fake_settings.text_size = TextSize.LARGE
        model.load([_cache(found=True)])
        font = model.data(model.index(0, 0), Qt.ItemDataRole.FontRole)
        assert font is not None
        assert font.italic()
        assert font.pointSize() == TEXT_SIZE_MAP[TextSize.LARGE]["grid"]

    def test_font_role_bold_name_when_has_waypoints(self, model):
        # Name column must be bold when waypoint_count > 0.
        c = _cache(waypoint_count=2)
        model.load([c])
        name_col = ALL_COLUMNS.index("name")
        font = model.data(model.index(0, name_col), Qt.ItemDataRole.FontRole)
        assert font is not None and font.bold()

    def test_font_role_no_bold_name_without_waypoints(self, model):
        # Name column must not be bold when waypoint_count == 0.
        c = _cache(waypoint_count=0)
        model.load([c])
        name_col = ALL_COLUMNS.index("name")
        font = model.data(model.index(0, name_col), Qt.ItemDataRole.FontRole)
        assert font is not None and not font.bold()

    def test_font_role_other_col_not_bold_with_waypoints(self, model):
        # Non-name columns must not be bold even when waypoints exist.
        c = _cache(waypoint_count=3)
        model.load([c])
        gc_col = ALL_COLUMNS.index("gc_code")
        font = model.data(model.index(0, gc_col), Qt.ItemDataRole.FontRole)
        assert font is not None and not font.bold()

    def test_tooltip_cache_type(self, model):
        model.load([_cache(cache_type="Unknown Cache")])
        tip = model.data(model.index(0, ALL_COLUMNS.index("cache_type")),
                         Qt.ItemDataRole.ToolTipRole)
        assert "Mystery" in tip

    def test_tooltip_latlon(self, model):
        c = _cache(latitude=55.0, longitude=12.0)
        c.user_note = None
        model.load([c])
        tip = model.data(model.index(0, ALL_COLUMNS.index("latitude")),
                         Qt.ItemDataRole.ToolTipRole)
        assert tip  # original-coords tooltip

    def test_decoration_role_icons(self, model):
        model.load([_cache(cache_type="Traditional Cache", container="small")])
        type_idx = model.index(0, ALL_COLUMNS.index("cache_type"))
        cont_idx = model.index(0, ALL_COLUMNS.index("container"))
        assert model.data(type_idx, Qt.ItemDataRole.DecorationRole) is not None
        # Issue #416: container column has no DecorationRole icon; SizeBarDelegate
        # paints the cell entirely, so no icon should be returned here.
        assert model.data(cont_idx, Qt.ItemDataRole.DecorationRole) is None

    def test_flag_placeholder_icon_when_unset(self, model):
        # Issue #509: user_flag is now icon-only in both states — a faint
        # placeholder when unset, a solid flag when set (previously the set
        # state fell through to plain "🚩" DisplayRole text with no icon).
        model.load([_cache(user_flag=False), _cache(gc_code="GCB", user_flag=True)])
        unset_idx = model.index(0, ALL_COLUMNS.index("user_flag"))
        set_idx   = model.index(1, ALL_COLUMNS.index("user_flag"))
        assert model.data(unset_idx, Qt.ItemDataRole.DecorationRole) is not None
        assert model.data(set_idx,   Qt.ItemDataRole.DecorationRole) is not None
        assert model.data(set_idx, Qt.ItemDataRole.DisplayRole) == ""
        assert model.data(unset_idx, Qt.ItemDataRole.DisplayRole) == ""

    def test_lock_placeholder_icon_when_unset(self, model):
        # Issue #202: same placeholder pattern as user_flag.
        # Issue #509 (follow-up): locked is now icon-only in both states too —
        # a faint placeholder when unset, a solid padlock when set.
        model.load([_cache(locked=False), _cache(gc_code="GCB", locked=True)])
        unset_idx = model.index(0, ALL_COLUMNS.index("locked"))
        set_idx   = model.index(1, ALL_COLUMNS.index("locked"))
        assert model.data(unset_idx, Qt.ItemDataRole.DecorationRole) is not None
        assert model.data(set_idx,   Qt.ItemDataRole.DecorationRole) is not None
        assert model.data(set_idx, Qt.ItemDataRole.DisplayRole) == ""
        assert model.data(unset_idx, Qt.ItemDataRole.DisplayRole) == ""

    def test_lock_icon_set_vs_placeholder(self, model):
        # Issue #509 (follow-up): set and unset states must use distinct icons.
        set_icon = model._decoration_value(_cache(locked=True), "locked")
        unset_icon = model._decoration_value(_cache(locked=False), "locked")
        assert set_icon is not None
        assert unset_icon is not None
        assert set_icon.cacheKey() != unset_icon.cacheKey()

    def test_userrole_returns_cache_and_dict(self, model):
        model.load([_cache(container="Micro", cache_type="Virtual Cache")])
        idx = model.index(0, 0)
        assert isinstance(model.data(idx, Qt.ItemDataRole.UserRole), Cache)
        d = model.data(idx, Qt.ItemDataRole.UserRole + 10)
        assert d["size"] == "micro" and d["type"] == "virtual cache"

    def test_unhandled_role_none(self, model):
        model.load([_cache()])
        assert model.data(model.index(0, 0), Qt.ItemDataRole.WhatsThisRole) is None


# ── icon key mapping ────────────────────────────────────────────────────────────

class TestIconKeys:
    def test_type_icon_archived_disabled(self):
        # #594: the type is kept; the status only greys the icon.
        archived = _cache(cache_type="Multi-cache", archived=True)
        disabled = _cache(cache_type="Multi-cache", archived=False, available=False)
        assert CacheTableModel._type_icon_key(archived) == "multi"
        assert CacheTableModel._type_icon_key(disabled) == "multi"
        assert CacheTableModel._type_icon_status(archived) == "archived"
        assert CacheTableModel._type_icon_status(disabled) == "disabled"
        assert CacheTableModel._type_icon_status(_cache()) is None
        # Archived and disabled at once shows as archived.
        both = _cache(archived=True, available=False)
        assert CacheTableModel._type_icon_status(both) == "archived"

    def test_type_icon_mapping(self):
        assert CacheTableModel._type_icon_key(_cache(cache_type="Multi-cache")) == "multi"
        assert CacheTableModel._type_icon_key(_cache(cache_type="Weird Type")) == "unknown"

    def test_type_icon_custom_waypoint_types(self):
        # Custom waypoint types (CUSTOM_WP_TYPES) must each resolve to their
        # own icon key, not fall through to the generic "unknown" icon.
        expected = {
            "Parking Area":    "parking_area",
            "Trailhead":       "trailhead",
            "Stage":           "stage",
            "Final Location":  "final_location",
            "Reference Point": "reference_point",
            "Waypoint":        "waypoint",
            "Hotel/POI":       "hotel_poi",
            "Custom":          "custom_wp",
        }
        for cache_type, key in expected.items():
            assert CacheTableModel._type_icon_key(_cache(cache_type=cache_type)) == key


# ── effective coords ────────────────────────────────────────────────────────────

class TestEffectiveCoords:
    def test_returns_corrected(self):
        c = _cache(latitude=1.0, longitude=2.0)
        c.user_note = _note(9.0, 8.0)
        assert CacheTableModel._effective_coords(c) == (9.0, 8.0)

    def test_returns_original_when_not_corrected(self):
        c = _cache(latitude=1.0, longitude=2.0)
        c.user_note = None
        assert CacheTableModel._effective_coords(c) == (1.0, 2.0)


# ── sort ────────────────────────────────────────────────────────────────────────

class TestSort:
    def _loaded(self, model, caches):
        model.load(caches)
        return model

    def test_sort_out_of_range_noop(self, model):
        model.load([_cache()])
        model.sort(999)  # no crash

    def test_sort_by_name(self, model):
        m = self._loaded(model, [_cache(gc_code="A", name="Beta"), _cache(gc_code="B", name="alpha")])
        m.sort(ALL_COLUMNS.index("name"), Qt.SortOrder.AscendingOrder)
        assert m.cache_at(0).name == "alpha"

    def test_sort_by_difficulty_desc(self, model):
        m = self._loaded(model, [_cache(gc_code="A", difficulty=1.0), _cache(gc_code="B", difficulty=5.0)])
        m.sort(ALL_COLUMNS.index("difficulty"), Qt.SortOrder.DescendingOrder)
        assert m.cache_at(0).difficulty == 5.0

    def test_sort_by_gc_code(self, model):
        m = self._loaded(model, [_cache(gc_code="GC1DCA"), _cache(gc_code="GC1D")])
        m.sort(ALL_COLUMNS.index("gc_code"), Qt.SortOrder.AscendingOrder)
        assert m.cache_at(0).gc_code == "GC1D"

    def test_sort_distance_and_bearing(self, model):
        a, b = _cache(gc_code="A"), _cache(gc_code="B")
        a.id, b.id = 1, 2
        m = self._loaded(model, [a, b])
        m._distances = {1: 50.0, 2: 5.0}
        m._bearings = {1: 300.0, 2: 10.0}
        m.sort(ALL_COLUMNS.index("distance"), Qt.SortOrder.AscendingOrder)
        assert m.cache_at(0).gc_code == "B"
        m.sort(ALL_COLUMNS.index("bearing"), Qt.SortOrder.AscendingOrder)
        assert m.cache_at(0).gc_code == "B"

    def test_sort_various_columns_do_not_crash(self, model):
        d = datetime(2024, 1, 1)
        caches = [
            _cache(gc_code="A", terrain=2.0, found=True, log_count=3, favorite_points=1,
                   trackable_count=2,
                   user_sort=2, first_to_find=True, user_flag=True, container="micro",
                   hidden_date=d, last_log_date=d, found_date=d, dnf_date=d,
                   latitude=55.0, longitude=12.0, country="DK"),
            _cache(gc_code="B", country="ZZ"),
        ]
        caches[1].user_note = None
        caches[0].user_note = _note(1.0, 2.0)
        m = self._loaded(model, caches)
        for col in ("terrain", "found", "corrected", "log_count", "last_log",
                    "hidden_date", "found_date", "dnf_date", "first_to_find",
                    "user_flag", "user_sort", "favorite_points", "trackables", "container",
                    "latitude", "longitude", "country"):
            m.sort(ALL_COLUMNS.index(col), Qt.SortOrder.AscendingOrder)
            m.sort(ALL_COLUMNS.index(col), Qt.SortOrder.DescendingOrder)

    def test_sort_emits_signal(self, model):
        got = []
        model.sort_changed.connect(lambda c, a: got.append((c, a)))
        model.load([_cache()])
        model.sort(ALL_COLUMNS.index("name"), Qt.SortOrder.AscendingOrder)
        assert got and got[-1][0] == "name"

    def test_sort_none_vs_string_no_crash(self, model):
        # Regression: Optional[str] columns (country, state, etc.) caused
        # TypeError when some caches had None and others had a string value,
        # because the else branch returned int(0) for None and str for strings.
        caches = [
            _cache(gc_code="A", country="Denmark", state="Region H", placed_by="Alice"),
            _cache(gc_code="B"),  # country/state/placed_by all None
        ]
        model.load(caches)
        for col in ("country", "state", "county", "placed_by", "user_data_1"):
            model.sort(ALL_COLUMNS.index(col), Qt.SortOrder.AscendingOrder)
            model.sort(ALL_COLUMNS.index(col), Qt.SortOrder.DescendingOrder)


# ── flags / setData (needs DB) ──────────────────────────────────────────────────

class TestSetData:
    def test_flags_editable_columns(self, model):
        model.load([_cache()])
        uf = model.index(0, ALL_COLUMNS.index("user_flag"))
        assert model.flags(uf) & Qt.ItemFlag.ItemIsEditable
        lk = model.index(0, ALL_COLUMNS.index("locked"))
        assert model.flags(lk) & Qt.ItemFlag.ItemIsEditable
        nf = model.index(0, ALL_COLUMNS.index("name"))
        assert not (model.flags(nf) & Qt.ItemFlag.ItemIsEditable)

    def test_setdata_invalid_or_wrong_column(self, model):
        model.load([_cache()])
        assert model.setData(QModelIndex(), None) is False
        assert model.setData(model.index(0, ALL_COLUMNS.index("name")), None) is False

    def test_setdata_toggles_user_flag(self, model, db_session, make_cache):
        c = make_cache(gc_code="GCSET")
        db_session.add(c)
        db_session.commit()
        cache = _cache(gc_code="GCSET", user_flag=False)
        model.load([cache])
        fired = []
        model.flags_changed.connect(lambda: fired.append(True))
        ok = model.setData(model.index(0, ALL_COLUMNS.index("user_flag")), None)
        assert ok is True
        assert cache.user_flag is True
        assert fired == [True]

    def test_setdata_toggles_first_to_find(self, model, db_session, make_cache):
        c = make_cache(gc_code="GCFTF")
        db_session.add(c)
        db_session.commit()
        cache = _cache(gc_code="GCFTF", first_to_find=False)
        model.load([cache])
        ok = model.setData(model.index(0, ALL_COLUMNS.index("first_to_find")), None)
        assert ok is True
        assert cache.first_to_find is True

    def test_setdata_toggles_locked(self, model, db_session, make_cache):
        # Issue #202: click-to-toggle locked column, same pattern as user_flag
        # and first_to_find — persisted to DB and reflected on the transient
        # row used by the table.
        c = make_cache(gc_code="GCLOCK")
        db_session.add(c)
        db_session.commit()
        cache = _cache(gc_code="GCLOCK", locked=False)
        model.load([cache])
        ok = model.setData(model.index(0, ALL_COLUMNS.index("locked")), None)
        assert ok is True
        assert cache.locked is True
        # Toggling again unlocks it.
        ok2 = model.setData(model.index(0, ALL_COLUMNS.index("locked")), None)
        assert ok2 is True
        assert cache.locked is False


# ── delegates ───────────────────────────────────────────────────────────────────

class TestDelegates:
    def _paint(self, delegate, model, col, *, selected=False):
        # Paint column ``col`` of row 0 via a real QModelIndex.
        from PySide6.QtWidgets import QStyleOptionViewItem, QStyle
        from PySide6.QtCore import QRect
        idx = model.index(0, ALL_COLUMNS.index(col))
        pm = QPixmap(80, 24)
        painter = QPainter(pm)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, 80, 24)
        if selected:
            opt.state |= QStyle.StateFlag.State_Selected
        delegate.paint(painter, opt, idx)
        painter.end()

    def test_cache_type_delegate_paints_icon_mode(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_type_display", lambda: "icon")
        model.load([_cache(cache_type="Traditional Cache")])
        self._paint(CacheTypeDelegate(), model, "cache_type")
        self._paint(CacheTypeDelegate(), model, "cache_type", selected=True)

    def test_cache_type_delegate_falls_back_in_text_mode(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_type_display", lambda: "text")
        model.load([_cache(cache_type="Traditional Cache")])
        self._paint(CacheTypeDelegate(), model, "cache_type")

    def test_cache_type_delegate_falls_back_in_both_mode(self, model, monkeypatch):
        monkeypatch.setattr(ct, "get_type_display", lambda: "both")
        model.load([_cache(cache_type="Traditional Cache")])
        self._paint(CacheTypeDelegate(), model, "cache_type")

    def test_size_bar_delegate_paints_physical(self, model):
        model.load([_cache(container="small", cache_type="traditional cache")])
        d = SizeBarDelegate()
        self._paint(d, model, "container")
        self._paint(d, model, "container", selected=True)

    def test_size_bar_delegate_paints_letter(self, model):
        model.load([_cache(container="other", cache_type="virtual cache")])
        self._paint(SizeBarDelegate(), model, "container")

    def test_size_bar_delegate_paints_not_chosen(self, model):
        # Issue #328: "Not chosen" must render a "?" label, not blank
        model.load([_cache(container="Not chosen", cache_type="traditional cache")])
        d = SizeBarDelegate()
        assert d._SIZE_LABELS.get("not chosen") == "?"
        self._paint(d, model, "container")

    def test_size_bar_sizehint(self, model):
        from PySide6.QtWidgets import QStyleOptionViewItem
        model.load([_cache()])
        idx = model.index(0, ALL_COLUMNS.index("container"))
        sh = SizeBarDelegate().sizeHint(QStyleOptionViewItem(), idx)
        assert sh.height() >= 20

    def test_gc_code_delegate_colors(self, model, fake_settings):
        d = GcCodeDelegate()
        model.load([_cache(gc_code="GCARCH", archived=True)])
        self._paint(d, model, "gc_code")                       # archived bg
        model.load([_cache(gc_code="GCF", found=True, available=True, archived=False)])
        self._paint(d, model, "gc_code")                       # found green
        self._paint(d, model, "gc_code", selected=True)        # selected
        plain = _cache(gc_code="GCP", found=False, available=True, archived=False)
        plain.owner_name = None
        model.load([plain])
        self._paint(d, model, "gc_code")                       # default path

    def test_gc_code_delegate_disabled_text(self, model):
        c = _cache(gc_code="GCDIS", found=False, available=False, archived=False)
        c.owner_name = None
        model.load([c])
        self._paint(GcCodeDelegate(), model, "gc_code")

    def test_gc_code_delegate_placed_by_user(self, model, fake_settings):
        fake_settings.gc_username = "me"
        c = _cache(gc_code="GCMINE", found=False, available=True, archived=False)
        c.owner_name = "Me"
        model.load([c])
        self._paint(GcCodeDelegate(), model, "gc_code")

    def test_gc_code_delegate_owner_match_irregular_whitespace(self, model, fake_settings):
        """Issue #272: some GPX exports embed non-breaking spaces or doubled
        whitespace inside multi-word owner names. The owner match must still
        succeed once both sides are whitespace-normalized."""
        fake_settings.gc_username = "Cheminer  Will"      # double space, as typed in Settings
        c = _cache(gc_code="GCNBSP", found=False, available=True, archived=False)
        c.owner_name = "Cheminer\xa0Will"                  # non-breaking space, from GPX
        model.load([c])
        d = GcCodeDelegate()
        idx = model.index(0, ALL_COLUMNS.index("gc_code"))
        assert d._bg_color(idx) == GcCodeDelegate._COLOR_PLACED

    def test_gc_code_delegate_owner_match_gsak_stats_suffix(self, model, fake_settings):
        """Issue #272 (confirmed root cause, see Owned_Export.gpx): GSAK's
        statistics macro (e.g. FindStatGen) appends found/hide counts to the
        owner field on export, e.g. 'Cheminer Will (F=1361 H=54)'. This must
        still match the plain username configured in Settings."""
        fake_settings.gc_username = "Cheminer Will"
        c = _cache(gc_code="GCSTATS", found=False, available=True, archived=False)
        c.owner_name = "Cheminer Will (F=1361 H=54)"
        model.load([c])
        d = GcCodeDelegate()
        idx = model.index(0, ALL_COLUMNS.index("gc_code"))
        assert d._bg_color(idx) == GcCodeDelegate._COLOR_PLACED

    def test_gc_code_delegate_uses_owner_not_placed_by(self, model, fake_settings):
        """Issue #270: an adopted cache (owner differs from the original
        placer) must still be colored as 'owned' when owner_name matches —
        even though placed_by does not."""
        fake_settings.gc_username = "AdoptedOwner"
        c = _cache(gc_code="GCADOPT", found=False, available=True, archived=False)
        c.placed_by = "OriginalPlacer"
        c.owner_name = "AdoptedOwner"
        model.load([c])
        d = GcCodeDelegate()
        idx = model.index(0, ALL_COLUMNS.index("gc_code"))
        assert d._bg_color(idx) == GcCodeDelegate._COLOR_PLACED

    def test_gc_code_delegate_uses_font_role_for_colored_cells(self, model, fake_settings):
        """Issue #547: archived/placed/found GC codes were drawn with
        painter.drawText() using whatever font the painter already had,
        instead of the model's Qt.ItemDataRole.FontRole (where the "Large"
        text-size setting's point size comes from — see
        CacheTableModel.data()). Every other cell got the right size via
        the default QStyledItemDelegate.paint() path; only the coloured
        GC Code branch silently ignored the setting."""
        from PySide6.QtCore import Qt
        from opensak.utils.types import TextSize

        fake_settings.text_size = TextSize.LARGE
        c = _cache(gc_code="GCLARGE", found=True, available=True, archived=False)
        model.load([c])
        idx = model.index(0, ALL_COLUMNS.index("gc_code"))
        expected_font = idx.data(Qt.ItemDataRole.FontRole)

        from PySide6.QtWidgets import QStyleOptionViewItem, QStyle
        from PySide6.QtCore import QRect

        class _RecordingPainter(QPainter):
            """Records the font point size in effect at each drawText() call.

            A plain assertion on painter.font() *after* paint() returns
            wouldn't catch a regression here: paint() brackets everything in
            save()/restore(), which reverts the font back to whatever it was
            *before* paint() ran — regardless of what was actually used for
            drawText() internally. Recording at call-time sidesteps that.
            """
            def __init__(self, device):
                super().__init__(device)
                self.font_sizes_at_draw: list[int] = []

            def drawText(self, *args, **kwargs):
                self.font_sizes_at_draw.append(self.font().pointSize())
                return super().drawText(*args, **kwargs)

        pm = QPixmap(80, 24)
        painter = _RecordingPainter(pm)
        # Seed the painter with a deliberately wrong/default font, mirroring
        # what it would have going into paint() in the real table — the bug
        # was that this default leaked straight through to drawText().
        wrong_font = QFont()
        wrong_font.setPointSize(6)
        painter.setFont(wrong_font)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, 80, 24)

        GcCodeDelegate().paint(painter, opt, idx)
        painter.end()

        assert painter.font_sizes_at_draw == [TEXT_SIZE_MAP[TextSize.LARGE]["grid"]]

    def test_gc_code_bg_none_when_no_cache(self, model):
        d = GcCodeDelegate()

        class _Idx:
            def data(self, role):
                return None
        assert d._bg_color(_Idx()) is None

    def test_gc_code_text_for_bg_light(self):
        # Issue #366: light pastel bg → black text
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor as _QColor
        assert GcCodeDelegate._text_for_bg(GcCodeDelegate._COLOR_ARCHIVED) == \
            _QColor(Qt.GlobalColor.black)
        assert GcCodeDelegate._text_for_bg(GcCodeDelegate._COLOR_FOUND) == \
            _QColor(Qt.GlobalColor.black)

    def test_gc_code_text_for_bg_dark(self):
        # Issue #366: dark bg (hypothetical) → white text
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor as _QColor
        assert GcCodeDelegate._text_for_bg(_QColor("#1e1e1e")) == \
            _QColor(Qt.GlobalColor.white)

    def test_gc_code_paint_dark_mode_no_crash(self, model):
        # Issue #366: paint must succeed with a dark palette without crash
        from PySide6.QtWidgets import QStyleOptionViewItem
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QPalette, QColor as _QColor
        model.load([_cache(gc_code="GCARCH", archived=True)])
        idx = model.index(0, ALL_COLUMNS.index("gc_code"))
        pm = QPixmap(80, 24)
        painter = QPainter(pm)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, 80, 24)
        dark_palette = QPalette()
        dark_palette.setColor(QPalette.ColorRole.Window, _QColor("#1e1e1e"))
        opt.palette = dark_palette
        GcCodeDelegate().paint(painter, opt, idx)
        painter.end()

    def test_corrected_coords_delegate_centers_icon(self, model):
        # Feedback: the per-row warning-triangle icon in the "corrected"
        # column must be centered like the header icon, not left-aligned
        # (Qt's default delegate behaviour for a decoration-only cell).
        model.load([_cache(gc_code="GCFIX", user_note=_note())])
        self._paint(CorrectedCoordsDelegate(), model, "corrected")
        self._paint(CorrectedCoordsDelegate(), model, "corrected", selected=True)

    def test_corrected_coords_delegate_falls_back_when_no_icon(self, model):
        # No user_note / not corrected -> no decoration -> default paint path,
        # must not crash.
        model.load([_cache(gc_code="GCPLAIN")])
        self._paint(CorrectedCoordsDelegate(), model, "corrected")

    def test_icon_only_delegate_centers_found_and_premium_icons(self, model):
        # Issue #489: the same generic centering delegate is now reused for
        # found/premium_only's per-row GSAK-style icons, not just "corrected".
        model.load([_cache(gc_code="GCFIX2", found=True, premium_only=True)])
        self._paint(CorrectedCoordsDelegate(), model, "found")
        self._paint(CorrectedCoordsDelegate(), model, "premium_only")


class TestIconOnlyHeaderView:
    # Issue #489: Found/Premium/Fav.points/Trackables get the same
    # icon+sort-arrow centering treatment as "corrected" (#354) — verify the
    # data driving _CacheTableHeaderView.paintSection() directly rather than
    # rendering pixels, since the painting logic itself is shared/unchanged.

    def test_all_four_new_columns_are_icon_only(self):
        for col_id in ("found", "premium_only", "favorite_points", "trackables", "corrected"):
            assert col_id in _CacheTableHeaderView._ICON_ONLY_COLUMNS

    def test_each_icon_only_column_has_a_distinct_icon_getter(self):
        getters = _CacheTableHeaderView._HEADER_ICON_GETTERS
        for col_id in ("found", "premium_only", "favorite_points", "trackables", "corrected"):
            assert col_id in getters
        # Each column's getter must actually be a different function — a
        # copy-paste mistake mapping two columns to the same getter would
        # otherwise pass "has an icon" checks while showing the wrong icon.
        assert len(set(getters.values())) == len(getters)

    def test_header_view_paints_icon_only_sections_without_crashing(self, qtbot):
        # Smoke-test the real paintSection() path (not just the lookup
        # tables above) for every icon-only column, at a couple of widths.
        from PySide6.QtGui import QPixmap, QPainter
        from PySide6.QtCore import QRect

        columns = ["gc_code", "found", "premium_only", "favorite_points",
                   "trackables", "corrected", "name"]
        header = _CacheTableHeaderView(lambda: columns)
        canvas = QPixmap(400, 24)
        canvas.fill()
        painter = QPainter(canvas)
        for width in (20, 40, 80):
            for i, col_id in enumerate(columns):
                header.paintSection(painter, QRect(0, 0, width, 24), i)
        painter.end()

    # Issue #556: the icon-only column headers (Corrected/Found/Premium/
    # Fav. points/Trackables) were hardcoded to 14px regardless of the
    # user's Text Size setting, making them hard to read at Medium/Large —
    # feedback from Mike Wood. They now scale with the same "grid_icon"
    # sizes already used for the type icon in the grid rows.
    @pytest.mark.parametrize("text_size", [TextSize.SMALL, TextSize.MEDIUM, TextSize.LARGE])
    def test_header_data_icon_scales_with_text_size(self, model, fake_settings, text_size):
        fake_settings.text_size = text_size
        expected = TEXT_SIZE_MAP[text_size]["grid_icon"]
        for col_id in ("corrected", "found", "premium_only", "favorite_points", "trackables"):
            section = ALL_COLUMNS.index(col_id)
            icon = model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.DecorationRole)
            sizes = icon.availableSizes()
            assert sizes, f"{col_id} header icon has no rendered pixmap"
            assert sizes[0].width() == expected
            assert sizes[0].height() == expected

    def test_header_data_icon_grows_from_small_to_large(self, model, fake_settings):
        # Sanity-check the three levels are actually distinct, not just that
        # each matches TEXT_SIZE_MAP (which would also pass if the map itself
        # were flattened to one value by mistake).
        section = ALL_COLUMNS.index("corrected")
        got = []
        for text_size in (TextSize.SMALL, TextSize.MEDIUM, TextSize.LARGE):
            fake_settings.text_size = text_size
            icon = model.headerData(section, Qt.Orientation.Horizontal, Qt.ItemDataRole.DecorationRole)
            got.append(icon.availableSizes()[0].width())
        assert got[0] < got[1] < got[2]

    def test_paint_section_scales_icon_with_text_size(self, qtbot, fake_settings):
        # Smoke-test paintSection() itself (not just headerData()) at each
        # text size, since it independently reads get_settings().text_size
        # to size both the icon and the sort arrow.
        from PySide6.QtGui import QPixmap, QPainter
        from PySide6.QtCore import QRect

        columns = ["found", "premium_only", "favorite_points", "trackables", "corrected"]
        header = _CacheTableHeaderView(lambda: columns)
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)  # exercise the arrow path too
        canvas = QPixmap(400, 40)
        for text_size in (TextSize.SMALL, TextSize.MEDIUM, TextSize.LARGE):
            fake_settings.text_size = text_size
            canvas.fill()
            painter = QPainter(canvas)
            for i, col_id in enumerate(columns):
                header.paintSection(painter, QRect(0, 0, 80, 40), i)
            painter.end()

    def test_corrected_column_default_width_fits_large_icon_and_arrow(self):
        # Issue #556: bumped from 40 -> 48px so the Large text-size icon
        # (26px) plus the scaled sort arrow don't get clipped when the
        # "corrected" column is sorted at its default width.
        default_width = get_column_defs()["corrected"][1]
        icon_size = TEXT_SIZE_MAP[TextSize.LARGE]["grid_icon"]
        arrow_size = max(7, round(icon_size * 0.64))
        spacing = 3
        assert default_width >= icon_size + spacing + arrow_size


class TestRefreshVisualsUpdatesHeader:
    # Issue #556: refresh_visuals() must tell the header its DecorationRole
    # data changed, or the icon-only headers would keep their old size until
    # the app was restarted after the user changed the Text Size setting.
    def test_refresh_visuals_emits_header_data_changed(self, view, fake_settings):
        view.load_caches([_cache(gc_code="A")])
        received = []
        view._model.headerDataChanged.connect(
            lambda orientation, first, last: received.append((orientation, first, last))
        )
        fake_settings.text_size = TextSize.LARGE
        view.refresh_visuals()
        assert received, "refresh_visuals() did not emit headerDataChanged"
        orientation, first, last = received[-1]
        assert orientation == Qt.Orientation.Horizontal
        assert first == 0
        assert last == view._model.columnCount() - 1


# ── view ────────────────────────────────────────────────────────────────────────

@pytest.fixture
def view(monkeypatch, qtbot):
    monkeypatch.setattr(ct, "_get_active_columns", lambda: list(ALL_COLUMNS))
    monkeypatch.setattr(ct, "get_column_widths", lambda: {})
    monkeypatch.setattr(ct, "set_column_widths", lambda w: None)
    v = CacheTableView()
    qtbot.addWidget(v)
    return v


class TestView:
    def test_construction_sets_delegates(self, view):
        # container + gc_code + cache_type columns get custom delegates
        assert isinstance(view.itemDelegateForColumn(ALL_COLUMNS.index("container")),
                          SizeBarDelegate)
        assert isinstance(view.itemDelegateForColumn(ALL_COLUMNS.index("gc_code")),
                          GcCodeDelegate)
        assert isinstance(view.itemDelegateForColumn(ALL_COLUMNS.index("cache_type")),
                          CacheTypeDelegate)
        assert isinstance(view.itemDelegateForColumn(ALL_COLUMNS.index("corrected")),
                          CorrectedCoordsDelegate)
        # Issue #489: found/premium_only reuse the same centering delegate.
        assert isinstance(view.itemDelegateForColumn(ALL_COLUMNS.index("found")),
                          CorrectedCoordsDelegate)
        assert isinstance(view.itemDelegateForColumn(ALL_COLUMNS.index("premium_only")),
                          CorrectedCoordsDelegate)

    def test_header_sections_remain_clickable_for_sorting(self, view):
        # Regression test: installing a custom QHeaderView (for centering the
        # "corrected" column's icon + sort arrow) resets sectionsClickable to
        # False, because a freshly constructed QHeaderView defaults to False
        # while QTableView's own auto-created header starts out True.
        # setSortingEnabled(True) does NOT set this on its own, so clicking a
        # column header silently stopped sorting until this was set explicitly.
        assert view.horizontalHeader().sectionsClickable() is True
        assert view.isSortingEnabled() is True

    def test_load_and_counts(self, view):
        view.load_caches([_cache(gc_code="A"), _cache(gc_code="B", user_flag=True)])
        assert view.row_count() == 2
        assert len(view.get_all_caches()) == 2
        assert len(view.get_flagged_caches()) == 1

    def test_select_by_gc_code_emits(self, view):
        view.load_caches([_cache(gc_code="A"), _cache(gc_code="B")])
        got = []
        view.cache_selected.connect(lambda c: got.append(c.gc_code))
        view.select_by_gc_code("B")
        assert view.selected_cache().gc_code == "B"
        assert got and got[-1] == "B"

    def test_select_by_gc_code_missing(self, view):
        view.load_caches([_cache(gc_code="A")])
        view.select_by_gc_code("ZZZ")  # no crash, no selection change

    def test_selected_cache_none_when_empty(self, view):
        view.load_caches([])
        assert view.selected_cache() is None

    def test_reload_columns(self, view, monkeypatch):
        monkeypatch.setattr(ct, "_get_active_columns", lambda: ["gc_code", "name"])
        view.reload_columns()
        assert view._model.columnCount() == 2

    def test_apply_sort_and_model_sort_changed(self, view):
        view.load_caches([_cache(gc_code="B", name="b"), _cache(gc_code="A", name="a")])
        fired = []
        view.sort_changed.connect(lambda c, a: fired.append((c, a)))
        view.apply_sort("name", True)
        assert view._last_sort_col_id == "name"
        assert view._last_sort_asc is True
        # apply_sort blocks signals, so a user sort exercises the relay
        view._model.sort(ALL_COLUMNS.index("gc_code"), Qt.SortOrder.AscendingOrder)
        assert fired and fired[-1][0] == "gc_code"

    def test_apply_sort_unknown_column_noop(self, view):
        view.load_caches([_cache()])
        view.apply_sort("does_not_exist", True)  # no crash

    def test_column_move_keeps_selection_and_sort(self, view, monkeypatch):
        cols = list(ALL_COLUMNS)
        monkeypatch.setattr(ct, "_get_active_columns", lambda: list(cols))
        monkeypatch.setattr("opensak.gui.dialogs.column_dialog.set_visible_columns",
                            lambda order: cols.__setitem__(slice(None), order))
        view.load_caches([_cache(gc_code="A", difficulty=3.0),
                          _cache(gc_code="B", difficulty=1.0),
                          _cache(gc_code="C", difficulty=2.0)])
        view.apply_sort("difficulty", False)
        view.select_by_gc_code("C")
        fired = []
        view.cache_selected.connect(lambda c: fired.append(c.gc_code))
        header = view.horizontalHeader()
        header.moveSection(header.visualIndex(ALL_COLUMNS.index("terrain")), 0)
        assert view._model._columns[0] == "terrain"
        assert view.selected_cache().gc_code == "C"
        assert fired == []
        assert view._model._columns[header.sortIndicatorSection()] == "difficulty"

    def test_double_click_corrected_opens_editor(self, view, monkeypatch):
        view.load_caches([_cache(gc_code="A")])
        called = []
        monkeypatch.setattr(view, "_edit_corrected", lambda c: called.append(c.gc_code))
        opened = []
        monkeypatch.setattr(ct.webbrowser, "open", lambda url: opened.append(url))
        idx = view._model.index(0, ALL_COLUMNS.index("corrected"))
        view._on_double_clicked(idx)
        assert called == ["A"]
        assert opened == []  # corrected column keeps its own behaviour, not the browser

    def test_double_click_other_column_opens_browser(self, view, monkeypatch):
        # Issue #471: double-clicking anywhere on a cache row (except the
        # corrected/flag columns) opens the cache on geocaching.com.
        view.load_caches([_cache(gc_code="A")])
        edit_called = []
        monkeypatch.setattr(view, "_edit_corrected", lambda c: edit_called.append(c))
        opened = []
        monkeypatch.setattr(ct.webbrowser, "open", lambda url: opened.append(url))
        view._on_double_clicked(view._model.index(0, ALL_COLUMNS.index("name")))
        assert edit_called == []
        assert opened == ["https://coord.info/A"]

    def test_double_click_flag_column_does_not_open_browser(self, view, monkeypatch):
        # Flag/first-to-find/locked columns already toggle on a single
        # click (mousePressEvent) — a double-click there must not also pop
        # a browser window open, which would be surprising.
        view.load_caches([_cache(gc_code="A")])
        opened = []
        monkeypatch.setattr(ct.webbrowser, "open", lambda url: opened.append(url))
        for col_id in ("user_flag", "first_to_find", "locked"):
            view._on_double_clicked(view._model.index(0, ALL_COLUMNS.index(col_id)))
        assert opened == []

    def test_double_click_invalid_index_noop(self, view, monkeypatch):
        opened = []
        monkeypatch.setattr(ct.webbrowser, "open", lambda url: opened.append(url))
        view._on_double_clicked(view._model.index(-1, -1))  # must not raise
        assert opened == []

    def test_copy_to_clipboard(self, view):
        view._copy_to_clipboard("hello")
        from PySide6.QtWidgets import QApplication
        assert QApplication.clipboard().text() == "hello"

    def test_column_resized_persists(self, view, monkeypatch):
        saved = {}
        monkeypatch.setattr(ct, "get_column_widths", lambda: dict(saved))
        monkeypatch.setattr(ct, "set_column_widths", lambda w: saved.update(w))
        view._applying_widths = False
        view._on_column_resized(0, 50, 123)
        assert saved.get("gc_code") == 123

    def test_column_resized_ignored_while_applying(self, view, monkeypatch):
        called = []
        monkeypatch.setattr(ct, "set_column_widths", lambda w: called.append(w))
        view._applying_widths = True
        view._on_column_resized(0, 50, 99)
        assert called == []

    # ── DB-backed operations ─────────────────────────────────────────────────

    def test_toggle_found_unmark_is_simple_toggle(self, view, db_session, make_cache):
        # Marking as NOT found stays a plain, dialog-free toggle (issue
        # #649 only changes the found=True direction).
        db_session.add(make_cache(gc_code="GCTF", found=True))
        db_session.commit()
        cache = _cache(gc_code="GCTF", found=True)
        view.load_caches([cache])
        view._toggle_found(cache, False)
        # The passed-in `cache` object is no longer mutated directly (it
        # may be a read-only LightweightCache in production) — the row is
        # refreshed from DB via refresh_cache_row() instead.
        assert view._model.cache_at(0).found is False

    def test_toggle_found_unmark_clears_found_date(self, view, db_session, make_cache):
        # Issue #649 follow-up (reported live): unmarking left found_date
        # behind — dangling state where a "not found" cache still showed
        # a found date. GSAK links the two the same way OpenSAK now does.
        from datetime import datetime
        db_session.add(make_cache(
            gc_code="GCTFD", found=True, found_date=datetime(2026, 1, 1),
        ))
        db_session.commit()
        cache = _cache(gc_code="GCTFD", found=True)
        view.load_caches([cache])
        view._toggle_found(cache, False)

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCTFD").first()
            assert c.found is False
            assert c.found_date is None

    def test_toggle_found_unmark_preserves_log_history(self, view, db_session, make_cache):
        # Clearing found_date on unmark must not touch existing Log rows —
        # deleting log history is a bigger, separate decision this quick
        # toggle deliberately doesn't make.
        from datetime import datetime
        from opensak.db.models import Log
        cache_obj = make_cache(gc_code="GCTFH", found=True, found_date=datetime(2026, 1, 1))
        db_session.add(cache_obj)
        db_session.flush()
        db_session.add(Log(
            cache_id=cache_obj.id, log_type="Found it", log_date=datetime(2026, 1, 1),
            finder="SomeUser", text="",
        ))
        db_session.commit()

        cache = _cache(gc_code="GCTFH", found=True)
        view.load_caches([cache])
        view._toggle_found(cache, False)

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCTFH").first()
            assert len(list(c.logs)) == 1  # untouched

    def test_toggle_found_mark_opens_dialog_and_creates_log(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        # Issue #649: marking as found must open MarkFoundDialog, and on
        # accept create a matching Log row (not just flip cache.found).
        from datetime import date as date_cls
        fake_settings.gc_username = "TestFinder"

        db_session.add(make_cache(gc_code="GCTF2", found=False))
        db_session.commit()
        cache = _cache(gc_code="GCTF2", found=False)
        view.load_caches([cache])

        class _FakeDialog:
            def __init__(self, *a, **k):
                pass
            def exec(self):
                return True
            def get_date(self):
                return date_cls(2026, 6, 15)

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )

        emitted = []
        view.found_status_changed.connect(lambda gc: emitted.append(gc))

        view._toggle_found(cache, True)

        # The passed-in `cache` object is no longer mutated directly (it
        # may be a read-only LightweightCache in production) — the row is
        # refreshed from DB via refresh_cache_row() instead.
        assert view._model.cache_at(0).found is True
        assert emitted == ["GCTF2"]

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCTF2").first()
            assert c.found is True
            assert c.found_date.date() == date_cls(2026, 6, 15)
            assert c.found_log_count == 1
            logs = list(c.logs)
            assert len(logs) == 1
            assert logs[0].log_type == "Found it"
            assert logs[0].finder == "TestFinder"
            assert logs[0].log_date.date() == date_cls(2026, 6, 15)

    def test_toggle_found_mark_uses_attended_for_event_type(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        from datetime import date as date_cls
        fake_settings.gc_username = "TestFinder"

        db_session.add(make_cache(
            gc_code="GCEV001", found=False, cache_type="Mega-Event Cache",
        ))
        db_session.commit()
        cache = _cache(gc_code="GCEV001", found=False, cache_type="Mega-Event Cache")
        view.load_caches([cache])

        class _FakeDialog:
            def __init__(self, *a, **k):
                pass
            def exec(self):
                return True
            def get_date(self):
                return date_cls(2026, 6, 15)

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )

        view._toggle_found(cache, True)

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCEV001").first()
            assert list(c.logs)[0].log_type == "Attended"

    def test_toggle_found_mark_cancelled_dialog_does_nothing(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        fake_settings.gc_username = "TestFinder"

        db_session.add(make_cache(gc_code="GCTF3", found=False))
        db_session.commit()
        cache = _cache(gc_code="GCTF3", found=False)
        view.load_caches([cache])

        class _FakeDialog:
            def __init__(self, *a, **k):
                pass
            def exec(self):
                return False  # user cancelled
            def get_date(self):
                return None

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )

        emitted = []
        view.found_status_changed.connect(lambda gc: emitted.append(gc))

        view._toggle_found(cache, True)

        assert cache.found is False  # unchanged
        assert emitted == []

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCTF3").first()
            assert c.found is False
            assert list(c.logs) == []

    def test_toggle_found_mark_without_username_warns_and_aborts(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        # Issue #649: finder = configured GC username — if it's not set,
        # there's nothing usable to put on the log, so this must warn and
        # abort rather than create a log with a blank finder.
        fake_settings.gc_username = ""

        db_session.add(make_cache(gc_code="GCTF4", found=False))
        db_session.commit()
        cache = _cache(gc_code="GCTF4", found=False)
        view.load_caches([cache])

        warned = []
        monkeypatch.setattr(
            "PySide6.QtWidgets.QMessageBox.warning",
            lambda *a, **k: warned.append(a),
        )
        dialog_opened = []
        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog",
            lambda *a, **k: dialog_opened.append(True),
        )

        view._toggle_found(cache, True)

        assert cache.found is False
        assert len(warned) == 1
        assert dialog_opened == []  # dialog never even opened

    def test_toggle_found_edit_date_updates_existing_log_not_duplicate(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        # Issue #649 follow-up (reported live): once a found date was set
        # there was no way to change it — re-running "Mark as Found" (now
        # "Edit found date…" when already found) must update the existing
        # own found-type log's date in place, not add a second log or
        # double-count found_log_count.
        from datetime import date as date_cls
        fake_settings.gc_username = "TestFinder"

        db_session.add(make_cache(gc_code="GCED001", found=False))
        db_session.commit()
        cache = _cache(gc_code="GCED001", found=False)
        view.load_caches([cache])

        dates_offered = []

        class _FakeDialog:
            def __init__(self, gc_code, name, current_date=None, parent=None):
                dates_offered.append(current_date)
            def exec(self):
                return True
            def get_date(self):
                return date_cls(2026, 6, 15) if len(dates_offered) == 1 else date_cls(2026, 7, 20)

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )

        # First mark — no existing date, dialog should be offered None.
        view._toggle_found(cache, True)
        assert dates_offered[-1] is None

        # Edit — cache is now found, dialog should be pre-offered the
        # existing found_date (2026-06-15).
        found_cache = view._model.cache_at(0)
        view._toggle_found(found_cache, True)
        assert dates_offered[-1] == date_cls(2026, 6, 15)

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCED001").first()
            assert c.found_date.date() == date_cls(2026, 7, 20)
            assert c.found_log_count == 1  # not 2 — same log updated in place
            logs = list(c.logs)
            assert len(logs) == 1
            assert logs[0].log_date.date() == date_cls(2026, 7, 20)

    def test_toggle_found_mark_refreshes_log_summaries(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        # Issue #1421 (3): Mark as Found added the log but left the cached
        # summaries (Last 4 Logs, log count, last log date) as they were.
        from datetime import date as date_cls
        from opensak.db.models import Log
        fake_settings.gc_username = "TestFinder"

        c0 = make_cache(gc_code="GCLAB1", found=False)
        db_session.add(c0)
        db_session.flush()
        db_session.add(Log(cache_id=c0.id, log_type="Found it",
                           log_date=datetime(2026, 5, 1, 19, 0), finder="Other",
                           text="", logged_by_owner=False))
        c0.log_count = 1
        c0.last_log_date = datetime(2026, 5, 1, 19, 0)
        c0.last_four_logs = "2026-05-01T19:00:00\tFound it\tOther"
        db_session.commit()
        cache = _cache(gc_code="GCLAB1", found=False)
        view.load_caches([cache])

        class _FakeDialog:
            def __init__(self, *a, **k):
                pass
            def exec(self):
                return True
            def get_date(self):
                return date_cls(2026, 6, 15)

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )
        view._toggle_found(cache, True)

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCLAB1").first()
            assert c.log_count == 2
            assert c.last_log_date.date() == date_cls(2026, 6, 15)
            assert c.last_found_date.date() == date_cls(2026, 6, 15)
            assert c.found_log_count == 1
            assert c.last_four_logs.splitlines() == [
                "2026-06-15T00:00:00\tFound it\tTestFinder",
                "2026-05-01T19:00:00\tFound it\tOther",
            ]
        # The table row shows the new summary at once.
        assert view._model.cache_at(0).last_four_logs.startswith(
            "2026-06-15T00:00:00\tFound it\tTestFinder")

    def test_toggle_found_edit_to_earlier_date_lowers_last_found_date(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        # Issue #1421: last_found_date used to only ever move forward, so
        # moving a find to an earlier day left the old date behind.
        from datetime import date as date_cls
        fake_settings.gc_username = "TestFinder"

        db_session.add(make_cache(gc_code="GCLAB2", found=False))
        db_session.commit()
        cache = _cache(gc_code="GCLAB2", found=False)
        view.load_caches([cache])

        picks = [date_cls(2026, 7, 20), date_cls(2026, 7, 19)]

        class _FakeDialog:
            def __init__(self, *a, **k):
                pass
            def exec(self):
                return True
            def get_date(self):
                return picks.pop(0)

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )
        view._toggle_found(cache, True)
        view._toggle_found(view._model.cache_at(0), True)

        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel
        with get_session() as s:
            c = s.query(CacheModel).filter_by(gc_code="GCLAB2").first()
            assert c.found_date.date() == date_cls(2026, 7, 19)
            assert c.last_found_date.date() == date_cls(2026, 7, 19)
            assert c.log_count == 1
            assert c.found_log_count == 1
            assert c.last_four_logs == "2026-07-19T00:00:00\tFound it\tTestFinder"

    def test_toggle_found_mark_with_lightweight_cache_does_not_crash(
        self, view, db_session, make_cache, monkeypatch, fake_settings,
    ):
        # Regression test: reported live by Allan. The table's model can
        # hold LightweightCache rows (the #627 fast query path, now
        # unconditional) instead of full Cache ORM objects. LightweightCache
        # is read-only for `found` and raises AttributeError on assignment —
        # _toggle_found() must never attempt `cache.found = ...` directly on
        # whatever object it's handed, only on a freshly re-fetched real
        # Cache (via refresh_cache_row()).
        from datetime import date as date_cls
        from opensak.filters.engine import apply_filters_lightweight, FilterSet
        fake_settings.gc_username = "TestFinder"

        db_session.add(make_cache(gc_code="GCLW001", found=False))
        db_session.commit()

        lightweight_cache = apply_filters_lightweight(db_session, FilterSet())[0]
        from opensak.filters.engine import LightweightCache
        assert isinstance(lightweight_cache, LightweightCache)  # sanity check

        view.load_caches([lightweight_cache])

        class _FakeDialog:
            def __init__(self, *a, **k):
                pass
            def exec(self):
                return True
            def get_date(self):
                return date_cls(2026, 6, 15)

        monkeypatch.setattr(
            "opensak.gui.dialogs.mark_found_dialog.MarkFoundDialog", _FakeDialog,
        )

        # Must not raise AttributeError: LightweightCache is read-only for 'found'.
        view._toggle_found(lightweight_cache, True)

        assert view._model.cache_at(0).found is True

    def test_save_and_clear_corrected(self, view, db_session, make_cache):
        db_session.add(make_cache(gc_code="GCCC"))
        db_session.commit()
        cache = _cache(gc_code="GCCC", latitude=55.0, longitude=12.0)
        view.load_caches([cache])
        # mainwindow refreshes the row from this signal (see _on_corrected_coords_changed)
        view.corrected_coords_changed.connect(view.refresh_cache_row)
        view._save_corrected(cache, 56.0, 13.0)
        refreshed = view._model.cache_at(0)
        assert refreshed.user_note is not None
        assert refreshed.user_note.is_corrected is True
        view._clear_corrected(refreshed)
        assert view._model.cache_at(0).user_note.is_corrected is False

    def test_save_corrected_missing_cache_noop(self, view, db_session):
        cache = _cache(gc_code="GCNONE")
        view.load_caches([cache])
        view._save_corrected(cache, 1.0, 2.0)  # not in DB -> early return, no crash

    def test_save_corrected_emits_signal_for_map_refresh(self, view, db_session, make_cache):
        # Issue #474: the context menu path didn't tell mainwindow to refresh
        # the map (unlike the "Add corrected coordinates..." button in the
        # cache detail panel, which already emitted a signal). Without this,
        # the map pin only updated after a manual Refresh.
        db_session.add(make_cache(gc_code="GCCC"))
        db_session.commit()
        cache = _cache(gc_code="GCCC", latitude=55.0, longitude=12.0)
        view.load_caches([cache])
        received = []
        view.corrected_coords_changed.connect(received.append)
        view._save_corrected(cache, 56.0, 13.0)
        assert received == ["GCCC"]

    def test_save_corrected_missing_cache_does_not_emit_signal(self, view, db_session):
        # The early-return path (cache not found in DB) must not falsely
        # signal a successful change.
        cache = _cache(gc_code="GCNONE")
        view.load_caches([cache])
        received = []
        view.corrected_coords_changed.connect(received.append)
        view._save_corrected(cache, 1.0, 2.0)
        assert received == []

    def test_save_corrected_on_other_row_preserves_current_selection(
        self, view, db_session, make_cache
    ):
        # Issue #474: correcting coordinates via the context menu on a row
        # OTHER than the currently selected one must not shift the
        # selection/detail-panel focus to a different (wrong) cache. Qt
        # jumps "current index" to row 0 after beginResetModel()/
        # endResetModel() (see load_caches()'s comment on the same quirk) —
        # _save_corrected()/refresh_cache_row() must guard against this,
        # the same way load_caches() already does.
        db_session.add(make_cache(gc_code="GCA"))
        db_session.add(make_cache(gc_code="GCB"))
        db_session.commit()
        cache_a = _cache(gc_code="GCA", latitude=55.0, longitude=12.0)
        cache_b = _cache(gc_code="GCB", latitude=56.0, longitude=13.0)
        view.load_caches([cache_a, cache_b])
        view.corrected_coords_changed.connect(view.refresh_cache_row)

        # Simulate the user having GCA selected (shown in the detail panel).
        # Use select_by_gc_code rather than assuming insertion order == row
        # order: setSortingEnabled(True) means Qt may already have
        # re-sorted the rows via the (default) header sort indicator.
        view.select_by_gc_code("GCA")
        assert view._model.cache_at(view.currentIndex().row()).gc_code == "GCA"

        selected_events = []
        view.cache_selected.connect(selected_events.append)

        # Correct coordinates on GCB (row 1) via the context-menu path —
        # GCA remains the selected/focused row throughout.
        view._save_corrected(cache_b, 60.0, 20.0)

        assert selected_events == [], (
            "correcting a non-selected row must not emit cache_selected "
            "for another cache"
        )
        assert view._model.cache_at(view.currentIndex().row()).gc_code == "GCA", (
            "selection/focus must stay on GCA, not jump to row 0 or GCB"
        )

    # ── dialog openers (dialogs faked) ───────────────────────────────────────

    def test_edit_corrected_saves_on_accept(self, view, monkeypatch):
        cache = _cache(gc_code="A", latitude=55.0, longitude=12.0)
        cache.user_note = None

        class FakeDlg:
            def __init__(self, **kw):
                pass
            def exec(self):
                return 1
            def get_coords(self):
                return 56.0, 13.0
        monkeypatch.setattr(
            "opensak.gui.dialogs.corrected_coords_dialog.CorrectedCoordsDialog", FakeDlg
        )
        saved = []
        monkeypatch.setattr(view, "_save_corrected", lambda c, la, lo: saved.append((la, lo)))
        view._edit_corrected(cache)
        assert saved == [(56.0, 13.0)]

    def test_edit_corrected_cancelled(self, view, monkeypatch):
        cache = _cache(gc_code="A", latitude=55.0, longitude=12.0)
        cache.user_note = None

        class FakeDlg:
            def __init__(self, **kw):
                pass
            def exec(self):
                return 0
            def get_coords(self):
                raise AssertionError("should not be called")
        monkeypatch.setattr(
            "opensak.gui.dialogs.corrected_coords_dialog.CorrectedCoordsDialog", FakeDlg
        )
        saved = []
        monkeypatch.setattr(view, "_save_corrected", lambda *a: saved.append(a))
        view._edit_corrected(cache)
        assert saved == []

    def test_open_converter(self, view, monkeypatch):
        opened = []

        class FakeDlg:
            def __init__(self, *a, **k):
                opened.append(a)
            def exec(self):
                return 0
        monkeypatch.setattr(
            "opensak.gui.dialogs.coord_converter_dialog.CoordConverterDialog", FakeDlg
        )
        view._open_converter(55.0, 12.0)
        assert opened

    def test_update_location(self, view, monkeypatch):
        class FakeDlg:
            def __init__(self, *a, **k):
                self.location_updated = SimpleNamespace(connect=lambda *x: None)
            def exec(self):
                return 0
        monkeypatch.setattr(
            "opensak.gui.dialogs.update_location_dialog.UpdateLocationDialog", FakeDlg
        )
        view._update_location("GC123")  # no crash

    # ── context menu ─────────────────────────────────────────────────────────

    def test_context_menu_builds(self, view, qtbot, monkeypatch):
        # Neutralise the blocking exec via a QMenu subclass.
        class _Menu(ct.QMenu):
            def exec(self, *a, **k):
                return None
        monkeypatch.setattr(ct, "QMenu", _Menu)
        monkeypatch.setattr(ct.webbrowser, "open", lambda *a, **k: None)
        from opensak.utils import flags
        monkeypatch.setattr(flags, "reverse_geocoding", True, raising=False)

        c = _cache(gc_code="GCMENU", latitude=55.0, longitude=12.0)
        c.user_note = _note()  # corrected -> edit/clear branch
        view.load_caches([c])
        view.show()
        qtbot.addWidget(view)
        pos = view.visualRect(view._model.index(0, 0)).center()
        view._show_context_menu(pos)  # builds full menu, exec is a no-op

    def test_context_menu_set_as_center_emits_signal(self, view, qtbot, monkeypatch):
        # Issue #511: right-clicking a cache and choosing "Sæt som
        # centerpunkt" must emit center_point_requested with that cache —
        # mainwindow does the actual recalculation/persistence.
        built_menus = []

        class _Menu(ct.QMenu):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                built_menus.append(self)
            def exec(self, *a, **k):
                return None
        monkeypatch.setattr(ct, "QMenu", _Menu)
        monkeypatch.setattr(ct.webbrowser, "open", lambda *a, **k: None)

        c = _cache(gc_code="GCCENTER", latitude=55.0, longitude=12.0)
        view.load_caches([c])
        view.show()
        qtbot.addWidget(view)
        pos = view.visualRect(view._model.index(0, 0)).center()
        view._show_context_menu(pos)

        from opensak.lang import tr
        menu = built_menus[-1]
        action = next(a for a in menu.actions() if a.text() == tr("ctx_set_as_center"))
        with qtbot.waitSignal(view.center_point_requested, timeout=1000) as blocker:
            action.trigger()
        assert blocker.args[0].gc_code == "GCCENTER"

    def _maps_actions(self, view, qtbot, monkeypatch, cache):
        """Build the context menu for *cache* and return {text: url opened}
        for its "Open in <map>" actions. Real English strings are loaded so
        the provider name in the menu text is actually checked."""
        import opensak.lang as lang
        from opensak.lang.en import STRINGS
        monkeypatch.setattr(lang, "_translations", STRINGS)
        from opensak.lang import tr
        map_texts = {
            tr(key, map_name=name)
            for key in ("ctx_open_maps", "ctx_open_maps_original")
            for name in ("Google Maps", "OpenStreetMap")
        }
        built_menus = []

        class _Menu(ct.QMenu):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                built_menus.append(self)
            def exec(self, *a, **k):
                return None
        monkeypatch.setattr(ct, "QMenu", _Menu)
        opened: list[str] = []
        monkeypatch.setattr(ct.webbrowser, "open", lambda url, *a, **k: opened.append(url))

        view.load_caches([cache])
        view.show()
        qtbot.addWidget(view)
        pos = view.visualRect(view._model.index(0, 0)).center()
        view._show_context_menu(pos)

        result = {}
        for action in built_menus[-1].actions():
            if action.text() in map_texts:
                opened.clear()
                action.trigger()
                result[action.text()] = opened[0]
        return result

    def test_context_menu_maps_uses_corrected_coords(self, view, qtbot, monkeypatch):
        # Issue #951: "Open in <map>" must open the corrected coordinates when
        # set — like the lat/lon columns, the map and GPS export — and the
        # original coordinates get their own entry.
        from opensak.lang import tr
        c = _cache(gc_code="GCCORR", latitude=55.0, longitude=12.0)
        c.user_note = _note(56.0, 13.0)
        actions = self._maps_actions(view, qtbot, monkeypatch, c)
        assert actions == {
            tr("ctx_open_maps", map_name="Google Maps"): "https://maps?56.0,13.0",
            tr("ctx_open_maps_original", map_name="Google Maps"): "https://maps?55.0,12.0",
        }

    @pytest.mark.parametrize("note", [None, "not_corrected"])
    def test_context_menu_maps_uses_original_coords_without_correction(
        self, view, qtbot, monkeypatch, note,
    ):
        # Issue #951: without (active) corrected coordinates there is a single
        # map entry, opening the original coordinates.
        from opensak.lang import tr
        c = _cache(gc_code="GCORIG", latitude=55.0, longitude=12.0)
        c.user_note = _note(56.0, 13.0, corrected=False) if note else None
        actions = self._maps_actions(view, qtbot, monkeypatch, c)
        assert actions == {
            tr("ctx_open_maps", map_name="Google Maps"): "https://maps?55.0,12.0",
        }

    def test_context_menu_maps_names_osm_provider(
        self, view, qtbot, monkeypatch, fake_settings,
    ):
        from opensak.lang import tr
        fake_settings.map_provider = "osm"
        c = _cache(gc_code="GCOSM", latitude=55.0, longitude=12.0)
        c.user_note = _note(56.0, 13.0)
        actions = self._maps_actions(view, qtbot, monkeypatch, c)
        assert set(actions) == {
            tr("ctx_open_maps", map_name="OpenStreetMap"),
            tr("ctx_open_maps_original", map_name="OpenStreetMap"),
        }

    def _coord_actions(self, view, qtbot, monkeypatch, cache):
        """Build the context menu for *cache*, trigger its copy-coordinates
        and coordinate-converter actions, and return {key: what it did}."""
        import opensak.lang as lang
        from opensak.lang.en import STRINGS
        monkeypatch.setattr(lang, "_translations", STRINGS)
        from opensak.lang import tr
        keys = {tr(k): k for k in (
            "ctx_copy_coords", "ctx_copy_coords_original", "ctx_coord_converter")}
        built_menus = []

        class _Menu(ct.QMenu):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                built_menus.append(self)
            def exec(self, *a, **k):
                return None
        monkeypatch.setattr(ct, "QMenu", _Menu)
        monkeypatch.setattr(ct, "format_coords", lambda lat, lon, fmt: f"{lat},{lon}")
        done: list = []
        monkeypatch.setattr(view, "_copy_to_clipboard", lambda text: done.append(text))
        monkeypatch.setattr(view, "_open_converter",
                            lambda lat, lon: done.append((lat, lon)))

        view.load_caches([cache])
        view.show()
        qtbot.addWidget(view)
        pos = view.visualRect(view._model.index(0, 0)).center()
        view._show_context_menu(pos)

        result = {}
        for action in built_menus[-1].actions():
            if action.text() in keys:
                done.clear()
                action.trigger()
                result[keys[action.text()]] = done[0]
        return result

    def test_copy_and_converter_use_corrected_coords(self, view, qtbot, monkeypatch):
        # Issue #1003: like "Open in <map>" (#951), copying and the converter
        # use the corrected coordinates, and the original ones can be copied
        # from their own entry.
        c = _cache(gc_code="GCCORR", latitude=55.0, longitude=12.0)
        c.user_note = _note(56.0, 13.0)
        assert self._coord_actions(view, qtbot, monkeypatch, c) == {
            "ctx_copy_coords": "56.0,13.0",
            "ctx_copy_coords_original": "55.0,12.0",
            "ctx_coord_converter": (56.0, 13.0),
        }

    @pytest.mark.parametrize("note", [None, "not_corrected"])
    def test_copy_and_converter_use_original_coords_without_correction(
        self, view, qtbot, monkeypatch, note,
    ):
        c = _cache(gc_code="GCORIG", latitude=55.0, longitude=12.0)
        c.user_note = _note(56.0, 13.0, corrected=False) if note else None
        assert self._coord_actions(view, qtbot, monkeypatch, c) == {
            "ctx_copy_coords": "55.0,12.0",
            "ctx_coord_converter": (55.0, 12.0),
        }

    def test_context_menu_delete_emits_right_clicked_cache(
        self, view, qtbot, monkeypatch,
    ):
        # Issue #693: "Delete cache…" deletes the cache under the mouse. A
        # right-click doesn't change the selection, so with A selected and B
        # right-clicked, B must be the one sent.
        import opensak.lang as lang
        from opensak.lang.en import STRINGS
        monkeypatch.setattr(lang, "_translations", STRINGS)
        from opensak.lang import tr
        built_menus = []

        class _Menu(ct.QMenu):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                built_menus.append(self)
            def exec(self, *a, **k):
                return None
        monkeypatch.setattr(ct, "QMenu", _Menu)

        a = _cache(gc_code="GCAAAAA", name="A")
        b = _cache(gc_code="GCBBBBB", name="B")
        view.load_caches([a, b])
        view.show()
        qtbot.addWidget(view)
        row_of = {view._model.cache_at(r).gc_code: r for r in range(2)}
        view.selectRow(row_of["GCAAAAA"])

        pos = view.visualRect(view._model.index(row_of["GCBBBBB"], 0)).center()
        view._show_context_menu(pos)
        act = next(x for x in built_menus[-1].actions()
                   if x.text() == tr("ctx_delete_cache"))
        with qtbot.waitSignal(view.delete_requested, timeout=1000) as blocker:
            act.trigger()
        assert blocker.args[0].gc_code == "GCBBBBB"
        assert view.selected_cache().gc_code == "GCAAAAA"

    def test_context_menu_no_cache_noop(self, view):
        view.load_caches([])
        from PySide6.QtCore import QPoint
        view._show_context_menu(QPoint(0, 0))  # indexAt -> invalid -> early return

    @pytest.mark.parametrize("corrected", [False, True])
    def test_context_menu_has_no_icon_gutter(
        self, view, qtbot, monkeypatch, corrected,
    ):
        # Issue #1410: the menu entries carry their emoji in the label text.
        # A single QIcon makes Qt reserve an icon gutter for the whole menu,
        # which indented every other entry — so no action may have an icon.
        built_menus = []

        class _Menu(ct.QMenu):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                built_menus.append(self)
            def exec(self, *a, **k):
                return None
        monkeypatch.setattr(ct, "QMenu", _Menu)

        c = _cache(gc_code="GCICON", latitude=55.0, longitude=12.0)
        c.user_note = _note() if corrected else None
        view.load_caches([c])
        view.show()
        qtbot.addWidget(view)
        pos = view.visualRect(view._model.index(0, 0)).center()
        view._show_context_menu(pos)

        with_icon = [a.text() for a in built_menus[-1].actions()
                     if not a.icon().isNull()]
        assert with_icon == []

    @pytest.mark.parametrize("lang_code", sorted(AVAILABLE_LANGUAGES))
    @pytest.mark.parametrize("key", ["ctx_add_corrected", "ctx_edit_corrected"])
    def test_corrected_menu_labels_carry_warning_emoji(self, lang_code, key):
        # Issue #1410: with the QIcon gone, the warning triangle lives in the
        # label like the other entries' emoji — in every language.
        import importlib
        strings = importlib.import_module(f"opensak.lang.{lang_code}").STRINGS
        assert strings[key].startswith("⚠️  ")

    def test_refresh_visuals_updates_row_height(self, view, fake_settings):
        # refresh_visuals must sync row height with the current text_size setting.
        for size in TextSize:
            fake_settings.text_size = size
            view.refresh_visuals()
            assert view.verticalHeader().defaultSectionSize() == TEXT_SIZE_MAP[size]["row_height"]

    def test_minimum_section_size_pinned_below_smallest_row_height(self, view, fake_settings):
        # Issue #490: Qt derives QHeaderView's minimumSectionSize from the
        # header font's metrics, which varies by platform/font/DPI (seen
        # clamping SMALL's 20px row_height up to 22px on some machines,
        # silently defeating the setting). This must stay pinned at/below
        # our smallest configured row_height regardless of platform, so
        # setDefaultSectionSize() is never silently overridden.
        smallest = min(v["row_height"] for v in TEXT_SIZE_MAP.values())
        assert view.verticalHeader().minimumSectionSize() <= smallest
        view.refresh_visuals()
        assert view.verticalHeader().minimumSectionSize() <= smallest

    # Issue #557: at TextSize.LARGE, the icon-only column headers (Corrected/
    # Found/Premium/Fav. points/Trackables) were visibly clipped — Qt does
    # not grow a QHeaderView's own height just because headerData() returns
    # a bigger DecorationRole icon, so the header stayed at its old fixed
    # height while the icon inside it grew past it. Separately, the cell-
    # level icons for Corrected/Found/Premium (in the grid, not the header)
    # were hardcoded to 16px and never followed the Text Size setting at
    # all — at TextSize.SMALL that made them visibly *bigger* than the
    # (correctly scaled) 14px header icon above them. Reported by Mike Wood.
    def test_header_height_grows_with_text_size_and_matches_helper(self, view, fake_settings):
        for size in TextSize:
            fake_settings.text_size = size
            view.refresh_visuals()
            assert view.horizontalHeader().height() == ct._header_height_for(size)

    def test_header_height_never_shrinks_below_the_icon_it_contains(self, view, fake_settings):
        for size in TextSize:
            fake_settings.text_size = size
            view.refresh_visuals()
            icon_size = TEXT_SIZE_MAP[size]["grid_icon"]
            assert view.horizontalHeader().height() >= icon_size

    def test_small_header_height_unchanged_from_pre_557_default(self, view, fake_settings):
        # SMALL's icon size (14px) was already the flat size used everywhere
        # before #556/#557 — SMALL users should see no header-height change.
        fake_settings.text_size = TextSize.SMALL
        view.refresh_visuals()
        assert view.horizontalHeader().height() == 20

    def test_cell_icons_for_corrected_found_premium_scale_with_text_size(self, view, fake_settings):
        c = _cache(gc_code="GCFIX", found=True, premium_only=True)
        c.user_note = _note()  # is_corrected=True by default
        view.load_caches([c])
        cols = {col: ALL_COLUMNS.index(col) for col in ("corrected", "found", "premium_only")}
        for size in TextSize:
            fake_settings.text_size = size
            view.refresh_visuals()
            expected = TEXT_SIZE_MAP[size]["grid_icon"]
            for col, col_i in cols.items():
                idx = view._model.index(0, col_i)
                icon = view._model.data(idx, Qt.ItemDataRole.DecorationRole)
                assert icon is not None, f"{col} should have an icon for this cache"
                got = icon.availableSizes()[0].width()
                assert got == expected, f"{col} cell icon is {got}px, expected {expected}px at {size}"

    def test_cell_and_header_icons_match_at_every_text_size(self, view, fake_settings):
        # The concrete symptom reported: at SMALL, the header icon (now
        # correctly scaled down) looked smaller than the still-fixed-16px
        # cell icon in the grid below it. Header and cell icon for the same
        # column must always agree.
        c = _cache(gc_code="GCFIX2", found=True, premium_only=True)
        c.user_note = _note()
        view.load_caches([c])
        for size in TextSize:
            fake_settings.text_size = size
            view.refresh_visuals()
            for col in ("found", "premium_only", "corrected"):
                col_i = ALL_COLUMNS.index(col)
                header_icon = view._model.headerData(
                    col_i, Qt.Orientation.Horizontal, Qt.ItemDataRole.DecorationRole
                )
                cell_icon = view._model.data(
                    view._model.index(0, col_i), Qt.ItemDataRole.DecorationRole
                )
                assert header_icon.availableSizes()[0].width() == cell_icon.availableSizes()[0].width()



# ── Issue #1000: compact "L4" display of the last four logs ──────────────────

class TestLastFourLogsCompact:
    def test_wide_column_draws_a_row_of_four(self, qapp):
        rects = ct.LastFourLogsDelegate().square_rects(QRect(0, 0, 70, 22))
        assert len(rects) == 4
        assert len({r.y() for r in rects}) == 1
        assert [r.x() for r in rects] == sorted(r.x() for r in rects)

    def test_narrow_column_draws_a_2x2_stack_in_gsak_order(self, qapp):
        cell = QRect(10, 100, 30, 22)
        tl, tr_, bl, br = ct.LastFourLogsDelegate().square_rects(cell)
        # 1st top left, 2nd top right, 3rd bottom left, 4th bottom right.
        assert tl.y() == tr_.y() < bl.y() == br.y()
        assert tl.x() == bl.x() < tr_.x() == br.x()
        for r in (tl, tr_, bl, br):
            assert r.width() == r.height() >= 3
            assert cell.contains(r)

    def test_grid_threshold(self, qapp):
        d = ct.LastFourLogsDelegate()
        below = d.square_rects(QRect(0, 0, d._GRID_BELOW - 1, 22))
        at = d.square_rects(QRect(0, 0, d._GRID_BELOW, 22))
        assert below[0].y() != below[2].y()     # stacked
        assert len({r.y() for r in at}) == 1    # in a row

    def _with_last_four_logs(self, monkeypatch, qtbot):
        import opensak.lang as lang
        from opensak.lang.en import STRINGS
        monkeypatch.setattr(lang, "_translations", STRINGS)
        monkeypatch.setattr(ct, "_get_active_columns",
                            lambda: ["gc_code", "name", "last_four_logs"])
        monkeypatch.setattr(ct, "get_column_widths", lambda: {})
        monkeypatch.setattr(ct, "set_column_widths", lambda w: None)
        v = CacheTableView()
        qtbot.addWidget(v)
        return v

    def _header(self, view, role=Qt.ItemDataRole.DisplayRole):
        return view._model.headerData(2, Qt.Orientation.Horizontal, role)

    def test_header_is_short_when_the_title_does_not_fit(
        self, monkeypatch, qtbot, fake_settings,
    ):
        view = self._with_last_four_logs(monkeypatch, qtbot)
        view.setColumnWidth(2, 40)
        assert self._header(view) == "L4"
        view.setColumnWidth(2, 400)
        assert self._header(view) == "Last four logs"

    def test_header_at_the_default_width(self, monkeypatch, qtbot, fake_settings):
        # The default width (70 px) is too narrow for "Last four logs", and
        # no resize signal comes when a width doesn't change.
        view = self._with_last_four_logs(monkeypatch, qtbot)
        assert view.columnWidth(2) == ct.get_column_defs()["last_four_logs"][1]
        assert self._header(view) == "L4"

    def test_header_tooltip_is_always_the_full_title(
        self, monkeypatch, qtbot, fake_settings,
    ):
        view = self._with_last_four_logs(monkeypatch, qtbot)
        view.setColumnWidth(2, 40)
        assert self._header(view, Qt.ItemDataRole.ToolTipRole) == "Last four logs"

    def test_header_follows_widths_applied_from_a_view(
        self, monkeypatch, qtbot, fake_settings,
    ):
        # Widths applied while _applying_widths is set (column views,
        # start-up) must switch the header too.
        view = self._with_last_four_logs(monkeypatch, qtbot)
        monkeypatch.setattr(ct, "get_column_widths", lambda: {"last_four_logs": 30})
        view._apply_column_widths()
        assert self._header(view) == "L4"

    def test_set_short_header_signals_only_on_change(self, monkeypatch, qtbot):
        monkeypatch.setattr(ct, "_get_active_columns",
                            lambda: ["gc_code", "last_four_logs"])
        model = CacheTableModel()
        with qtbot.waitSignal(model.headerDataChanged, timeout=500):
            model.set_short_header("last_four_logs", True)
        with qtbot.assertNotEmitted(model.headerDataChanged):
            model.set_short_header("last_four_logs", True)


# ── Issue #1004: short "Last GPX" header ─────────────────────────────────────

class TestLastGpxShortHeader:
    @pytest.fixture
    def gpx_view(self, monkeypatch, qtbot, fake_settings):
        import opensak.lang as lang
        from opensak.lang.en import STRINGS
        monkeypatch.setattr(lang, "_translations", STRINGS)
        monkeypatch.setattr(ct, "_get_active_columns",
                            lambda: ["gc_code", "last_gpx_update"])
        monkeypatch.setattr(ct, "get_column_widths", lambda: {})
        monkeypatch.setattr(ct, "set_column_widths", lambda w: None)
        v = CacheTableView()
        qtbot.addWidget(v)
        return v

    def _header(self, view, role=Qt.ItemDataRole.DisplayRole):
        return view._model.headerData(1, Qt.Orientation.Horizontal, role)

    def test_short_when_narrow_full_when_wide(self, gpx_view):
        gpx_view.setColumnWidth(1, 60)
        assert self._header(gpx_view) == "Last GPX"
        gpx_view.setColumnWidth(1, 400)
        assert self._header(gpx_view) == "Last GPX update"

    def test_tooltip_is_always_the_full_title(self, gpx_view):
        gpx_view.setColumnWidth(1, 60)
        assert self._header(gpx_view, Qt.ItemDataRole.ToolTipRole) == "Last GPX update"


# ── Auto-fit column widths (Ctrl+Alt+W) ──────────────────────────────────────

class TestAutofitColumns:
    @pytest.fixture
    def fit_view(self, monkeypatch, qtbot, fake_settings):
        import opensak.lang as lang
        from opensak.lang.en import STRINGS
        monkeypatch.setattr(lang, "_translations", STRINGS)
        monkeypatch.setattr(ct, "_get_active_columns",
                            lambda: ["gc_code", "name", "last_four_logs"])
        monkeypatch.setattr(ct, "get_column_widths", lambda: {})
        saved: list[dict[str, int]] = []
        monkeypatch.setattr(ct, "set_column_widths", lambda w: saved.append(dict(w)))
        v = CacheTableView()
        qtbot.addWidget(v)
        v.saved = saved
        return v

    def test_columns_grow_to_fit_their_contents(self, fit_view):
        fit_view.load_caches([_cache(gc_code="GC1", name="A rather long cache name")])
        fit_view.setColumnWidth(1, 20)
        fit_view.saved.clear()
        fit_view.autofit_columns()
        assert fit_view.columnWidth(1) > 20
        # Saved once, with every column, not once per resized column.
        assert len(fit_view.saved) == 1
        assert set(fit_view.saved[0]) == {"gc_code", "name", "last_four_logs"}
        assert fit_view.saved[0]["name"] == fit_view.columnWidth(1)

    def test_width_is_capped(self, fit_view):
        fit_view.load_caches([_cache(gc_code="GC1", name="x" * 500)])
        fit_view.autofit_columns()
        assert fit_view.columnWidth(1) == ct._AUTOFIT_MAX_WIDTH

    def test_hidden_columns_are_left_alone(self, fit_view):
        fit_view.load_caches([_cache(gc_code="GC1", name="A rather long cache name")])
        fit_view.setColumnWidth(1, 20)
        fit_view.setColumnHidden(1, True)
        fit_view.saved.clear()
        fit_view.autofit_columns()
        assert "name" not in fit_view.saved[0]

    def test_short_header_column_can_shrink_below_its_title(self, fit_view):
        # #1000: the data decides the width, not the full "Last four logs".
        fit_view.load_caches([_cache(gc_code="GC1")])
        fit_view.setColumnWidth(2, 300)
        fit_view.autofit_columns()
        assert fit_view.columnWidth(2) < 300
        assert fit_view._model.headerData(
            2, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) == "L4"
