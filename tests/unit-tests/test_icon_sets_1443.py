"""
tests/unit-tests/test_icon_sets_1443.py — issue #1443.

Two icon sets for cache type icons: "official" (Geocaching.com's own icons,
used with permission — the default) and "classic" (OpenSAK's own icons,
which the user can replace from the custom icons folder, #519).
"""

from __future__ import annotations

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtGui import QColor, QImage

from opensak.gui import icon_provider as ip
from opensak.gui.settings import (
    ICON_SET_CLASSIC,
    ICON_SET_OFFICIAL,
    ICON_SETS,
    default_icon_set,
    get_settings,
)


@pytest.fixture(autouse=True)
def _app(qapp):
    yield


@pytest.fixture()
def icons_dir(tmp_path, monkeypatch):
    """An empty custom icons folder (#519) in place of the real one."""
    d = tmp_path / "icons"
    (d / "cache_types").mkdir(parents=True)
    (d / "cache_found").mkdir(parents=True)
    monkeypatch.setattr("opensak.config.get_icons_dir", lambda: d)
    ip.reload_icons()
    return d


def _use(icon_set: str) -> None:
    get_settings().icon_set = icon_set
    ip.reload_icons()


def _official_svg(filename: str) -> str:
    return (ip._OFFICIAL_CACHE_TYPES_DIR / f"{filename}.svg").read_text(encoding="utf-8")


def _classic_svg(key: str) -> str:
    return (ip._CACHE_TYPES_DIR / f"{ip._TYPE_FILE_MAP[key]}.svg").read_text(encoding="utf-8")


# ── The setting ───────────────────────────────────────────────────────────────

class TestSetting:
    def test_default_is_official(self, icons_dir):
        assert get_settings().icon_set == ICON_SET_OFFICIAL
        assert ip.active_icon_set() == ICON_SET_OFFICIAL

    def test_existing_custom_type_icons_keep_classic(self, icons_dir):
        # A user who already replaced cache type icons (#519) must not lose
        # them silently when the official set becomes the default.
        (icons_dir / "cache_types" / "traditional_cache.svg").write_text("<svg/>")
        assert default_icon_set(icons_dir) == ICON_SET_CLASSIC
        assert get_settings().icon_set == ICON_SET_CLASSIC
        assert ip.active_icon_set() == ICON_SET_CLASSIC

    def test_custom_smiley_alone_does_not_force_classic(self, icons_dir):
        # The smiley is OpenSAK's own and still shows with the official set.
        (icons_dir / "cache_found" / "found_cache_smiley_gold.svg").write_text("<svg/>")
        assert default_icon_set(icons_dir) == ICON_SET_OFFICIAL

    def test_unknown_folder_means_official(self):
        assert default_icon_set(None) == ICON_SET_OFFICIAL

    def test_stored_choice_wins_over_default(self, icons_dir):
        (icons_dir / "cache_types" / "traditional_cache.svg").write_text("<svg/>")
        get_settings().icon_set = ICON_SET_OFFICIAL
        assert get_settings().icon_set == ICON_SET_OFFICIAL

    def test_round_trip(self, icons_dir):
        for value in ICON_SETS:
            get_settings().icon_set = value
            assert get_settings().icon_set == value

    def test_unknown_value_is_not_stored(self, icons_dir):
        get_settings().icon_set = "custom"  # not offered yet
        assert get_settings().icon_set == ICON_SET_OFFICIAL

    def test_active_set_is_cached_until_reload(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert ip.active_icon_set() == ICON_SET_OFFICIAL
        get_settings().icon_set = ICON_SET_CLASSIC
        assert ip.active_icon_set() == ICON_SET_OFFICIAL
        ip.reload_icons()
        assert ip.active_icon_set() == ICON_SET_CLASSIC


# ── Which file each set uses ─────────────────────────────────────────────────

class TestOfficialMapping:
    def test_every_official_file_is_mapped_once(self):
        files = sorted(p.stem for p in ip._OFFICIAL_CACHE_TYPES_DIR.glob("*.svg"))
        mapped = sorted(ip._OFFICIAL_TYPE_FILE_MAP.values())
        assert mapped == files  # all 20, none twice, none missing

    def test_every_mapped_key_is_a_known_type(self):
        for key in ip._OFFICIAL_TYPE_FILE_MAP:
            assert key in ip._TYPE_FILE_MAP

    @pytest.mark.parametrize("raw, filename", [
        ("Traditional Cache", "cache_icon_type_traditional"),
        ("Unknown Cache", "cache_icon_type_mystery"),
        ("Earthcache", "cache_icon_type_earth"),
        ("Lab Cache", "Adventure_Lab_App_Icon_24x"),
        ("Lost and Found Event Caches", "cache_icon_type_laf10"),
        ("GPS Adventures Exhibit", "cache_icon_type_gspa"),
        ("Geocaching HQ Celebration", "cache_icon_type_laf_02"),
    ])
    def test_db_types_resolve_to_official_files(self, icons_dir, raw, filename):
        _use(ICON_SET_OFFICIAL)
        assert ip._get_svg_for_key(ip._db_type_to_key(raw)) == _official_svg(filename)


class TestOfficialSet:
    def test_uses_official_icon(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert ip._get_type_svg("traditional") == _official_svg("cache_icon_type_traditional")

    def test_user_files_never_replace_official_icons(self, icons_dir):
        (icons_dir / "cache_types" / "traditional_cache.svg").write_text("<svg>CUSTOM</svg>")
        (icons_dir / "cache_types" / "cache_icon_type_traditional.svg").write_text("<svg>CUSTOM</svg>")
        _use(ICON_SET_OFFICIAL)
        assert "CUSTOM" not in ip._get_type_svg("traditional")

    def test_waypoint_types_keep_classic_icons(self, icons_dir):
        # No official icon exists for the user's own waypoint types.
        _use(ICON_SET_OFFICIAL)
        assert ip._get_official_type_svg("parking_area") is None
        assert ip._get_svg_for_key("parking_area") == ip._FALLBACK_SVGS["parking_area"]

    def test_unknown_type_uses_fallback(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert ip._get_svg_for_key("zzz") == ip._FALLBACK_SVGS["unknown"]


class TestClassicSet:
    def test_uses_classic_icon(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        assert ip._get_type_svg("traditional") == _classic_svg("traditional")

    def test_user_override_still_works(self, icons_dir):
        (icons_dir / "cache_types" / "traditional_cache.svg").write_text("<svg>CUSTOM</svg>")
        _use(ICON_SET_CLASSIC)
        assert ip._get_type_svg("traditional") == "<svg>CUSTOM</svg>"


# ── Nothing is drawn over an official icon ───────────────────────────────────

def _img(pixmap) -> QImage:
    return pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)


def _drawn_unchanged(canvas: QImage, x0: int, y0: int, icon: QImage) -> bool:
    """True when every fully opaque pixel of *icon* appears unchanged on
    *canvas* at (x0, y0). Anti-aliased edge pixels blend with what lies
    beneath, so only the opaque ones can be compared exactly."""
    opaque = 0
    for y in range(icon.height()):
        for x in range(icon.width()):
            px = icon.pixel(x, y)
            if QColor.fromRgba(px).alpha() == 255:
                opaque += 1
                if canvas.pixel(x0 + x, y0 + y) != px:
                    return False
    return opaque > 0


class TestFoundAsSmileyWithSmallOfficialIcon:
    """Like geocaching.com: a found/DNF cache is a full-size smiley (OpenSAK's
    own), with the official type icon small on its bottom-right corner."""

    def test_not_found_is_just_the_type_icon(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        plain = _img(ip.get_cache_type_pixmap("Traditional Cache", 32))
        composite = _img(ip.get_cache_type_pixmap_composite("Traditional Cache", 32))
        assert composite == plain

    def test_found_is_smiley_with_small_type_icon(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        found = _img(ip.get_cache_type_pixmap_composite("Traditional Cache", 32, found=True))
        assert found.width() == found.height() == 32 + 8
        # The small icon, drawn last, is exactly the unchanged official icon.
        small = _img(ip.get_cache_type_pixmap("Traditional Cache", 16))
        assert _drawn_unchanged(found, 24, 24, small)
        # The top-left of the canvas is the gold smiley, not the type icon.
        smiley = _img(ip._svg_to_pixmap(ip._get_found_overlay_svg(), 32))
        assert found.copy(0, 0, 16, 16) == smiley.copy(0, 0, 16, 16)

    def test_dnf_uses_blue_smiley(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        found = _img(ip.get_cache_type_pixmap_composite("Multi-cache", 32, found=True))
        dnf = _img(ip.get_cache_type_pixmap_composite("Multi-cache", 32, dnf=True))
        assert found != dnf

    def test_disabled_found_has_grey_small_icon_and_gold_smiley(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        active = _img(ip.get_cache_type_pixmap_composite("Traditional Cache", 32, found=True))
        disabled = _img(ip.get_cache_type_pixmap_composite(
            "Traditional Cache", 32, found=True, status=ip.STATUS_DISABLED))
        assert disabled.copy(0, 0, 16, 16) == active.copy(0, 0, 16, 16)
        grey_small = _img(ip._status_pixmap("traditional", 16, ip.STATUS_DISABLED))
        assert _drawn_unchanged(disabled, 24, 24, grey_small)

    def test_disabled_not_found_is_grey(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        pix = _img(ip.get_cache_type_pixmap_composite(
            "Traditional Cache", 32, status=ip.STATUS_DISABLED))
        assert pix == _img(ip._status_pixmap("traditional", 32, ip.STATUS_DISABLED))

    def test_classic_composite_unchanged(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        found = ip.get_cache_type_pixmap_composite("Traditional Cache", 32, found=True)
        assert found.width() == found.height() == 32 + 8
        plain = ip.get_cache_type_pixmap_composite("Traditional Cache", 32,
                                                   status=ip.STATUS_DISABLED)
        assert _img(plain) == _img(ip.get_cache_type_pixmap("Traditional Cache", 32))

    def test_map_pin_found_is_smiley_with_small_icon(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        html = ip.get_map_pin_html("Traditional Cache", found=True)
        smiley = ip._svg_data_url(ip._get_found_overlay_svg())
        official = ip._svg_data_url(_official_svg("cache_icon_type_traditional"))
        assert html.index(smiley) < html.index(official)
        assert 'width="16"' in html and "top:24px;left:24px" in html

    def test_map_pin_grey_icon_is_png(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        html = ip.get_map_pin_html("Traditional Cache", found=True, status=ip.STATUS_ARCHIVED)
        assert "data:image/png;base64," in html
        assert ip._svg_data_url(ip._get_found_overlay_svg()) in html
        plain = ip.get_map_pin_html("Traditional Cache", status=ip.STATUS_DISABLED)
        assert plain.count("<img") == 1 and "data:image/png;base64," in plain

    def test_classic_map_pin_unchanged(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        html = ip.get_map_pin_html("Traditional Cache", found=True, status=ip.STATUS_DISABLED)
        assert "right:-4px" in html and "data:image/png" not in html

    def test_switching_set_redraws_map_pins(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        official = ip.get_map_pin_html("Traditional Cache")
        _use(ICON_SET_CLASSIC)
        assert ip.get_map_pin_html("Traditional Cache") != official

    def test_cache_icon_status(self):
        assert ip.cache_icon_status(False, True) is None
        assert ip.cache_icon_status(False, False) == ip.STATUS_DISABLED
        assert ip.cache_icon_status(True, False) == ip.STATUS_ARCHIVED
        assert ip.cache_icon_status(True, True) == ip.STATUS_ARCHIVED


class TestStatusWithOfficialIcons:
    @staticmethod
    def _max_alpha(img: QImage) -> int:
        return max(QColor.fromRgba(img.pixel(x, y)).alpha()
                   for y in range(img.height()) for x in range(img.width()))

    def test_archived_is_grey_but_not_faded(self, icons_dir):
        # Geocaching HQ allows grey (as on geocaching.com) — nothing more.
        _use(ICON_SET_OFFICIAL)
        disabled = _img(ip._status_pixmap("traditional", 32, ip.STATUS_DISABLED))
        archived = _img(ip._status_pixmap("traditional", 32, ip.STATUS_ARCHIVED))
        assert archived == disabled
        assert self._max_alpha(archived) > 200


class TestOfficialFilesUntouched:
    def test_reading_does_not_change_files(self, icons_dir):
        # Rendering, greying and the found status must never write to the
        # official files (SHA256SUMS in #1442 checks the bytes as well).
        before = {p.name: p.read_bytes() for p in ip._OFFICIAL_CACHE_TYPES_DIR.glob("*.svg")}
        _use(ICON_SET_OFFICIAL)
        for key in ip._OFFICIAL_TYPE_FILE_MAP:
            ip.get_cache_type_icon(key, 16, status=ip.STATUS_DISABLED)
            ip.get_cache_type_pixmap_composite(key, 24, found=True)
            ip.get_map_pin_html(key, dnf=True, status=ip.STATUS_ARCHIVED)
        after = {p.name: p.read_bytes() for p in ip._OFFICIAL_CACHE_TYPES_DIR.glob("*.svg")}
        assert after == before


class TestRoundSmiley:
    """Official set: OpenSAK's own round smiley; classic keeps the square one."""

    def test_official_uses_round_smileys(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert "round - gold" in ip._get_found_overlay_svg()
        assert "round - dark blue" in ip._get_dnf_overlay_svg()

    def test_classic_keeps_square_smileys(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        assert "<rect" in ip._get_found_overlay_svg()
        assert "round - " not in ip._get_dnf_overlay_svg()

    def test_round_smiley_can_be_overridden(self, icons_dir):
        (icons_dir / "cache_found" / "found_cache_smiley_round_gold.svg").write_text("<svg>MINE</svg>")
        _use(ICON_SET_OFFICIAL)
        assert ip._get_found_overlay_svg() == "<svg>MINE</svg>"

    def test_found_column_follows_set(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        official = _img(ip.get_found_icon(16).pixmap(16, 16))
        _use(ICON_SET_CLASSIC)
        assert _img(ip.get_found_icon(16).pixmap(16, 16)) != official


class TestCorrectedCoordsPuzzle:
    """Issue #1444: Official set marks corrected coordinates with OpenSAK's own
    blue puzzle piece everywhere; classic keeps the triangle and map ring."""

    def test_official_uses_puzzle_piece(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert ip._get_corrected_coords_svg() == ip._CORRECTED_COORDS_PUZZLE_SVG

    def test_classic_keeps_triangle(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        assert ip._get_corrected_coords_svg() == ip._CORRECTED_COORDS_SVG

    def test_icon_follows_set(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        puzzle = _img(ip.get_corrected_coords_icon(16).pixmap(16, 16))
        _use(ICON_SET_CLASSIC)
        assert _img(ip.get_corrected_coords_icon(16).pixmap(16, 16)) != puzzle

    def test_puzzle_is_blue(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        img = _img(ip.get_corrected_coords_icon(32).pixmap(32, 32))
        centre = QColor(img.pixel(14, 22))
        assert centre.blue() > 150 and centre.red() < 100

    def test_each_can_be_overridden(self, tmp_path, monkeypatch):
        d = tmp_path / "icons"
        (d / "ui").mkdir(parents=True)
        (d / "cache_types").mkdir()
        (d / "ui" / "corrected_coords_puzzle.svg").write_text("<svg>MINE</svg>")
        monkeypatch.setattr("opensak.config.get_icons_dir", lambda: d)
        _use(ICON_SET_OFFICIAL)
        assert ip._get_corrected_coords_svg() == "<svg>MINE</svg>"

    def test_map_badge_official_only(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        badge = ip.get_corrected_coords_map_badge()
        assert "cache-pin-corrected-badge" in badge
        assert "top:-10px;left:-10px" in badge  # outside the 32×32 icon
        _use(ICON_SET_CLASSIC)
        assert ip.get_corrected_coords_map_badge() == ""

    def test_marker_data_carries_badge_only_when_corrected(self, icons_dir):
        from types import SimpleNamespace
        from opensak.gui.map_widget import MapWidget

        def cache(gc, corrected):
            note = SimpleNamespace(is_corrected=corrected,
                                   corrected_lat=55.1, corrected_lon=12.1)
            return SimpleNamespace(
                gc_code=gc, name="n", cache_type="Traditional Cache",
                difficulty=1, terrain=1, latitude=55.0, longitude=12.0,
                found=False, dnf=False, archived=False, available=True,
                user_note=note,
            )

        _use(ICON_SET_OFFICIAL)
        data = MapWidget._build_marker_data(
            SimpleNamespace(), [cache("GC1", True), cache("GC2", False)])
        by_code = {d["gc_code"]: d for d in data}
        assert by_code["GC1"]["corrected_badge"] == ip.get_corrected_coords_map_badge()
        assert by_code["GC2"]["corrected_badge"] == ""


class TestCorrectedCoordsMenuText:
    """Issue #1444: the context menu labels carry an emoji, not a QIcon
    (#1410) — ⚠️ with classic, 🧩 with the Official set."""

    def test_official_swaps_emoji(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert ip.corrected_coords_menu_text("⚠️  Add corrected coordinates…") \
            == "\U0001f9e9  Add corrected coordinates…"

    def test_classic_keeps_triangle(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        text = "⚠️  Add corrected coordinates…"
        assert ip.corrected_coords_menu_text(text) == text

    def test_other_text_untouched(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        assert ip.corrected_coords_menu_text("✕  Clear corrected coordinates") \
            == "✕  Clear corrected coordinates"

    @pytest.mark.parametrize("key", ["ctx_add_corrected", "ctx_edit_corrected"])
    def test_every_language_gets_the_puzzle(self, icons_dir, key):
        import importlib
        from opensak.lang import AVAILABLE_LANGUAGES
        _use(ICON_SET_OFFICIAL)
        for code in AVAILABLE_LANGUAGES:
            strings = importlib.import_module(f"opensak.lang.{code}").STRINGS
            label = ip.corrected_coords_menu_text(strings[key])
            assert label.startswith("\U0001f9e9"), (code, label)
            assert "⚠" not in label


class TestNoStyleTintOnOfficialIcons:
    """Issue #1444: Qt's style tints a QIcon's Selected mode with the
    highlight colour (selected row in the cache list). Official icons must
    look the same selected; Disabled uses OpenSAK's own permitted grey."""

    @staticmethod
    def _mode(icon, mode):
        return _img(icon.pixmap(24, 24, mode))

    def test_selected_and_active_look_like_normal(self, icons_dir):
        from PySide6.QtGui import QIcon
        _use(ICON_SET_OFFICIAL)
        for raw in ("Traditional Cache", "Multi-cache", "Lab Cache"):
            icon = ip.get_cache_type_icon(raw, 24)
            normal = self._mode(icon, QIcon.Mode.Normal)
            assert self._mode(icon, QIcon.Mode.Selected) == normal
            assert self._mode(icon, QIcon.Mode.Active) == normal

    def test_disabled_mode_is_our_grey(self, icons_dir):
        from PySide6.QtGui import QIcon
        _use(ICON_SET_OFFICIAL)
        icon = ip.get_cache_type_icon("Traditional Cache", 24)
        grey = _img(ip._status_pixmap("traditional", 24, ip.STATUS_DISABLED))
        assert self._mode(icon, QIcon.Mode.Disabled) == grey

    def test_grey_status_icon_stays_grey_when_selected(self, icons_dir):
        from PySide6.QtGui import QIcon
        _use(ICON_SET_OFFICIAL)
        icon = ip.get_cache_type_icon("Traditional Cache", 24, status=ip.STATUS_ARCHIVED)
        grey = _img(ip._status_pixmap("traditional", 24, ip.STATUS_ARCHIVED))
        assert self._mode(icon, QIcon.Mode.Selected) == grey

    def test_on_state_too(self, icons_dir):
        # Checkable widgets (the filter dialog's type check boxes) ask for On.
        from PySide6.QtGui import QIcon
        _use(ICON_SET_OFFICIAL)
        icon = ip.get_cache_type_icon("Traditional Cache", 24)
        on = _img(icon.pixmap(24, 24, QIcon.Mode.Selected, QIcon.State.On))
        assert on == self._mode(icon, QIcon.Mode.Normal)

    def test_waypoint_types_and_classic_unchanged(self, icons_dir):
        # OpenSAK's own icons keep Qt's usual behaviour.
        from PySide6.QtGui import QIcon
        _use(ICON_SET_OFFICIAL)
        wp = ip.get_cache_type_icon("Parking Area", 24)
        assert self._mode(wp, QIcon.Mode.Selected) != self._mode(wp, QIcon.Mode.Normal)
        _use(ICON_SET_CLASSIC)
        trad = ip.get_cache_type_icon("Traditional Cache", 24)
        assert self._mode(trad, QIcon.Mode.Selected) != self._mode(trad, QIcon.Mode.Normal)


class TestLighterGreyForOfficialIcons:
    """Issue #1444: plain greyscale made dark official icons almost black;
    the official set lightens its grey 30 % towards white."""

    @staticmethod
    def _darkest(img: QImage) -> int:
        return min(QColor.fromRgba(img.pixel(x, y)).red()
                   for y in range(img.height()) for x in range(img.width())
                   if QColor.fromRgba(img.pixel(x, y)).alpha() == 255)

    def test_official_grey_is_lighter_than_plain_greyscale(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        grey = _img(ip._status_pixmap("mystery", 32, ip.STATUS_DISABLED))
        plain = _img(ip.get_cache_type_icon("Unknown Cache", 32).pixmap(32, 32)) \
            .convertToFormat(QImage.Format.Format_Grayscale8) \
            .convertToFormat(QImage.Format.Format_ARGB32)
        # 30 % towards white: the darkest opaque grey is at least ~0.3 × 255.
        assert self._darkest(grey) >= 70
        assert self._darkest(grey) > self._darkest(plain)

    def test_still_grey_and_transparency_kept(self, icons_dir):
        _use(ICON_SET_OFFICIAL)
        normal = _img(ip.get_cache_type_icon("Unknown Cache", 32).pixmap(32, 32))
        grey = _img(ip._status_pixmap("mystery", 32, ip.STATUS_DISABLED))
        for y in range(32):
            for x in range(32):
                g, n = QColor.fromRgba(grey.pixel(x, y)), QColor.fromRgba(normal.pixel(x, y))
                assert abs(g.alpha() - n.alpha()) <= 1
                if g.alpha() == 255:
                    assert abs(g.red() - g.green()) <= 2 and abs(g.green() - g.blue()) <= 2

    def test_classic_grey_unchanged(self, icons_dir):
        _use(ICON_SET_CLASSIC)
        grey = _img(ip._status_pixmap("mystery", 32, ip.STATUS_DISABLED))
        assert self._darkest(grey) < 70
