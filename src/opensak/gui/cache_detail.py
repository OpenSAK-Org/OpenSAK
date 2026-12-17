"""
src/opensak/gui/cache_detail.py — Cache detail panel (right side).
Shows name, type, D/T, description, hints and recent logs.
Supports corrected coordinates (user-solved mystery cache finals).
"""

from __future__ import annotations
import html
import re
import sqlite3
import webbrowser
from datetime import datetime
from typing import Optional
from opensak.utils.constants import ATTRIBUTES, FOUND_LOG_TYPES, LOG_COLOURS
from opensak.utils.log_dates import is_own_log, shown_log_date
from PySide6.QtCore import Qt, QUrl, Signal, QEvent, QSize
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QTextBrowser, QTabWidget, QFrame, QSizePolicy,
    QPushButton, QPlainTextEdit, QCheckBox, QFormLayout, QScrollArea, QMessageBox
)
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor,
)

import logging

from opensak.db import custom_fields
from opensak.db.models import Cache
from opensak.gui.custom_field_format import format_value as format_custom_value
from opensak.gui.custom_field_format import is_true, toggles as toggles_custom
from opensak.lang import tr
from opensak.utils import flags
from opensak.coords import format_coords
from opensak.gui.settings import get_settings
from opensak.gui.date_format import format_date
from opensak.gui.theme import hint_style, hint_text_color
from opensak.gui.icon_provider import (
    cache_icon_status,
    get_attribute_image,
    get_cache_type_pixmap_composite,
    get_corrected_coords_icon,
    use_attribute_icons,
)
from opensak.utils.types import TEXT_SIZE_MAP
from opensak.hint_detect import split_hint, render_hint_breaks

# Issue #1445: Groundspeak attribute id → its translation key.
_ATTRIBUTE_KEYS: dict[int, str] = dict(ATTRIBUTES)

# Issue #1335: cache types where corrected coordinates are typically needed
# (puzzles, multi-stage caches). For these the "Add corrected coordinates"
# prompt is shown prominently; for all other types it is shown muted.
CORRECTED_PROMPT_TYPES: frozenset[str] = frozenset({
    "Multi-cache",
    "Unknown Cache",
    "Mystery Cache",
    "Wherigo Cache",
    "Letterbox Hybrid",
})

_ADD_CORRECTED_PROMINENT_COLOR = "#e65100"
# Neutral mid-grey: readable on both light and dark themes. (The theme's
# hint colour is green, which would still read as a highlight.)
_ADD_CORRECTED_MUTED_COLOR = "#888888"


def wants_corrected_prompt(cache_type: str | None) -> bool:
    """Return True if *cache_type* should get the prominent corrected-coords prompt."""
    return (cache_type or "") in CORRECTED_PROMPT_TYPES


logger = logging.getLogger(__name__)


def _format_date(d: datetime) -> str:
    # Issue #1043: same pattern as the date pickers (opensak.gui.date_format).
    return format_date(d, get_settings().date_format)


# issue #219 — geocaching.com logge bruger markdown-links: [linktekst](https://url)
# Disse vises i dag som rå tekst; konverter dem til klikbare <a> tags.
_MD_LINK_RE = re.compile(r'\[([^\[\]]+)\]\((https?://[^\s)]+)\)')


def _convert_markdown_links(text: str) -> str:
    """Konverter markdown-links [tekst](url) i logtekst til klikbare HTML-links.

    Teksten skal allerede være HTML-escaped, så kun de links regex'en selv
    genkender (http/https) bliver til <a> tags.
    """
    return _MD_LINK_RE.sub(r'<a href="\2">\1</a>', text)


def _open_http_link(url: QUrl) -> None:
    """Åbn et link fra log/trackable-panelerne i systemets browser.

    Log- og trackable-tekst er skrevet af tredjepart, så kun http/https må
    åbnes — samme regel som _DescWebPage bruger for beskrivelsen. Andre
    skemaer (file:, smb:, ms-…: osv.) ignoreres.
    """
    if url.scheme() in ("http", "https"):
        webbrowser.open(url.toString())


# #1361: what in a description makes the browser fetch something from the web
# (images, backgrounds, style sheets) — not links, which only open on a click.
_REMOTE_CONTENT_RE = re.compile(
    r"""(?:\b(?:src|srcset|background|poster|data)\s*=\s*["']?"""
    r"""|url\(\s*["']?"""
    r"""|<link\b[^>]*\bhref\s*=\s*["']?)"""
    r"""\s*(?:https?:)?//""",
    re.IGNORECASE,
)


def has_remote_content(body: str) -> bool:
    """True if the description *body* loads anything from the web."""
    return _REMOTE_CONTENT_RE.search(body) is not None


class _DescInterceptor(QWebEngineUrlRequestInterceptor):
    """#1361: the description's own request interceptor. While Offline mode is
    on it blocks every http(s) request — the images on the cache owner's
    image hosts — unless the user clicked Load images for this cache
    (*allow_remote*)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.allow_remote = False

    def interceptRequest(self, info) -> None:
        from opensak import net
        if (info.requestUrl().scheme() in ("http", "https")
                and not self.allow_remote and net.offline_mode()):
            info.block(True)


class _DescWebPage(QWebEnginePage):
    """Custom page der åbner links i systemets browser i stedet for i WebEngine.

    Issue #742: cache-beskrivelser er reelt tredjeparts-HTML (cache-ejeren
    styrer indholdet), og gamle caches indeholder til tider legacy-tags som
    <bgsound>/<embed src="...wav" autostart> til baggrundslyd. Chromium kan
    ikke rendere den slags medie inline og forsøger i stedet at navigere hele
    framet til ressourcen — det udløser acceptNavigationRequest() UDEN at
    brugeren har klikket på noget. Den gamle logik betragtede alt undtagen
    den initiale load som et link-klik og sendte det videre til systemets
    browser, hvilket fik fx en .wav-fil til at åbne og afspille i en ny
    Chrome-fane bare ved at vælge cachen.
    Nu er det kun et EKSPLICIT brugerklik (NavigationTypeLinkClicked), der må
    forlade widget'en til systemets browser. Alt andet (Other, FormSubmitted,
    BackForward, Reload m.fl. — det legacy-tags rammer) blokeres stille, uden
    at åbne noget.
    """

    def acceptNavigationRequest(self, url: QUrl | str, nav_type, is_main_frame: bool) -> bool:
        if isinstance(url, str):
            url = QUrl(url)
        # Tillad den første load (about:blank eller data: URL med HTML indhold)
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeTyped:
            return True
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeRedirect:
            return True
        # Kun et rigtigt brugerklik på et link må sendes videre til systemets browser
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            if url.scheme() in ("http", "https"):
                webbrowser.open(url.toString())
            return False
        # Alt andet (fx en automatisk navigation udløst af et <embed>/<bgsound>-tag
        # eller en <meta http-equiv="refresh">, som Chromium ikke kan rendere inline)
        # blokeres uden at åbne noget — se docstring ovenfor.
        return False


class _TabWidget(QTabWidget):
    """QTabWidget whose minimumSizeHint doesn't propagate the largest tab
    page's minimum height up into the parent layout.

    Issue #755: QTabWidget.minimumSizeHint() normally reports the size
    needed to fit whichever tab page has the largest minimum size (since any
    tab could be switched to at any time). That propagated straight up into
    CacheDetailPanel's — and therefore the whole bottom_splitter's — minimum
    height, which made the main vertical splitter refuse to shrink the
    bottom panel much past that content's natural minimum.

    v1.17.1 "fixed" this by setting the widget's vertical QSizePolicy to
    Ignored instead of overriding this method. That was a regression
    (reported by Mike, see follow-up issue): QSizePolicy.Ignored does not
    carry the ExpandFlag that Expanding does, so the tabs stopped being the
    preferred recipient of any leftover vertical space in the panel's
    QVBoxLayout. With no widget left flagged as expansive, Qt's box-layout
    algorithm instead spread that leftover space across ALL rows in the
    layout — including the compact header/meta rows — producing large empty
    grey padding around them that grew worse the taller the panel was
    dragged.
    Overriding minimumSizeHint() here fixes the original #755 problem
    directly, without touching the size *policy* — the tabs keep their
    normal Expanding policy, so they still get first claim on extra space,
    exactly as before v1.17.1. Each tab's own content (QTextBrowser/log
    list/etc.) already scrolls internally when squeezed, so nothing becomes
    unreachable when the splitter is dragged small.
    """

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)


class CacheDetailPanel(QWidget):
    """Displays full details for a single selected cache."""

    corrected_coords_changed = Signal(str)  # gc_code
    custom_values_changed = Signal(str)     # gc_code — a custom check box was saved (#1241)
    waypoints_tab_shown = Signal(str)       # JSON: [{lat, lon, prefix, wp_type, name}, ...]
    waypoints_tab_hidden = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()
        self.clear()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 4)
        layout.setSpacing(4)

        # ── Header ────────────────────────────────────────────────────────────
        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_row.setContentsMargins(0, 0, 0, 0)

        self._type_icon_lbl = QLabel()
        self._type_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._type_icon_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header_row.addWidget(self._type_icon_lbl)

        self._title = QLabel(tr("detail_select_cache"))
        font = QFont()
        font.setPointSize(TEXT_SIZE_MAP[get_settings().text_size]["label"])
        font.setBold(True)
        self._title.setFont(font)
        self._title.setWordWrap(True)
        header_row.addWidget(self._title, 1)

        layout.addLayout(header_row)

        # ── Meta row (GC code | Type | D/T | Container | Country) ────────────
        meta_frame = QFrame()
        meta_frame.setFrameShape(QFrame.Shape.StyledPanel)
        meta_layout = QHBoxLayout(meta_frame)
        meta_layout.setContentsMargins(6, 4, 6, 4)
        meta_layout.setSpacing(16)

        self._gc_code_lbl  = self._meta_label("—")
        self._gc_code_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self._gc_code_lbl.setToolTip(tr("detail_gc_tooltip"))
        self._gc_code_lbl.mousePressEvent = self._open_on_geocaching  # type: ignore[method-assign]
        self._type_lbl     = self._meta_label("—")
        self._dt_lbl       = self._meta_label("—")
        self._container_lbl = self._meta_label("—")
        self._country_lbl  = self._meta_label("—")
        self._coords_lbl   = self._meta_label("—")
        self._coords_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self._coords_lbl.setToolTip(tr("detail_coords_tooltip"))
        self._coords_lbl.mousePressEvent = self._open_in_maps  # type: ignore[method-assign]

        for lbl, caption in [
            (self._gc_code_lbl,   tr("col_gc_code")),
            (self._type_lbl,      tr("col_type")),
            (self._dt_lbl,        tr("detail_dt")),
            (self._container_lbl, tr("col_container")),
            (self._country_lbl,   tr("col_country")),
            (self._coords_lbl,    tr("detail_coords")),
        ]:
            col = QVBoxLayout()
            col.setSpacing(1)
            cap = QLabel(caption)
            cap.setStyleSheet(hint_style())
            col.addWidget(cap)
            col.addWidget(lbl)
            meta_layout.addLayout(col)

        # Koordinatkonverter knap
        self._conv_btn = QPushButton("⇄")
        self._conv_btn.setToolTip(tr("detail_coord_converter_tooltip"))
        self._conv_btn.setMaximumWidth(30)
        self._conv_btn.setMaximumHeight(30)
        self._conv_btn.setEnabled(False)
        self._conv_btn.clicked.connect(self._open_coord_converter)
        meta_layout.addWidget(self._conv_btn)

        meta_layout.addStretch()
        layout.addWidget(meta_frame)

        # ── Corrected coordinates row ─────────────────────────────────────────
        self._corrected_frame = QFrame()
        self._corrected_frame.setFrameShape(QFrame.Shape.StyledPanel)
        self._corrected_frame.setStyleSheet(
            "QFrame { background-color: #fff8e1; border: 1px solid #f9a825; border-radius: 4px; }"
        )
        corrected_layout = QHBoxLayout(self._corrected_frame)
        corrected_layout.setContentsMargins(8, 4, 8, 4)
        corrected_layout.setSpacing(8)

        # Issue #354: samme advarselstrekant-ikon som i cache_table-kolonnen
        # (i stedet for "📍"-emoji, som varierer i udseende mellem platforme)
        # Issue #1444: kept as an attribute so _apply_ui_sizes() can redraw it
        # when the icon set changes (puzzle piece vs. warning triangle).
        self._corrected_icon_lbl = QLabel()
        self._corrected_icon_lbl.setPixmap(get_corrected_coords_icon(18).pixmap(18, 18))
        self._corrected_icon_lbl.setStyleSheet("border: none; background: transparent;")
        corrected_layout.addWidget(self._corrected_icon_lbl)

        corrected_col = QVBoxLayout()
        corrected_col.setSpacing(1)
        cap_corrected = QLabel(tr("detail_corrected_coords"))
        cap_corrected.setStyleSheet("color: #e65100; font-size: 10px; border: none; background: transparent;")
        self._corrected_lbl = QLabel("—")
        corrected_font = QFont()
        corrected_font.setPointSize(TEXT_SIZE_MAP[get_settings().text_size]["secondary"])
        corrected_font.setBold(True)
        self._corrected_lbl.setFont(corrected_font)
        self._corrected_lbl.setStyleSheet(
            "color: #e65100; text-decoration: underline; border: none; background: transparent;"
        )
        self._corrected_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self._corrected_lbl.setToolTip(tr("detail_corrected_tooltip"))
        self._corrected_lbl.mousePressEvent = self._open_corrected_in_maps  # type: ignore[method-assign]
        corrected_col.addWidget(cap_corrected)
        corrected_col.addWidget(self._corrected_lbl)
        corrected_layout.addLayout(corrected_col)

        corrected_layout.addStretch()

        # Rediger knap
        self._edit_corrected_btn = QPushButton(tr("detail_corrected_edit_btn"))
        self._edit_corrected_btn.setToolTip(tr("detail_corrected_edit_tooltip"))
        self._edit_corrected_btn.setMaximumHeight(28)
        self._edit_corrected_btn.clicked.connect(self._edit_corrected_coords)
        corrected_layout.addWidget(self._edit_corrected_btn)

        # Slet knap
        self._clear_corrected_btn = QPushButton("✕")
        self._clear_corrected_btn.setToolTip(tr("detail_corrected_clear_tooltip"))
        self._clear_corrected_btn.setMaximumWidth(28)
        self._clear_corrected_btn.setMaximumHeight(28)
        self._clear_corrected_btn.setStyleSheet("color: #c62828;")
        self._clear_corrected_btn.clicked.connect(self._clear_corrected_coords)
        corrected_layout.addWidget(self._clear_corrected_btn)

        self._corrected_frame.setVisible(False)   # skjult indtil en cache vises
        layout.addWidget(self._corrected_frame)

        # Tilføj-knap til corrected coords (vises når der IKKE er korrigerede koordinater)
        self._add_corrected_row = QHBoxLayout()
        self._add_corrected_btn = QPushButton(tr("detail_corrected_add_btn"))
        # Icon and colour are set per cache type in _style_add_corrected_btn()
        self._add_corrected_btn.setFlat(True)
        self._add_corrected_btn.setMaximumHeight(22)
        self._add_corrected_btn.clicked.connect(self._edit_corrected_coords)
        self._add_corrected_btn.setVisible(False)
        self._add_corrected_row.addWidget(self._add_corrected_btn)
        self._add_corrected_row.addStretch()
        layout.addLayout(self._add_corrected_row)

        # ── Placed by / hidden date ───────────────────────────────────────────
        self._placed_lbl = QLabel("")
        self._placed_lbl.setStyleSheet(hint_style(font_size=11))
        layout.addWidget(self._placed_lbl)

        # ── Tabs: Description | Hint | Logs ───────────────────────────────────
        self._tabs = _TabWidget()  # see _TabWidget docstring — issue #755
        self._tabs.setDocumentMode(True)

        # Beskrivelse — QWebEngineView så eksterne billeder og CJK-fonte virker.
        # _DescWebPage må IKKE have Qt-parent — vi rydder selv op i
        # _cleanup_webengine() der kaldes via QApplication.aboutToQuit.
        # Dette undgår Qt's 'Expect troubles' advarsel ved nedlukning.
        # Under test (OPENSAK_DISABLE_WEBENGINE) bruges en QTextBrowser i stedet,
        # så ingen Chromium startes — setHtml()-API'et er identisk.
        from opensak.gui._headless import webengine_disabled
        self._desc_view: QWebEngineView | QTextBrowser
        self._desc_profile: QWebEngineProfile | None = None
        self._desc_interceptor: _DescInterceptor | None = None
        if webengine_disabled():
            self._desc_view = QTextBrowser()
            self._desc_page = None
        else:
            self._desc_view = QWebEngineView()
            # #1361: an off-the-record profile of its own (like the default
            # profile it replaces), so the description has a request
            # interceptor that the map's profile doesn't share.
            self._desc_profile = QWebEngineProfile()
            self._desc_interceptor = _DescInterceptor(self._desc_profile)
            self._desc_profile.setUrlRequestInterceptor(self._desc_interceptor)
            self._desc_page = _DescWebPage(self._desc_profile)
            self._desc_view.setPage(self._desc_page)

            # Issue #742 — forsvar i dybden: cache-beskrivelser er tredjeparts-HTML
            # (cache-ejeren styrer indholdet), og der er ingen legitim grund til at
            # køre JavaScript i denne visning. Slået fra for at reducere angrebsfladen
            # ud over selve navigations-fixet i _DescWebPage.acceptNavigationRequest().
            desc_settings = self._desc_page.settings()
            desc_settings.setAttribute(
                QWebEngineSettings.WebAttribute.JavascriptEnabled, False
            )

            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self._cleanup_webengine)
        # #1361: in Offline mode the description's images are not loaded
        # until the user asks for them, for one cache at a time.
        desc_widget = QWidget()
        desc_layout = QVBoxLayout(desc_widget)
        desc_layout.setContentsMargins(0, 0, 0, 0)
        desc_layout.setSpacing(4)
        self._images_bar = QWidget()
        images_row = QHBoxLayout(self._images_bar)
        images_row.setContentsMargins(4, 4, 4, 0)
        self._images_lbl = QLabel(tr("detail_images_blocked"))
        self._images_lbl.setStyleSheet(hint_style())
        self._images_lbl.setWordWrap(True)
        images_row.addWidget(self._images_lbl, 1)
        self._load_images_btn = QPushButton(tr("detail_load_images"))
        self._load_images_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._load_images_btn.clicked.connect(self._load_images)
        images_row.addWidget(self._load_images_btn)
        self._images_bar.setVisible(False)
        desc_layout.addWidget(self._images_bar)
        desc_layout.addWidget(self._desc_view, 1)
        self._desc_body = ""
        self._images_allowed_for: str | None = None
        self._tabs.addTab(desc_widget, tr("detail_tab_desc"))

        hint_widget = QWidget()
        hint_layout = QVBoxLayout(hint_widget)
        hint_layout.setContentsMargins(0, 4, 0, 0)
        hint_layout.setSpacing(4)

        hint_btn_row = QHBoxLayout()
        self._decode_btn = QPushButton(tr("detail_decode_btn"))
        # #927: size to the translated label instead of a hardcoded width,
        # so longer translations are never clipped.
        self._decode_btn.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._decode_btn.clicked.connect(self._toggle_hint_decode)
        self._hint_decoded = False
        self._hint_plain = ""
        self._hint_cipher = ""
        hint_btn_row.addWidget(self._decode_btn)
        hint_btn_row.addStretch()
        hint_layout.addLayout(hint_btn_row)

        self._hint_browser = QTextBrowser()
        hint_layout.addWidget(self._hint_browser)
        self._tabs.addTab(hint_widget, tr("detail_tab_hint"))

        log_widget = QWidget()
        log_layout = QVBoxLayout(log_widget)
        log_layout.setContentsMargins(0, 4, 0, 0)
        log_layout.setSpacing(4)

        self._log_browser = QTextBrowser()
        # issue #219 — links åbnes i systemets browser, men kun http/https
        self._log_browser.setOpenLinks(False)
        self._log_browser.anchorClicked.connect(_open_http_link)
        log_layout.addWidget(self._log_browser)
        self._tabs.addTab(log_widget, tr("detail_tab_logs"))

        wp_widget = QWidget()
        wp_layout = QVBoxLayout(wp_widget)
        wp_layout.setContentsMargins(0, 4, 0, 0)
        self._wp_browser = QTextBrowser()
        wp_layout.addWidget(self._wp_browser)
        self._tabs.addTab(wp_widget, tr("detail_tab_waypoints"))

        attr_widget = QWidget()
        attr_layout = QVBoxLayout(attr_widget)
        attr_layout.setContentsMargins(0, 4, 0, 0)
        self._attr_browser = QTextBrowser()
        attr_layout.addWidget(self._attr_browser)
        self._tabs.addTab(attr_widget, tr("filter_tab_attributes"))

        # ── Issue #538/#546: Trackables tab (name + clickable geocaching.com link) ──
        tb_widget = QWidget()
        tb_layout = QVBoxLayout(tb_widget)
        tb_layout.setContentsMargins(0, 4, 0, 0)
        self._tb_browser = QTextBrowser()
        self._tb_browser.setOpenLinks(False)
        self._tb_browser.anchorClicked.connect(_open_http_link)
        tb_layout.addWidget(self._tb_browser)
        self._tabs.addTab(tb_widget, tr("col_trackables"))

        note_widget = QWidget()
        note_layout = QVBoxLayout(note_widget)
        note_layout.setContentsMargins(0, 4, 0, 0)
        self._note_editor = QPlainTextEdit()
        self._note_editor.setPlaceholderText(tr("detail_note_placeholder"))
        self._note_editor.installEventFilter(self)
        note_layout.addWidget(self._note_editor)
        self._tabs.addTab(note_widget, tr("detail_tab_notes"))

        # ── #1028: custom fields; booleans are check boxes that save at once
        # (#1241), the rest is edited in the Edit cache dialog ──
        custom_widget = QWidget()
        self._custom_form = QFormLayout(custom_widget)
        self._custom_form.setContentsMargins(6, 6, 6, 6)
        self._custom_form.setVerticalSpacing(6)
        custom_scroll = QScrollArea()
        custom_scroll.setWidgetResizable(True)
        custom_scroll.setWidget(custom_widget)
        self._custom_tab = self._tabs.addTab(custom_scroll, tr("filter_tab_custom"))
        self._tabs.setTabVisible(self._custom_tab, False)

        layout.addWidget(self._tabs)
        self._tabs.currentChanged.connect(self._on_tab_changed)

    def _meta_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        font = QFont()
        font.setPointSize(TEXT_SIZE_MAP[get_settings().text_size]["secondary"])
        font.setBold(True)
        lbl.setFont(font)
        return lbl

    def _toggle_hint_decode(self) -> None:
        self._hint_decoded = not self._hint_decoded
        if self._hint_decoded:
            shown = self._hint_plain if self._hint_plain else tr("detail_no_hint")
            self._hint_browser.setPlainText(shown)
            self._decode_btn.setText(tr("detail_encode_btn"))
        else:
            shown = self._hint_cipher if self._hint_cipher else tr("detail_no_hint")
            self._hint_browser.setPlainText(shown)
            self._decode_btn.setText(tr("detail_decode_btn"))

    def _format_coords(self, lat: float, lon: float) -> str:
        settings = get_settings()
        fmt = settings.coord_format
        return format_coords(lat, lon, fmt)

    def _open_on_geocaching(self, event) -> None:
        if self._current_gc_code:
            webbrowser.open(f"https://www.geocaching.com/geocache/{self._current_gc_code}")

    # Issue #951: map URLs are built in one place, Settings.get_maps_url().
    def _open_in_maps(self, event) -> None:
        if self._current_lat is None or self._current_lon is None:
            return
        webbrowser.open(get_settings().get_maps_url(self._current_lat, self._current_lon))

    def _open_corrected_in_maps(self, event) -> None:
        if self._corrected_lat is None or self._corrected_lon is None:
            return
        webbrowser.open(get_settings().get_maps_url(self._corrected_lat, self._corrected_lon))

    def _open_coord_converter(self) -> None:
        if self._current_lat is None:
            return
        from opensak.gui.dialogs.coord_converter_dialog import CoordConverterDialog
        dlg = CoordConverterDialog(self._current_lat, self._current_lon, parent=self)
        dlg.exec()

    def _edit_corrected_coords(self) -> None:
        if not self._current_gc_code:
            return
        from opensak.gui.dialogs.corrected_coords_dialog import CorrectedCoordsDialog
        dlg = CorrectedCoordsDialog(
            gc_code=self._current_gc_code,
            orig_lat=self._current_lat,
            orig_lon=self._current_lon,
            corrected_lat=self._corrected_lat,
            corrected_lon=self._corrected_lon,
            parent=self,
        )
        if dlg.exec():
            lat, lon = dlg.get_coords()
            self._save_corrected_coords(lat, lon)

    def _clear_corrected_coords(self) -> None:
        self._save_corrected_coords(None, None)

    def _save_corrected_coords(self, lat, lon) -> None:
        gc_code = self._current_gc_code
        if not gc_code:
            return
        from opensak.db.corrected_coords import set_corrected_coords
        if not set_corrected_coords(gc_code, lat, lon):
            return

        self._corrected_lat = lat
        self._corrected_lon = lon
        self._update_corrected_ui()
        self.corrected_coords_changed.emit(gc_code)

    def eventFilter(self, obj, event) -> bool:
        note_editor = getattr(self, "_note_editor", None)
        if note_editor is not None and obj is note_editor and event.type() == QEvent.Type.FocusOut:
            self._save_note()
        return super().eventFilter(obj, event)

    def _save_note(self) -> None:
        if not self._current_gc_code:
            return
        from opensak.db.database import get_session
        from opensak.db.models import Cache as CacheModel, UserNote
        text = self._note_editor.toPlainText().strip() or None
        with get_session() as s:
            cache_row = s.query(CacheModel).filter_by(gc_code=self._current_gc_code).one_or_none()
            if cache_row is None:
                return
            note = cache_row.user_note
            if note is None:
                s.flush()
                note = UserNote(cache_id=cache_row.id)
                s.add(note)
                s.flush()
                cache_row.user_note = note
            note.note = text

    def _style_add_corrected_btn(self) -> None:
        """Issue #1335: prominent (orange) "Add corrected coordinates" prompt
        only for cache types that usually need solving; a muted grey prompt
        for all other types. The action itself stays available for every
        type (e.g. marking caches to visit, fixing inaccurate coordinates).
        """
        cache_type = getattr(self, "_current_cache_type", None)
        if wants_corrected_prompt(cache_type):
            self._add_corrected_btn.setIcon(get_corrected_coords_icon(14))
            self._add_corrected_btn.setStyleSheet(
                f"color: {_ADD_CORRECTED_PROMINENT_COLOR}; font-size: 10px;"
            )
        else:
            icon = get_corrected_coords_icon(14)
            muted = QIcon(icon.pixmap(QSize(14, 14), QIcon.Mode.Disabled))
            self._add_corrected_btn.setIcon(muted)
            self._add_corrected_btn.setStyleSheet(
                f"color: {_ADD_CORRECTED_MUTED_COLOR}; font-size: 10px;"
            )

    def _update_corrected_ui(self) -> None:
        """Opdater visningen af korrigerede koordinater."""
        has_corrected = self._corrected_lat is not None
        self._corrected_frame.setVisible(has_corrected)
        show_add = not has_corrected and self._current_gc_code is not None
        if show_add:
            self._style_add_corrected_btn()
        self._add_corrected_btn.setVisible(show_add)
        if has_corrected:
            self._corrected_lbl.setText(
                self._format_coords(self._corrected_lat, self._corrected_lon)
            )

    def _apply_ui_sizes(self) -> None:
        """Re-apply text/icon sizes from current settings. Called after settings change."""
        sizes = TEXT_SIZE_MAP[get_settings().text_size]

        # Title (main label)
        font = self._title.font()
        font.setPointSize(sizes["label"])
        font.setBold(True)
        self._title.setFont(font)

        # Metadata labels (GC Code, Type, D/T, Container, Country, Coords)
        for lbl in [self._gc_code_lbl, self._type_lbl, self._dt_lbl,
                    self._container_lbl, self._country_lbl, self._coords_lbl]:
            font = lbl.font()
            font.setPointSize(sizes["secondary"])
            font.setBold(True)
            lbl.setFont(font)

        # Corrected coords icon — redrawn so a new icon set shows at once (#1444)
        self._corrected_icon_lbl.setPixmap(get_corrected_coords_icon(18).pixmap(18, 18))

        # Corrected coords label
        font = self._corrected_lbl.font()
        font.setPointSize(sizes["secondary"])
        font.setBold(True)
        self._corrected_lbl.setFont(font)

        # Type icon — re-render at new size if a cache is shown
        icon_size = sizes["detail_icon"]
        cache_type = getattr(self, "_current_cache_type", None)
        if cache_type is not None:
            found = getattr(self, "_current_found", False)
            dnf = getattr(self, "_current_dnf", False)
            status = getattr(self, "_current_status", None)
            pixmap = get_cache_type_pixmap_composite(
                cache_type, icon_size, found=found, dnf=dnf, status=status,
            )
            self._type_icon_lbl.setPixmap(pixmap)
            self._type_icon_lbl.setFixedSize(pixmap.width(), pixmap.height())

        self._title.update()

    @property
    def current_gc_code(self) -> str | None:
        """GC code of the cache shown in the panel, or None when it is empty."""
        return getattr(self, "_current_gc_code", None)

    def refresh_sizes(self) -> None:
        self._apply_ui_sizes()

    def clear(self) -> None:
        self._current_gc_code: str | None = None
        self._current_lat: float | None = None
        self._current_lon: float | None = None
        self._corrected_lat = None
        self._corrected_lon = None
        self._current_cache_type: str | None = None
        self._current_found: bool = False
        self._current_dnf: bool = False
        self._current_status: str | None = None
        self._type_icon_lbl.clear()
        self._coords_lbl.setStyleSheet("")
        self._title.setText(tr("detail_select_cache"))
        self._gc_code_lbl.setText("—")
        self._gc_code_lbl.setStyleSheet("")
        self._type_lbl.setText("—")
        self._dt_lbl.setText("—")
        self._container_lbl.setText("—")
        self._country_lbl.setText("—")
        self._coords_lbl.setText("—")
        self._placed_lbl.setText("")
        self._desc_view.setHtml("")
        self._desc_body = ""
        self._images_allowed_for = None
        self._images_bar.setVisible(False)
        self._hint_browser.setPlainText("")
        self._log_browser.setHtml("")
        self._wp_browser.setPlainText("")
        self._note_editor.setPlainText("")
        self._tabs.setTabText(3, tr("detail_tab_waypoints"))
        self._tabs.setTabText(4, tr("filter_tab_attributes"))
        self._hint_plain = ""
        self._hint_cipher = ""
        self._hint_decoded = False
        self._decode_btn.setText(tr("detail_decode_btn"))
        self._conv_btn.setEnabled(False)
        self._corrected_frame.setVisible(False)
        self._add_corrected_btn.setVisible(False)
        self._current_waypoints: list = []
        self._attr_browser.setPlainText("")
        self._tb_browser.setPlainText("")
        self._tabs.setTabText(5, tr("col_trackables"))
        self._tabs.setTabVisible(6, False)
        self._clear_custom()
        self._tabs.setTabVisible(self._custom_tab, False)
        self.waypoints_tab_hidden.emit()

    def show_cache(self, cache: Cache) -> None:
        """Populate the panel with data from *cache*."""
        # Title
        found_mark = " ✓" if cache.found else ""
        archived_mark = tr("detail_archived_mark") if cache.archived else ""
        self._title.setText(f"{cache.name}{found_mark}{archived_mark}")

        # Type icon — store for resize and render at current size
        self._current_cache_type = cache.cache_type
        self._current_found = bool(cache.found)
        self._current_dnf = bool(cache.dnf)
        self._current_status = cache_icon_status(
            bool(getattr(cache, "archived", False)),
            getattr(cache, "available", True) is not False,
        )
        self._apply_ui_sizes()  # Re-apply sizes (also renders the icon)

        # Meta — GC kode som klikbart link
        gc = cache.gc_code or "—"
        self._gc_code_lbl.setText(gc)
        self._gc_code_lbl.setStyleSheet(
            "color: #1565c0; text-decoration: underline; font-weight: bold;"
            if cache.gc_code else ""
        )
        self._current_gc_code = cache.gc_code
        self._type_lbl.setText(
            (cache.cache_type or "—")
            .replace(" Cache", "")
            .replace("Unknown", "Mystery")
        )
        d = f"{cache.difficulty:.1f}" if cache.difficulty else "?"
        t = f"{cache.terrain:.1f}" if cache.terrain else "?"
        self._dt_lbl.setText(f"{d} / {t}")
        self._container_lbl.setText(cache.container or "—")
        self._country_lbl.setText(
            f"{cache.country or '—'}"
            + (f" / {cache.state}" if cache.state else "")
        )
        if cache.latitude and cache.longitude:
            self._coords_lbl.setText(
                self._format_coords(cache.latitude, cache.longitude)
            )
            self._coords_lbl.setStyleSheet(
                "color: #1565c0; text-decoration: underline; font-weight: bold;"
            )
            self._current_lat = cache.latitude
            self._current_lon = cache.longitude
            self._conv_btn.setEnabled(True)
        else:
            self._coords_lbl.setText("—")
            self._coords_lbl.setStyleSheet("")
            self._current_lat = None
            self._current_lon = None
            self._conv_btn.setEnabled(False)

        # Korrigerede koordinater fra UserNote
        self._corrected_lat = None
        self._corrected_lon = None
        if cache.user_note and cache.user_note.is_corrected:
            self._corrected_lat = cache.user_note.corrected_lat
            self._corrected_lon = cache.user_note.corrected_lon
        self._update_corrected_ui()

        # Placed by / date
        parts = []
        if cache.placed_by:
            parts.append(tr("detail_placed_by", name=cache.placed_by))
        if cache.hidden_date:
            parts.append(tr("detail_hidden_date", date=_format_date(cache.hidden_date)))
        self._placed_lbl.setText("   |   ".join(parts))

        # Description — renderes via QWebEngineView så billeder og CJK-fonte virker
        if cache.long_description:
            if cache.long_desc_html:
                self._set_description(cache.long_description)
            else:
                # Issue #803: plain-text descriptions must be HTML-escaped
                # before being embedded in <pre> — an unescaped stray '<',
                # '>' or '&' (e.g. "N < 5 caches", "R&D") is otherwise
                # misinterpreted as markup instead of being shown literally.
                self._set_description(
                    f"<pre style='white-space:pre-wrap;font-family:sans-serif'>"
                    f"{html.escape(cache.long_description)}</pre>"
                )
        elif cache.short_description:
            if cache.short_desc_html:
                self._set_description(cache.short_description)
            else:
                self._set_description(
                    f"<pre style='white-space:pre-wrap;font-family:sans-serif'>"
                    f"{html.escape(cache.short_description)}</pre>"
                )
        else:
            self._set_description(
                f"<p style='color:{hint_text_color()}'>{tr('detail_no_description')}</p>"
            )

        # Hint — issue #329: geocaching.com leverer hints i klartekst i
        # moderne PQ'er, men ældre GSAK-eksporter kan stadig indeholde ægte
        # ROT13-kodet tekst. split_hint() gætter hvilken er hvilken og vi
        # viser som standard den skjulte udgave (spoiler-beskyttelse) —
        # medmindre brugeren har slået "vis hints decoded som standard" til
        # under Settings (issue #499).
        self._hint_plain, self._hint_cipher = split_hint(cache.encoded_hints or "")
        # Issue #595: [br] is geocaching.com's own "line break" markup, not
        # part of the hint text itself — render it as one, in both the
        # plain and the (still spoiler-hidden) cipher view.
        self._hint_plain = render_hint_breaks(self._hint_plain)
        self._hint_cipher = render_hint_breaks(self._hint_cipher)
        self._hint_decoded = get_settings().default_decode_hints
        if self._hint_decoded:
            self._hint_browser.setPlainText(
                self._hint_plain if self._hint_plain else tr("detail_no_hint")
            )
            self._decode_btn.setText(tr("detail_encode_btn"))
        else:
            self._hint_browser.setPlainText(
                self._hint_cipher if self._hint_cipher else tr("detail_no_hint")
            )
            self._decode_btn.setText(tr("detail_decode_btn"))

        # Personal note
        self._tabs.setTabVisible(6, True)
        self._note_editor.setPlainText(
            (cache.user_note.note or "") if cache.user_note else ""
        )

        # Logs — viser alle (sorteret efter dato, nyeste først)
        self._render_logs(cache)

        # Child waypoints
        self._render_waypoints(cache)

        # Attributes
        self._render_attributes(cache)

        # Trackables
        self._render_trackables(cache)

        # Custom fields
        self._render_custom(cache.gc_code)

    def refresh_custom(self, gc_code: str) -> None:
        """Show the custom values of *gc_code* again if it is the cache shown
        (one was changed elsewhere, e.g. in the cache list, #1241)."""
        if gc_code and gc_code == self._current_gc_code:
            self._render_custom(gc_code)

    def _clear_custom(self) -> None:
        while self._custom_form.rowCount():
            self._custom_form.removeRow(0)

    def _render_custom(self, gc_code: str | None) -> None:
        """The cache's custom fields (#1028), shown as in the cache list;
        the tab is hidden while the database has none. A boolean field is a
        check box that saves a change straight away (#1241), unless its
        value comes from an expression."""
        values = custom_fields.EMPTY_VALUES
        if flags.companion_db and gc_code:
            try:
                values = custom_fields.active_values(codes=[gc_code])
            except Exception:
                logger.warning("detail panel: custom values not loaded", exc_info=True)
        self._clear_custom()
        self._tabs.setTabVisible(self._custom_tab, bool(values.fields))
        if not gc_code or not values.fields:
            return
        for f in values.fields:
            by_expression = values.by_expression(f.name)
            name = QLabel(f"<b>{html.escape(f.name)}</b>")
            value: QWidget
            if toggles_custom(f, by_expression):
                box = QCheckBox()
                box.setChecked(is_true(values.raw(gc_code, f.name)))
                box.toggled.connect(
                    lambda checked, code=gc_code, field=f.name, box=box:
                        self._save_custom_bool(code, field, checked, box))
                value = box
            else:
                text = format_custom_value(f, values.display(gc_code, f.name),
                                           by_expression, grid=False)
                label = QLabel(text)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                value = label
            self._custom_form.addRow(name, value)

    def _save_custom_bool(self, gc_code: str, name: str, checked: bool,
                          box: QCheckBox) -> None:
        """A boolean custom field's check box was clicked (#1241)."""
        try:
            custom_fields.write_active_values(gc_code, {name: checked})
        except (custom_fields.CustomFieldError, custom_fields.CompanionError,
                sqlite3.Error, OSError) as exc:
            logger.warning("detail panel: custom value %s of %s not saved: %s",
                           name, gc_code, exc)
            box.blockSignals(True)
            box.setChecked(not checked)
            box.blockSignals(False)
            QMessageBox.warning(self, tr("warning"), tr("wp_custom_save_failed", error=exc))
            return
        self.custom_values_changed.emit(gc_code)

    def _render_logs(self, cache: Cache) -> None:
        logs = sorted(
            cache.logs,
            key=lambda l: l.log_date or datetime.min,
            reverse=True
        )
        self._tabs.setTabText(2, tr("detail_tab_logs_count", count=len(logs)) if logs else tr("detail_tab_logs"))
        self._render_log_html(logs, found_date=cache.found_date, dnf_date=cache.dnf_date)

    def _render_log_html(self, logs: list, found_date: Optional[datetime] = None,
                         dnf_date: Optional[datetime] = None) -> None:
        if not logs:
            self._log_browser.setPlainText(tr("detail_no_logs"))
            return

        colours = LOG_COLOURS
        settings = get_settings()
        parts = []
        for log in logs:
            colour = colours.get(log.log_type, "#555555")
            # Issue #875: the date the log was most likely written for, read
            # in local time for the user's own logs — the same date the
            # found/DNF date columns show. The stored timestamp is unchanged.
            # Issue #1416: an own log at midnight UTC follows the found / DNF
            # date the importer derived for it (see shown_log_date()).
            if log.log_type in FOUND_LOG_TYPES:
                stored = found_date
            elif log.log_type == "Didn't find it":
                stored = dnf_date
            else:
                stored = None
            log_day = shown_log_date(
                log.log_date,
                own=is_own_log(log.finder_id, log.finder,
                               settings.gc_finder_id, settings.gc_username),
                stored_day=stored.date() if stored else None,
            )
            date_str = format_date(log_day, settings.date_format) if log_day else "?"
            # issue #218 — ingen trunkering: hele logteksten vises (QTextBrowser scroller selv)
            # Logtekst er tredjeparts-indhold: escape først, så kun de
            # markdown-links vi selv genkender bliver til <a> tags
            text = html.escape(log.text or "")
            # issue #219 — markdown-links [tekst](url) gøres til klikbare <a> tags
            text = _convert_markdown_links(text)
            parts.append(
                f'<p><b style="color:{colour}">{html.escape(log.log_type or "")}</b> '
                f'— {html.escape(log.finder or "?")} '
                f'<span style="color:{hint_text_color()}">({date_str})</span><br>'
                f'{text}</p><hr>'
            )

        self._log_browser.setHtml("".join(parts))

    def _render_waypoints(self, cache: Cache) -> None:
        wps = cache.waypoints
        self._current_waypoints = list(wps)
        count = len(wps)
        tab_idx = 3
        self._tabs.setTabText(
            tab_idx,
            tr("detail_tab_waypoints_count", count=count) if count else tr("detail_tab_waypoints"),
        )
        if not wps:
            self._wp_browser.setPlainText(tr("detail_no_waypoints"))
            return
        html = []
        for wp in sorted(wps, key=lambda w: w.prefix or ""):
            if wp.latitude is not None and wp.longitude is not None:
                coords = self._format_coords(wp.latitude, wp.longitude)
            else:
                coords = tr("detail_wp_no_coords")
            name_part = f" — {wp.name}" if wp.name else ""
            html.append(
                f'<p><b>[{wp.prefix}]</b> <b>{wp.wp_type or "?"}</b>{name_part}'
                f'<br><span style="color:{hint_text_color()}">{coords}</span></p>'
            )
            if wp.description:
                html.append(f'<p style="margin-top:2px">{wp.description}</p>')
            if wp.comment:
                html.append(f'<p style="color:#555;margin-top:2px"><i>{wp.comment}</i></p>')
            html.append("<hr>")
        self._wp_browser.setHtml("".join(html))
        if self._tabs.currentIndex() == 3:
            self._emit_waypoint_markers()

    @staticmethod
    def _attribute_name(attr) -> str:
        """Issue #1445: the attribute's name in the UI language, looked up by
        its Groundspeak id — the name stored from the GPX file is English.
        That stored name (or the bare id) only for an id OpenSAK doesn't know."""
        key = _ATTRIBUTE_KEYS.get(attr.attribute_id)
        if key:
            return tr(key)
        return attr.name or str(attr.attribute_id)

    def _render_attributes(self, cache: Cache) -> None:
        attrs = sorted(
            cache.attributes,
            key=lambda a: (not a.is_on, self._attribute_name(a).casefold()),
        )
        tab_idx = 4
        if not attrs:
            self._tabs.setTabText(tab_idx, tr("filter_tab_attributes"))
            self._attr_browser.setPlainText(tr("detail_no_attrs"))
            return
        self._tabs.setTabText(tab_idx, tr("detail_tab_attrs_count", count=len(attrs)))
        if use_attribute_icons():
            self._attr_browser.setHtml(self._attributes_icon_html(attrs))
            return
        parts = []
        for attr in attrs:
            symbol = "✓" if attr.is_on else "✗"
            colour = "#2e7d32" if attr.is_on else "#c62828"
            name = html.escape(self._attribute_name(attr))
            parts.append(
                f'<p><span style="color:{colour};font-weight:bold">{symbol}</span> {name}</p>'
            )
        self._attr_browser.setHtml("".join(parts))

    def _attributes_icon_html(self, attrs) -> str:
        """
        Issue #1445, Official Geocaching icon set: one row per attribute with
        its official icon and name; "no" is the icon with the approved strike
        overlay. The icons are added to the browser's document as image
        resources, drawn at the screen's pixel ratio so they stay sharp.
        """
        from PySide6.QtGui import QTextDocument

        size = TEXT_SIZE_MAP[get_settings().text_size]["grid_icon"] + 4
        ratio = max(1.0, self._attr_browser.devicePixelRatioF())
        doc = self._attr_browser.document()
        rows = []
        for attr in attrs:
            url = f"opensak-attr:{attr.attribute_id}-{int(bool(attr.is_on))}-{size}"
            doc.addResource(
                QTextDocument.ResourceType.ImageResource, QUrl(url),
                get_attribute_image(attr.attribute_id, bool(attr.is_on),
                                    round(size * ratio)),
            )
            name = html.escape(self._attribute_name(attr))
            rows.append(
                f'<tr><td style="padding:2px 8px 2px 0">'
                f'<img src="{url}" width="{size}" height="{size}"/></td>'
                f'<td style="vertical-align:middle">{name}</td></tr>'
            )
        return f'<table cellspacing="0" cellpadding="0">{"".join(rows)}</table>'

    def _render_trackables(self, cache: Cache) -> None:
        # Issue #538/#546: trackables imported via GSAK/GPX, shown with a
        # clickable coord.info link — same short-link redirect already used
        # for the GC-code link at the top of this panel.
        trackables = sorted(cache.trackables, key=lambda t: t.name or "")
        tab_idx = 5
        if not trackables:
            self._tabs.setTabText(tab_idx, tr("col_trackables"))
            self._tb_browser.setPlainText(tr("detail_no_trackables"))
            return
        self._tabs.setTabText(
            tab_idx, tr("detail_tab_trackables_count", count=len(trackables))
        )
        parts = []
        for t in trackables:
            name = html.escape(t.name or "?")
            if t.ref:
                ref = html.escape(t.ref)
                link = f'<a href="https://coord.info/{ref}">{ref}</a>'
                parts.append(f'<p>🐛 {name} ({link})</p>')
            else:
                parts.append(f'<p>🐛 {name}</p>')
        self._tb_browser.setHtml("".join(parts))

    def _on_tab_changed(self, idx: int) -> None:
        if idx == 3:
            self._emit_waypoint_markers()
        else:
            self.waypoints_tab_hidden.emit()

    def _emit_waypoint_markers(self) -> None:
        import json
        data = [
            {"lat": wp.latitude, "lon": wp.longitude,
             "prefix": wp.prefix or "", "wp_type": wp.wp_type or "",
             "name": wp.name or ""}
            for wp in self._current_waypoints
            if wp.latitude is not None and wp.longitude is not None
        ]
        self.waypoints_tab_shown.emit(json.dumps(data))

    def _set_description(self, body: str) -> None:
        """Show *body* in the Description tab. #1361: in Offline mode its
        remote content stays blocked, and the Load images bar is shown,
        unless the user already loaded the images of this cache."""
        from opensak import net
        if self._images_allowed_for != self._current_gc_code:
            self._images_allowed_for = None
        allowed = self._images_allowed_for is not None
        if self._desc_interceptor is not None:
            self._desc_interceptor.allow_remote = allowed
        self._desc_body = body
        self._images_bar.setVisible(
            net.offline_mode() and not allowed and has_remote_content(body))
        self._desc_view.setHtml(_wrap_html(body))

    def _load_images(self) -> None:
        """Load images: show this cache's description with its images."""
        if self._current_gc_code is None:
            return
        self._images_allowed_for = self._current_gc_code
        self._set_description(self._desc_body)

    def _cleanup_webengine(self) -> None:
        """Slet QWebEnginePage før Qt rydder defaultProfile op.
        Kaldes via QApplication.aboutToQuit signalet — skal køre BEFORE
        QWebEngineProfile destrueres for at undgå 'Expect troubles' advarsel."""
        if self._desc_page is None or not isinstance(self._desc_view, QWebEngineView):
            return  # headless/test mode — QTextBrowser, intet at rydde op
        try:
            self._desc_view.setPage(None)  # type: ignore[arg-type]
            self._desc_page.deleteLater()
            # #1361: after the page — deleteLater() events run in order.
            if self._desc_profile is not None:
                self._desc_profile.deleteLater()
        except RuntimeError:
            # Widget er allerede slettet af Qt — intet at gøre
            pass


def _wrap_html(body: str) -> str:
    """Pak beskrivelsens HTML ind i et komplet dokument med korrekt charset og font-fallback."""
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial,
                 'Noto Sans CJK SC', 'WenQuanYi Micro Hei', sans-serif;
    font-size: 13px;
    margin: 8px;
    padding: 0;
  }}
  img {{ max-width: 100%; height: auto; }}
  a {{ color: #1565c0; }}
</style>
</head>
<body>
{body}
</body>
</html>"""
