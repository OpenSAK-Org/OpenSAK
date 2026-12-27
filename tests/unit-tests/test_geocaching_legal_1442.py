# tests/unit-tests/test_geocaching_legal_1442.py — official Geocaching.com
# icons: legal credit, NOTICE and asset folder (#1442).
#
# The icons are used with permission from Geocaching HQ on the condition
# that they are never modified. SHA256SUMS records the files exactly as
# received; these tests fail if a file is changed, added or removed, if
# the required credit wording drifts, or if the build stops bundling them.

import hashlib
import html
from pathlib import Path

from opensak import legal

ROOT = Path(__file__).resolve().parents[2]
GC_DIR = ROOT / "src" / "opensak" / "assets" / "geocaching"
CACHE_DIR = GC_DIR / "cache_types"
ATTR_DIR = GC_DIR / "attributes"
MANIFEST = GC_DIR / "SHA256SUMS"

# Required wording from Geocaching HQ, verbatim, on one line.
REQUIRED_CREDIT = (
    "Geocaching.com cache icons & cache attributes "
    "© Groundspeak, Inc. DBA Geocaching. Used with permission."
)

EXPECTED_CACHE_TYPES = {
    *(f"cache_icon_type_{name}.svg" for name in (
        "ape", "blockparty", "cito", "earth", "event", "giga", "gspa", "hq",
        "laf10", "laf_02", "letterbox", "locationless", "mega", "multi",
        "mystery", "traditional", "virtual", "webcam", "wherigo",
    )),
    "Adventure_Lab_App_Icon_24x.svg",
}
# 71 as received in attributes.zip, incl. attr_strike.svg, plus Power trail,
# which Geocaching HQ sent separately.
EXPECTED_ATTRIBUTE_COUNT = 72


def _svgs(folder: Path) -> set[str]:
    return {p.name for p in folder.glob("*.svg")}


def _manifest() -> dict[str, str]:
    """SHA256SUMS in `sha256sum` format: '<hex>  <relative path>'."""
    entries: dict[str, str] = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, _, rel = line.partition("  ")
        entries[rel.strip()] = digest.strip().lower()
    return entries


class TestCreditText:
    def test_credit_is_verbatim(self):
        assert legal.GEOCACHING_ICONS_CREDIT == REQUIRED_CREDIT
        assert "\n" not in legal.GEOCACHING_ICONS_CREDIT

    def test_disclaimer_mentions_trademark(self):
        assert "not affiliated with or endorsed by" in legal.GEOCACHING_DISCLAIMER
        assert "Geocaching® is a registered trademark" in legal.GEOCACHING_DISCLAIMER

    def test_about_html_contains_both(self):
        text = legal.about_legal_html()
        assert html.escape(REQUIRED_CREDIT) in text
        assert html.escape(legal.GEOCACHING_DISCLAIMER) in text

    def test_credit_is_not_a_translation_key(self):
        # The legal wording must never be translatable.
        for lang_file in (ROOT / "src" / "opensak" / "lang").glob("*.py"):
            assert "DBA Geocaching" not in lang_file.read_text(encoding="utf-8"), lang_file.name


class TestAboutDialog:
    def test_about_shows_credit(self, qapp, monkeypatch):
        from opensak.gui import mainwindow
        from opensak.lang import load_language
        load_language("da")  # the credit stays English in every language
        shown: list[str] = []
        monkeypatch.setattr(mainwindow.QMessageBox, "about",
                            lambda parent, title, text: shown.append(text))
        mainwindow.MainWindow._show_about(None)  # type: ignore[arg-type]
        load_language("en")
        assert legal.about_legal_html() in shown[0]


class TestNoticeAndDocs:
    def test_notice(self):
        text = (GC_DIR / "NOTICE.txt").read_text(encoding="utf-8")
        assert REQUIRED_CREDIT in text
        assert "NOT covered by OpenSAK's MIT" in text
        assert "must not be modified" in text

    def test_spec_bundles_folder(self):
        spec = (ROOT / "opensak.spec").read_text(encoding="utf-8")
        assert '("src/opensak/assets/geocaching",' in spec

    def test_gitattributes_keeps_bytes(self):
        text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        assert "src/opensak/assets/geocaching/** -text" in text

    def test_credit_in_public_docs(self):
        for rel in ("README.md", "THIRD_PARTY_NOTICES.md",
                    "site/user-guide.html", "site/index.html"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            assert ("Geocaching.com cache icons &amp; cache attributes" in text
                    or "Geocaching.com cache icons & cache attributes" in text), rel


class TestAssetFiles:
    def test_cache_type_icons(self):
        assert _svgs(CACHE_DIR) == EXPECTED_CACHE_TYPES

    def test_attribute_icons(self):
        names = _svgs(ATTR_DIR)
        assert "attr_strike.svg" in names
        assert all(n.startswith("attr_") for n in names), names
        assert len(names) == EXPECTED_ATTRIBUTE_COUNT

    def test_only_expected_files(self):
        allowed = {"NOTICE.txt", "SHA256SUMS"}
        for p in GC_DIR.rglob("*"):
            if p.is_dir():
                assert p in (CACHE_DIR, ATTR_DIR), p
            elif p.parent == GC_DIR:
                assert p.name in allowed, p
            else:
                assert p.suffix == ".svg", p

    def test_manifest_lists_every_svg(self):
        on_disk = {p.relative_to(GC_DIR).as_posix() for p in GC_DIR.rglob("*.svg")}
        assert set(_manifest()) == on_disk

    def test_files_unchanged(self):
        for rel, digest in _manifest().items():
            actual = hashlib.sha256((GC_DIR / rel).read_bytes()).hexdigest()
            assert actual == digest, f"{rel} differs from the file received from Geocaching HQ"
