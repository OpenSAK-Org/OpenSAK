"""
tests/unit-tests/test_attribute_icons_1445.py — issue #1445.

Official Geocaching.com attribute icons: shown in the detail panel's
Attributes tab and in the filter dialog with the Official icon set ("no" =
the approved attr_strike.svg overlay); OpenSAK classic keeps ✓/✗. Names
come from the attribute id in the UI language.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtGui import QColor, QIcon, QImage

from opensak.gui import icon_provider as ip
from opensak.gui.settings import ICON_SET_CLASSIC, ICON_SET_OFFICIAL, get_settings
from opensak.lang import tr
from opensak.utils.constants import ATTRIBUTES

POWER_TRAIL = 70
UNKNOWN_ATTRIBUTE = 999


def _use(icon_set: str) -> None:
    get_settings().icon_set = icon_set
    ip.reload_icons()


def _red_pixels(img: QImage) -> int:
    count = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = QColor.fromRgba(img.pixel(x, y))
            if c.alpha() > 200 and c.red() > 150 and c.green() < 90 and c.blue() < 90:
                count += 1
    return count


# ── Mapping ───────────────────────────────────────────────────────────────────

class TestMapping:
    def test_every_known_attribute_has_an_icon(self):
        ids = {attr_id for attr_id, _key in ATTRIBUTES}
        assert set(ip._OFFICIAL_ATTRIBUTE_FILE_MAP) == ids

    def test_every_mapped_file_exists_and_is_used_once(self):
        files = list(ip._OFFICIAL_ATTRIBUTE_FILE_MAP.values())
        assert len(files) == len(set(files))
        for name in files:
            assert (ip._OFFICIAL_ATTRIBUTES_DIR / f"{name}.svg").is_file(), name

    def test_only_strike_and_ar_are_unmapped(self):
        on_disk = {p.stem for p in ip._OFFICIAL_ATTRIBUTES_DIR.glob("*.svg")}
        assert on_disk - set(ip._OFFICIAL_ATTRIBUTE_FILE_MAP.values()) == {"attr_strike", "attr_AR"}

    def test_has_official_icon(self):
        assert ip.has_official_attribute_icon(1)
        assert ip.has_official_attribute_icon(POWER_TRAIL)
        assert not ip.has_official_attribute_icon(UNKNOWN_ATTRIBUTE)


# ── Images ────────────────────────────────────────────────────────────────────

class TestImages:
    def test_yes_is_the_official_icon_as_it_is(self, qapp):
        svg = (ip._OFFICIAL_ATTRIBUTES_DIR / "attr_dogs.svg").read_text(encoding="utf-8")
        expected = ip._svg_to_image(svg, 24)
        assert ip.get_attribute_image(1, True, 24) == expected

    def test_no_adds_the_red_strike(self, qapp):
        yes = ip.get_attribute_image(1, True, 32)
        no = ip.get_attribute_image(1, False, 32)
        assert _red_pixels(yes) == 0
        assert _red_pixels(no) > 20

    def test_power_trail_has_its_own_icon(self, qapp):
        svg = (ip._OFFICIAL_ATTRIBUTES_DIR / "attr_power_trail.svg").read_text(encoding="utf-8")
        assert ip.get_attribute_image(POWER_TRAIL, True, 24) == ip._svg_to_image(svg, 24)

    def test_unknown_attribute_gets_the_placeholder(self, qapp):
        assert ip.get_attribute_image(UNKNOWN_ATTRIBUTE, True, 24) == \
            ip._svg_to_image(ip._ATTRIBUTE_PLACEHOLDER_SVG, 24)

    def test_icon_is_never_tinted_or_greyed(self, qapp):
        icon = ip.get_attribute_icon(14, True, 20)
        normal = icon.pixmap(20, 20).toImage()
        for mode in (QIcon.Mode.Selected, QIcon.Mode.Active, QIcon.Mode.Disabled):
            assert icon.pixmap(20, 20, mode).toImage() == normal
        assert icon.pixmap(20, 20, QIcon.Mode.Selected, QIcon.State.On).toImage() == normal

    def test_files_are_never_changed(self, qapp):
        before = {p.name: p.read_bytes() for p in ip._OFFICIAL_ATTRIBUTES_DIR.glob("*.svg")}
        for attr_id, _key in ATTRIBUTES:
            for is_on in (True, False):
                ip.get_attribute_image(attr_id, is_on, 16)
                ip.get_attribute_icon(attr_id, is_on, 20)
        after = {p.name: p.read_bytes() for p in ip._OFFICIAL_ATTRIBUTES_DIR.glob("*.svg")}
        assert after == before

    def test_follows_icon_set(self, qapp):
        _use(ICON_SET_OFFICIAL)
        assert ip.use_attribute_icons()
        _use(ICON_SET_CLASSIC)
        assert not ip.use_attribute_icons()


# ── Detail panel: Attributes tab ──────────────────────────────────────────────

def _panel(monkeypatch):
    from opensak.gui import cache_detail as cd
    from opensak.utils.types import TextSize
    monkeypatch.setattr(cd, "get_settings",
                        lambda: SimpleNamespace(text_size=TextSize.MEDIUM,
                                                date_format=None, coord_format=None,
                                                default_decode_hints=False))
    return cd.CacheDetailPanel()


def _attr(attribute_id, is_on=True, name="From GPX"):
    return SimpleNamespace(attribute_id=attribute_id, is_on=is_on, name=name)


class TestDetailPanel:
    def test_official_shows_icons_and_translated_names(self, monkeypatch, qapp):
        _use(ICON_SET_OFFICIAL)
        panel = _panel(monkeypatch)
        panel._render_attributes(SimpleNamespace(attributes=[_attr(1), _attr(14, is_on=False)]))
        html = panel._attr_browser.toHtml()
        assert html.count("<img") == 2
        assert "opensak-attr:1-1-" in html and "opensak-attr:14-0-" in html
        assert tr("attr_dogs") in html and tr("attr_night") in html
        assert "From GPX" not in html
        assert "✓" not in html and "✗" not in html

    def test_icons_are_in_the_document(self, monkeypatch, qapp):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextDocument
        _use(ICON_SET_OFFICIAL)
        panel = _panel(monkeypatch)
        panel._render_attributes(SimpleNamespace(attributes=[_attr(1, is_on=False)]))
        html = panel._attr_browser.toHtml()
        url = html.split('src="')[1].split('"')[0]
        res = panel._attr_browser.document().resource(
            QTextDocument.ResourceType.ImageResource, QUrl(url))
        assert isinstance(res, QImage) and not res.isNull()

    def test_yes_before_no_then_by_name(self, monkeypatch, qapp):
        _use(ICON_SET_CLASSIC)
        panel = _panel(monkeypatch)
        panel._render_attributes(SimpleNamespace(attributes=[
            _attr(14, is_on=False), _attr(8), _attr(1)]))
        text = panel._attr_browser.toPlainText()
        names = sorted([tr("attr_scenic"), tr("attr_dogs")], key=str.casefold)
        assert text.index(names[0]) < text.index(names[1]) < text.index(tr("attr_night"))

    def test_unknown_id_falls_back_to_gpx_name_escaped(self, monkeypatch, qapp):
        _use(ICON_SET_OFFICIAL)
        panel = _panel(monkeypatch)
        panel._render_attributes(SimpleNamespace(attributes=[_attr(999, name="<b>New</b>")]))
        assert "<b>New</b>" in panel._attr_browser.toPlainText()
        assert "<img" in panel._attr_browser.toHtml()  # placeholder icon

    def test_power_trail_is_named(self, monkeypatch, qapp):
        _use(ICON_SET_OFFICIAL)
        panel = _panel(monkeypatch)
        panel._render_attributes(SimpleNamespace(attributes=[_attr(POWER_TRAIL)]))
        assert tr("attr_power_trail") in panel._attr_browser.toPlainText()

    def test_classic_keeps_marks_without_icons(self, monkeypatch, qapp):
        _use(ICON_SET_CLASSIC)
        panel = _panel(monkeypatch)
        panel._render_attributes(SimpleNamespace(attributes=[_attr(1), _attr(14, is_on=False)]))
        html = panel._attr_browser.toHtml()
        assert "<img" not in html
        assert "✓" in html and "✗" in html
        assert tr("attr_dogs") in html


# ── Filter dialog ─────────────────────────────────────────────────────────────

@pytest.fixture
def filter_dialog_factory(qtbot, tmp_path):
    def make():
        from opensak.db.database import init_db
        from opensak.gui.dialogs.filter_dialog import FilterDialog
        init_db(db_path=tmp_path / "attr1445.db")
        dlg = FilterDialog()
        qtbot.addWidget(dlg)
        return dlg
    return make


class TestFilterDialog:
    def test_official_names_have_icons(self, filter_dialog_factory):
        _use(ICON_SET_OFFICIAL)
        dlg = filter_dialog_factory()
        for attr_id, (_row, item, _hay) in dlg._attr_rows.items():
            assert not item.icon().isNull(), attr_id
        _row, dogs, _hay = dlg._attr_rows[1]
        assert dogs.icon().pixmap(20, 20).toImage() == \
            ip.get_attribute_icon(1, True, 20).pixmap(20, 20).toImage()

    def test_classic_has_no_icons(self, filter_dialog_factory):
        _use(ICON_SET_CLASSIC)
        dlg = filter_dialog_factory()
        assert all(item.icon().isNull() for _r, item, _h in dlg._attr_rows.values())
