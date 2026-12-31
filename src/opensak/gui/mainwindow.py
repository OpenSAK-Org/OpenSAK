"""
src/opensak/gui/mainwindow.py — Main application window.
"""

from __future__ import annotations
import logging
import time
from typing import TYPE_CHECKING, Any, Optional, cast
from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QSplitter, QVBoxLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QStatusBar,
    QToolBar, QPushButton, QComboBox, QApplication,
    QSizePolicy, QMessageBox, QWidgetAction, QStackedWidget,
    QProgressDialog, QMenu
)

from opensak.gui.icon import OpenSAKMessageBox as QMessageBox
from opensak.gui.refresh_worker import RefreshWorker
from opensak.db import custom_fields
from opensak.db.database import get_session, db_health_check
from opensak.db.models import Cache
from opensak.filters.engine import (
    FilterSet, SortSpec, apply_filters_auto, get_nearby_caches, effective_coords,
    AvailableFilter, NotFoundFilter, IsOwnerFilter, CacheTypeFilter,
    DifficultyFilter, TerrainFilter
)
from opensak.gui.cache_table import CacheTableView
from opensak.gui.cache_detail import CacheDetailPanel
from opensak.coords import format_coords
from opensak.gui.settings import (
    SPLIT_DESCRIPTION, SPLIT_FORMATS, SPLIT_FULL, SPLIT_LIST, SPLIT_LOGS, SPLIT_LOGS_SHORT,
    SPLIT_MAP, SPLIT_TABS, SPLIT_WAYPOINTS, get_settings, sort_home_points,
)
from opensak.lang import tr
from opensak.gui.theme import hint_style
from opensak.utils.types import GcCode
from opensak.utils.utils import normalize_geocacher_name
from opensak.updater import UpdateCheckWorker, RELEASES_PAGE
from opensak.gui.dialogs.appimage_integration_dialog import maybe_prompt_for_integration

if TYPE_CHECKING:
    from opensak.gui.dialogs.trip_dialog import TripPlannerDialog

logger = logging.getLogger(__name__)

# Issue #674: the name of each split-screen format in the toolbar and menu
_SPLIT_FORMAT_KEYS: dict[str, str] = {
    SPLIT_TABS: "split_format_tabs",
    SPLIT_FULL: "split_format_full",
    SPLIT_MAP: "split_format_map",
    SPLIT_DESCRIPTION: "split_format_description",
    SPLIT_LOGS: "split_format_logs",
    SPLIT_LOGS_SHORT: "split_format_logs_short",
    SPLIT_WAYPOINTS: "detail_tab_waypoints",
    SPLIT_LIST: "split_format_list",
}


class ClickableLabel(QLabel):
    """QLabel der opfører sig som en klikbar knap (issue #270).

    Bruges til de farvede count-felter i InfoBar, så et klik kan filtrere
    cache-listen til den status feltet repræsenterer — ligesom man kan
    klikke på status-tællerne i GSAK's Count panel.
    """

    clicked = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class InfoBar(QFrame):
    """GSAK-style info bar between cache list and detail/map panel (issue #116).

    Shows (left to right):
      Filter name | Total caches in DB | Flagged count | Center point
      ... spacer ...
      Count label:  Found (gul bg)  All-in-filter (neutral)  Inactive (rød bg)  Owned (grøn bg)

    Issue #270: count-felterne matcher nu samme farver som gc_code-kolonnen
    (sort tekst på farvet baggrund, GSAK-style) og er klikbare — et klik
    filtrerer cache-listen til den tilsvarende status, ligesom i GSAK.
    """

    found_clicked    = Signal()
    all_clicked      = Signal()
    inactive_clicked = Signal()
    owned_clicked    = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFrameShadow(QFrame.Shadow.Sunken)
        self.setFixedHeight(24)
        self.setStyleSheet(
            "InfoBar {"
            "  background-color: palette(window);"
            "  border: 1px solid palette(mid);"
            "  padding: 0 2px;"
            "}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(0)

        small = "font-size: 11px;"

        # ── Left side ─────────────────────────────────────────────────────────
        self._filter_lbl = QLabel("")
        self._filter_lbl.setStyleSheet(f"{small} color: palette(text);")
        row.addWidget(self._filter_lbl)

        row.addWidget(self._sep())

        self._total_lbl = QLabel("")
        self._total_lbl.setStyleSheet(small)
        row.addWidget(self._total_lbl)

        row.addWidget(self._sep())

        self._flag_lbl = QLabel("")
        self._flag_lbl.setStyleSheet(small)
        row.addWidget(self._flag_lbl)

        row.addWidget(self._sep())

        self._center_lbl = QLabel("")
        self._center_lbl.setStyleSheet(f"{small} color: palette(text);")
        row.addWidget(self._center_lbl)

        # ── Spacer ────────────────────────────────────────────────────────────
        row.addStretch()

        # ── Right side: color-coded counts (issue #270 — GSAK-farver, klikbare) ─
        count_style = (
            f"{small} font-weight: bold; color: #000000; "
            "padding: 1px 5px; border-radius: 3px;"
        )

        lbl_prefix = QLabel(tr("infobar_count_label"))
        lbl_prefix.setStyleSheet(f"{small} padding: 0 4px;")
        row.addWidget(lbl_prefix)

        self._found_lbl = ClickableLabel("0")
        self._found_lbl.setStyleSheet(f"{count_style} background-color: #f9e79f;")   # gul — fundet
        self._found_lbl.setToolTip(tr("infobar_found_tooltip"))
        row.addWidget(self._found_lbl)

        self._all_lbl = ClickableLabel("0")
        self._all_lbl.setStyleSheet(
            f"{small} font-weight: bold; padding: 1px 5px; color: palette(text);"
        )
        self._all_lbl.setToolTip(tr("infobar_all_tooltip"))
        row.addWidget(self._all_lbl)

        self._inactive_lbl = ClickableLabel("0")
        self._inactive_lbl.setStyleSheet(f"{count_style} background-color: #f1948a;")  # rød — arkiveret/disabled
        self._inactive_lbl.setToolTip(tr("infobar_inactive_tooltip"))
        row.addWidget(self._inactive_lbl)

        self._owned_lbl = ClickableLabel("0")
        self._owned_lbl.setStyleSheet(f"{count_style} background-color: #7dcea0;")   # grøn — egne caches
        self._owned_lbl.setToolTip(tr("infobar_owned_tooltip"))
        row.addWidget(self._owned_lbl)

        self._found_lbl.clicked.connect(self.found_clicked)
        self._all_lbl.clicked.connect(self.all_clicked)
        self._inactive_lbl.clicked.connect(self.inactive_clicked)
        self._owned_lbl.clicked.connect(self.owned_clicked)

    @staticmethod
    def _sep() -> QFrame:
        s = QFrame()
        s.setFrameShape(QFrame.Shape.VLine)
        s.setFrameShadow(QFrame.Shadow.Sunken)
        s.setFixedWidth(16)
        return s

    def update_counts(
        self,
        filter_name: str,
        total_in_db: int,
        flagged: int,
        center_name: str,
        found: int,
        all_in_filter: int,
        inactive: int,
        owned: int,
    ) -> None:
        self._filter_lbl.setText(
            f"{tr('infobar_filter')}: {filter_name}" if filter_name
            else f"{tr('infobar_filter')}: {tr('infobar_filter_none')}"
        )
        self._total_lbl.setText(f"{total_in_db} {tr('infobar_total')}")
        self._flag_lbl.setText(f"🚩 = {flagged}")
        self._center_lbl.setText(
            f"{tr('infobar_center')}: {center_name}" if center_name
            else f"{tr('infobar_center')}: —"
        )
        self._found_lbl.setText(str(found))
        self._all_lbl.setText(str(all_in_filter))
        self._inactive_lbl.setText(str(inactive))
        self._owned_lbl.setText(str(owned))


# Longer macro names are shortened on their Macros toolbar button (#1271).
_MACRO_BUTTON_MAX = 30

# Up to this many caches changed by one macro run are refreshed row by row;
# more trigger a single full reload of the cache list (see end_macro()).
_MACRO_ROW_REFRESH_LIMIT = 50
# opensak.refresh() waits at most this long for the reloaded list.
_MACRO_REFRESH_WAIT_S = 10.0


def _find_line_polygon_filter(filterset: FilterSet):
    """The first LinePolygonFilter in *filterset* (nested sets included),
    or None. The filter dialog builds at most one."""
    from opensak.filters.engine import LinePolygonFilter
    for f in filterset._filters:
        if isinstance(f, LinePolygonFilter):
            return f
        if isinstance(f, FilterSet):
            found = _find_line_polygon_filter(f)
            if found is not None:
                return found
    return None


class MainWindow(QMainWindow):
    # #959: the back-up-on-exit flow. While a backup runs the controller is
    # kept here; once it says "close", the second close skips the prompt.
    _exit_backup: Any = None
    _close_after_exit_backup = False

    def __init__(self):
        super().__init__()
        self.setMinimumSize(800, 500)
        self._current_filterset = FilterSet()
        self._current_sort = SortSpec("name", ascending=True)
        self._active_filter_name = ""
        # #1308: the name shown for a filter that is not a saved profile —
        # a status-bar count click ("Found") or a macro's label. Kept apart
        # from _active_filter_name, which is only ever a saved profile
        # applied as it is, and is what gets stored for the database.
        self._filter_label = ""
        self._trip_planner_win: TripPlannerDialog | None = None
        self._db_count: int = 0
        self._map_maximized: bool = False
        self._pre_maximize_splitter_sizes: list[int] | None = None
        self._pre_maximize_bottom_sizes: list[int] | None = None
        self._map_popped_out: bool = False
        self._map_popout_window = None
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.timeout.connect(self._refresh_cache_list)
        # Issue #740: apply_filters_auto()/cache_table/map_widget ran
        # synchronously on the GUI thread and took 6-9+ seconds on 200k+
        # cache databases with no progress feedback — long enough that
        # Windows (or the user) would treat the app as frozen and force-close
        # it during a database switch. _refresh_generation lets a stale
        # RefreshWorker's result be discarded safely if a newer refresh was
        # requested before it finished (e.g. two quick database switches),
        # without needing to cancel/terminate the older QThread — see
        # RefreshWorker's docstring and _on_refresh_result() below.
        self._refresh_generation: int = 0
        # #1315: generation of a refresh after a bulk action, whose result
        # should offer to clear a filter it left empty (None = no offer).
        self._offer_clear_filter_generation: Optional[int] = None
        self._active_refresh_workers: list[RefreshWorker] = []
        # Start time per refresh generation, for the timing log lines in
        # _on_refresh_result(). Popped when the result (or error) comes back.
        self._refresh_started_at: dict[int, float] = {}
        # GC codes whose data a running Lua macro changed; refreshed in one
        # go by end_macro() instead of once per call.
        self._macro_changed_codes: set[GcCode] = set()
        # A running macro moved caches out of the active database, or added
        # caches to it; the view is reloaded once by end_macro().
        self._macro_caches_removed = False
        self._macro_caches_added = False
        # opensak.select() of a cache the list is still being reloaded for:
        # selected when that reload arrives (_on_refresh_result()).
        self._macro_pending_select: Optional[str] = None
        # Issue #558: the toolbar Where box's expression currently in
        # effect — only set once validated on Enter, so a half-typed
        # expression never leaks into refreshes triggered elsewhere.
        self._where_sql_applied: str = ""
        self._where_error: str | None = None
        self._setup_ui()
        self._setup_menu()
        self._setup_toolbar()
        self._setup_shortcut_registry()
        self._apply_saved_shortcuts()
        self._macro_shortcut_actions: list[QAction] = []
        self._apply_macro_shortcuts()
        self._apply_user_flag_shortcut_defaults()
        self._setup_search_bar()
        self._setup_macro_toolbar()
        self._setup_statusbar()
        self._restore_state()
        self._hide_empty_macro_toolbar()
        self._update_title()
        self._reload_home_combo()
        self._reload_db_combo()
        self.setAcceptDrops(True)
        # Load caches after UI is ready
        QTimer.singleShot(500, self._initial_load)
        # AppImage: engangs-prompt om integration i programmenuen (issue
        # #835). No-op på Windows/macOS/kildekørsel — se appimage.py.
        QTimer.singleShot(1000, self._maybe_offer_appimage_integration)
        # Tjek for opdateringer i baggrunden (5 sek forsinkelse — GUI er klar)
        QTimer.singleShot(5000, self._check_update_background)
        # #1342: macros from OpenSAK-Macros, at most once a day.
        QTimer.singleShot(9000, self._check_macro_updates_background)
        QTimer.singleShot(7000, self._check_setup_complete)

    # ── UI setup ──────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        # ── Main splitter: cache list (top) | info bar + bottom panel (below) ─
        self._splitter = QSplitter(Qt.Orientation.Vertical)
        self._splitter.setObjectName("main_splitter")
        # Issue #577: uden dette kan et træk helt til bunden lade
        # bund-panelet (info bar + detail/map) snappe til 0 px og
        # forsvinde uden nogen vej tilbage. Panelet kan stadig gøres
        # meget lille, men ikke reduceres til ingenting.
        self._splitter.setChildrenCollapsible(False)

        # Top: cache list — fuld bredde
        self._cache_table = CacheTableView()
        self._cache_table.cache_selected.connect(self._on_cache_selected)
        self._cache_table.flags_changed.connect(self._on_flags_changed)
        self._cache_table.sort_changed.connect(self._on_sort_changed)
        self._cache_table.location_updated.connect(self._refresh_cache_list)
        self._cache_table.edit_requested.connect(self._edit_waypoint_from_cache)
        self._cache_table.delete_requested.connect(self._delete_cache)
        self._cache_table.center_point_requested.connect(self._set_cache_as_center)
        self._cache_table.corrected_coords_changed.connect(self._on_corrected_coords_changed)
        self._cache_table.found_status_changed.connect(self._on_found_status_changed)
        self._splitter.addWidget(self._cache_table)

        # Bottom container: info bar (fixed) + horisontal splitter (resizable)
        bottom_container = QWidget()
        self._bottom_container = bottom_container
        bottom_layout = QVBoxLayout(bottom_container)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(0)

        # Info bar (GSAK-style, issue #116)
        self._info_bar = InfoBar()
        self._info_bar.found_clicked.connect(lambda: self._filter_by_status("found"))
        self._info_bar.all_clicked.connect(lambda: self._filter_by_status("all"))
        self._info_bar.inactive_clicked.connect(lambda: self._filter_by_status("inactive"))
        self._info_bar.owned_clicked.connect(lambda: self._filter_by_status("owned"))
        bottom_layout.addWidget(self._info_bar)

        # Horisontal splitter — detaljer til venstre, kort til højre
        self._bottom_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._bottom_splitter.setObjectName("bottom_splitter")
        self._bottom_splitter.setChildrenCollapsible(False)  # issue #577

        self._detail_panel = CacheDetailPanel()
        self._detail_panel.corrected_coords_changed.connect(self._on_corrected_coords_changed)
        # #1241: a boolean custom field switched in one place shows in the other
        self._detail_panel.custom_values_changed.connect(self._cache_table.refresh_custom)
        self._cache_table.custom_value_changed.connect(self._detail_panel.refresh_custom)
        self._bottom_splitter.addWidget(self._detail_panel)

        # Map widget
        from opensak.gui.map_widget import MapWidget
        self._map_widget = MapWidget(draw_button=True, single_cache_button=True)
        self._map_widget.cache_selected.connect(self._on_map_cache_selected)
        self._map_widget.single_cache_toggled.connect(self._on_map_single_cache_toggled)
        self._map_widget.filter_by_shape_requested.connect(self._filter_by_map_shape)
        self._map_widget.set_corrected_requested.connect(self._on_set_corrected_from_map)
        self._map_widget.maximize_requested.connect(self._toggle_maximize_map)
        self._map_widget.popout_requested.connect(self._toggle_popout_map)
        self._detail_panel.waypoints_tab_shown.connect(self._map_widget.show_waypoint_markers)
        self._detail_panel.waypoints_tab_hidden.connect(self._map_widget.clear_waypoint_markers)
        self._map_widget.setMinimumWidth(300)

        # Issue #638 follow-up: disabling the map only ever skipped the
        # cache-marker data load — the map's own base tiles/zoom controls
        # rendered regardless, which looked like a stuck/empty map rather
        # than an intentional off state. A QStackedWidget swaps in a plain
        # placeholder page instead, so "disabled" is visually unambiguous.
        # self._map_widget itself is unchanged and still referenced
        # directly everywhere else in this file (load_caches, pan_to_cache,
        # etc.) — only which page of the stack is currently shown changes.
        self._map_disabled_placeholder = QLabel(tr("map_disabled_placeholder"))
        self._map_disabled_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._map_disabled_placeholder.setWordWrap(True)
        self._map_disabled_placeholder.setStyleSheet(hint_style(font_size=13))
        self._map_disabled_placeholder.setMinimumWidth(300)

        self._map_stack = QStackedWidget()
        self._map_stack.addWidget(self._map_widget)             # index 0
        self._map_stack.addWidget(self._map_disabled_placeholder)  # index 1
        self._bottom_splitter.addWidget(self._map_stack)

        self._bottom_splitter.setSizes([560, 540])

        # Issue #674: the other split-screen formats show the cache as one
        # page (SplitView) in place of the tabs and the map.
        from opensak.gui.split_view import SplitView
        self._split_view = SplitView()
        self._detail_panel.cache_shown.connect(self._split_view.show_cache)
        self._detail_panel.cleared.connect(self._split_view.clear)
        self._bottom_stack = QStackedWidget()
        self._bottom_stack.addWidget(self._bottom_splitter)
        self._bottom_stack.addWidget(self._split_view)
        bottom_layout.addWidget(self._bottom_stack, 1)
        self._split_format = get_settings().split_screen_format
        self._update_map_visibility()

        self._splitter.addWidget(bottom_container)
        self._splitter.setSizes([380, 400])

        main_layout.addWidget(self._splitter)

    def _setup_menu(self) -> None:
        menubar = self.menuBar()

        # ── Fil ───────────────────────────────────────────────────────────────
        file_menu = menubar.addMenu(tr("menu_file"))

        self._act_db_manager = QAction(tr("action_db_manager"), self)
        self._act_db_manager.setShortcut(QKeySequence("Ctrl+D"))
        self._act_db_manager.triggered.connect(self._open_db_manager)
        file_menu.addAction(self._act_db_manager)

        # Issue #953: back up all (or some) databases plus the settings.
        self._act_backup_now = QAction(tr("action_backup_now"), self)
        self._act_backup_now.triggered.connect(self._open_backup_dialog)
        file_menu.addAction(self._act_backup_now)

        # Issue #954: restore databases from a backup (always as new ones).
        self._act_restore_backup = QAction(tr("action_restore_backup"), self)
        self._act_restore_backup.triggered.connect(self._open_restore_dialog)
        file_menu.addAction(self._act_restore_backup)

        file_menu.addSeparator()

        self._act_import = QAction(tr("action_import"), self)
        self._act_import.setShortcut(QKeySequence("Ctrl+I"))
        self._act_import.triggered.connect(self._open_import_dialog)
        file_menu.addAction(self._act_import)

        self._act_gsak_import = QAction(tr("action_gsak_import"), self)
        self._act_gsak_import.triggered.connect(self._open_gsak_import_dialog)
        file_menu.addAction(self._act_gsak_import)

        self._act_pq_email_check = QAction(tr("action_pq_email_check"), self)
        self._act_pq_email_check.triggered.connect(self._open_pq_email_check_dialog)
        file_menu.addAction(self._act_pq_email_check)

        file_menu.addSeparator()

        # ── Export ──────────────────────────────────────────────────────────────
        act_export = QAction(tr("action_export"), self)
        act_export.triggered.connect(self._open_file_export)
        file_menu.addAction(act_export)

        act_kml_export = QAction(tr("action_kml_export"), self)
        act_kml_export.triggered.connect(self._open_kml_export)
        file_menu.addAction(act_kml_export)

        act_poi_export = QAction(tr("action_poi_export"), self)
        act_poi_export.triggered.connect(self._open_poi_export)
        file_menu.addAction(act_poi_export)

        file_menu.addSeparator()

        self._act_quit = QAction(tr("action_quit"), self)
        self._act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        self._act_quit.triggered.connect(self.close)
        file_menu.addAction(self._act_quit)

        # ── Waypoint ──────────────────────────────────────────────────────────
        wp_menu = menubar.addMenu(tr("menu_waypoint"))

        self._act_wp_add = QAction(tr("action_wp_add"), self)
        self._act_wp_add.setShortcut(QKeySequence("Ctrl+N"))
        self._act_wp_add.triggered.connect(self._add_waypoint)
        wp_menu.addAction(self._act_wp_add)

        self._act_wp_edit = QAction(tr("action_wp_edit"), self)
        self._act_wp_edit.setShortcut(QKeySequence("Ctrl+E"))
        self._act_wp_edit.setEnabled(False)
        self._act_wp_edit.triggered.connect(self._edit_waypoint)
        wp_menu.addAction(self._act_wp_edit)

        self._act_wp_delete = QAction(tr("action_wp_delete"), self)
        self._act_wp_delete.setShortcut(QKeySequence("Delete"))
        self._act_wp_delete.setEnabled(False)
        self._act_wp_delete.triggered.connect(self._delete_waypoint)
        wp_menu.addAction(self._act_wp_delete)

        wp_menu.addSeparator()

        act_delete_flagged = QAction(tr("action_delete_flagged"), self)
        act_delete_flagged.triggered.connect(self._delete_flagged_caches)
        wp_menu.addAction(act_delete_flagged)

        act_delete_filtered = QAction(tr("action_delete_filtered"), self)
        act_delete_filtered.triggered.connect(self._delete_filtered_caches)
        wp_menu.addAction(act_delete_filtered)

        wp_menu.addSeparator()

        # Issue #293: bulk user-flag actions — the caches in the active
        # filter, or (the original action) every cache in the database.
        self._user_flags_menu = wp_menu.addMenu(tr("menu_user_flags"))

        # Issue #1314: one key to show only the flagged caches (GSAK's F8).
        # The default shortcuts of these actions are set by
        # _apply_user_flag_shortcut_defaults(), after the macro shortcuts.
        self._act_show_flagged = QAction(tr("action_show_flagged_only"), self)
        self._act_show_flagged.triggered.connect(self._show_flagged_only)
        self._user_flags_menu.addAction(self._act_show_flagged)

        self._user_flags_menu.addSeparator()

        self._act_flag_filtered = QAction(tr("action_flag_filtered"), self)
        self._act_flag_filtered.triggered.connect(lambda: self._set_flag_for_filtered(True))
        self._user_flags_menu.addAction(self._act_flag_filtered)

        self._act_unflag_filtered = QAction(tr("action_unflag_filtered"), self)
        self._act_unflag_filtered.triggered.connect(lambda: self._set_flag_for_filtered(False))
        self._user_flags_menu.addAction(self._act_unflag_filtered)

        self._user_flags_menu.addSeparator()

        self._act_clear_flags = QAction(tr("action_clear_flags"), self)
        self._act_clear_flags.triggered.connect(self._clear_all_flags)
        self._user_flags_menu.addAction(self._act_clear_flags)

        wp_menu.addSeparator()

        act_move_caches = QAction(tr("action_move_caches"), self)
        act_move_caches.triggered.connect(self._open_move_caches_dialog)
        wp_menu.addAction(act_move_caches)

        act_copy_caches = QAction(tr("action_copy_caches"), self)
        act_copy_caches.triggered.connect(self._open_copy_caches_dialog)
        wp_menu.addAction(act_copy_caches)

        from opensak.utils import flags
        if flags.reverse_geocoding:
            wp_menu.addSeparator()

            act_update_location = QAction(tr("action_update_location"), self)
            act_update_location.triggered.connect(self._open_update_location)
            wp_menu.addAction(act_update_location)

            wp_menu.addSeparator()

            act_download_boundaries = QAction(tr("action_download_boundaries"), self)
            act_download_boundaries.triggered.connect(self._open_download_boundaries)
            wp_menu.addAction(act_download_boundaries)

            act_check_boundaries = QAction(tr("action_check_boundaries"), self)
            act_check_boundaries.triggered.connect(self._open_check_boundaries)
            wp_menu.addAction(act_check_boundaries)

        # ── Vis ───────────────────────────────────────────────────────────────
        view_menu = menubar.addMenu(tr("menu_view"))

        self._act_refresh = QAction(tr("action_refresh"), self)
        self._act_refresh.setShortcut(QKeySequence("F5"))
        self._act_refresh.triggered.connect(self._refresh_cache_list)
        view_menu.addAction(self._act_refresh)

        view_menu.addSeparator()

        self._act_filter_menu = QAction(tr("action_filter"), self)
        self._act_filter_menu.setShortcut("Ctrl+F")
        self._act_filter_menu.triggered.connect(self._open_filter_dialog)
        view_menu.addAction(self._act_filter_menu)

        self._act_clear_filter = QAction(tr("action_clear_filter"), self)
        self._act_clear_filter.setShortcut(QKeySequence("Escape"))
        self._act_clear_filter.triggered.connect(self._clear_filter)
        view_menu.addAction(self._act_clear_filter)

        view_menu.addSeparator()

        act_columns = QAction(tr("action_columns"), self)
        act_columns.triggered.connect(self._open_column_chooser)
        view_menu.addAction(act_columns)

        self._act_autofit_columns = QAction(tr("action_autofit_columns"), self)
        self._act_autofit_columns.setShortcut(QKeySequence("Ctrl+Alt+W"))
        self._act_autofit_columns.triggered.connect(self._autofit_columns)
        view_menu.addAction(self._act_autofit_columns)

        view_menu.addSeparator()

        self._act_maximize_map = QAction(tr("action_maximize_map"), self)
        self._act_maximize_map.setShortcut(QKeySequence("F11"))
        self._act_maximize_map.triggered.connect(self._toggle_maximize_map)
        view_menu.addAction(self._act_maximize_map)

        import opensak.utils.flags as flags
        self._act_popout_map = QAction(tr("action_popout_map"), self)
        self._act_popout_map.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self._act_popout_map.triggered.connect(self._toggle_popout_map)
        self._act_popout_map.setVisible(flags.map_popout)
        view_menu.addAction(self._act_popout_map)

        view_menu.addSeparator()

        # Issue #674: split-screen format, also in the toolbar
        split_menu = view_menu.addMenu(tr("action_split_format"))
        split_group = QActionGroup(self)
        self._split_format_actions: dict[str, QAction] = {}
        for fmt in SPLIT_FORMATS:
            act = QAction(tr(_SPLIT_FORMAT_KEYS[fmt]), self)
            act.setCheckable(True)
            act.setChecked(fmt == self._split_format)
            act.triggered.connect(lambda _checked=False, f=fmt: self._set_split_format(f))
            split_group.addAction(act)
            split_menu.addAction(act)
            self._split_format_actions[fmt] = act

        # ── Funktioner ────────────────────────────────────────────────────────
        tools_menu = menubar.addMenu(tr("menu_tools"))

        self._act_settings = QAction(tr("action_settings"), self)
        self._act_settings.setShortcut(QKeySequence("Ctrl+,"))
        # Ctrl+, triggers macOS PreferencesRole auto-assignment, relabeling the action "Preferences".
        self._act_settings.setMenuRole(QAction.MenuRole.NoRole)
        self._act_settings.triggered.connect(self._open_settings)
        tools_menu.addAction(self._act_settings)

        tools_menu.addSeparator()

        act_found_update = QAction(tr("action_found_update"), self)
        act_found_update.triggered.connect(self._open_found_updater)
        tools_menu.addAction(act_found_update)

        # ── GPS ───────────────────────────────────────────────────────────────
        gps_menu = menubar.addMenu("&GPS")

        self._act_gps_export = QAction(tr("action_gps_export"), self)
        self._act_gps_export.setShortcut(QKeySequence("Ctrl+G"))
        self._act_gps_export.triggered.connect(self._open_gps_export)
        gps_menu.addAction(self._act_gps_export)

        self._act_trip_planner = QAction(tr("action_trip_planner"), self)
        self._act_trip_planner.setShortcut(QKeySequence("Ctrl+T"))
        self._act_trip_planner.triggered.connect(self._open_trip_planner)
        gps_menu.addAction(self._act_trip_planner)

        # ── Geocaching Værktøjer ──────────────────────────────────────────────
        gc_tools_menu = menubar.addMenu(tr("menu_gc_tools"))

        self._act_coord_converter = QAction(tr("action_coord_converter"), self)
        self._act_coord_converter.setShortcut(QKeySequence("Ctrl+K"))
        self._act_coord_converter.triggered.connect(self._open_coord_converter)
        gc_tools_menu.addAction(self._act_coord_converter)

        self._act_projection = QAction(tr("action_projection"), self)
        self._act_projection.setShortcut(QKeySequence("Ctrl+P"))
        self._act_projection.triggered.connect(self._open_projection)
        gc_tools_menu.addAction(self._act_projection)

        gc_tools_menu.addSeparator()

        act_checksum = QAction(tr("action_checksum"), self)
        act_checksum.triggered.connect(self._open_checksum)
        gc_tools_menu.addAction(act_checksum)

        act_midpoint = QAction(tr("action_midpoint"), self)
        act_midpoint.triggered.connect(self._open_midpoint)
        gc_tools_menu.addAction(act_midpoint)

        act_dist_bearing = QAction(tr("action_dist_bearing"), self)
        act_dist_bearing.triggered.connect(self._open_dist_bearing)
        gc_tools_menu.addAction(act_dist_bearing)

        # #1028: define the active database's custom fields
        self._custom_fields_sep = gc_tools_menu.addSeparator()
        self._custom_fields_sep.setVisible(flags.companion_db)
        self._act_custom_fields = QAction(tr("action_custom_fields"), self)
        self._act_custom_fields.triggered.connect(self._open_custom_fields)
        self._act_custom_fields.setVisible(flags.companion_db)
        gc_tools_menu.addAction(self._act_custom_fields)

        # ── Macros (Lua) ──────────────────────────────────────────────────────
        macros_menu = menubar.addMenu(tr("menu_macros"))
        # On in every build since v1.22.0; features.json can still turn it off.
        macros_menu.menuAction().setVisible(flags.lua_macros)

        act_run_macro = QAction(tr("action_run_macro"), self)
        act_run_macro.triggered.connect(self._open_macro_dialog)
        macros_menu.addAction(act_run_macro)

        act_macro_manager = QAction(tr("action_macro_manager"), self)
        act_macro_manager.triggered.connect(self._open_macro_manager)
        macros_menu.addAction(act_macro_manager)

        from opensak.macro.examples import list_examples
        examples_menu = macros_menu.addMenu(tr("menu_macro_examples"))
        for name in list_examples():
            act = QAction(name, self)
            act.triggered.connect(lambda _=False, n=name: self._open_macro_example(n))
            examples_menu.addAction(act)
        examples_menu.setEnabled(not examples_menu.isEmpty())

        # #1342: install from the shared macro repository (#1173) in the
        # Macro manager's Browse dialog, which links to it on GitHub.
        macros_menu.addSeparator()
        self._act_browse_macros = QAction(tr("action_browse_macros"), self)
        self._act_browse_macros.triggered.connect(self._browse_macros)
        macros_menu.addAction(self._act_browse_macros)

        # ── Hjælp ─────────────────────────────────────────────────────────────
        help_menu = menubar.addMenu(tr("menu_help"))

        act_about = QAction(tr("action_about"), self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

        act_user_guide = QAction(tr("action_user_guide"), self)
        act_user_guide.triggered.connect(self._open_user_guide)
        help_menu.addAction(act_user_guide)

        # Issue #944: lets users see what changed without relying on the
        # Facebook announcement or on catching the update popup's link
        # (Store/MSIX installs never get that popup — see #874).
        act_changelog = QAction(tr("action_changelog"), self)
        act_changelog.triggered.connect(self._open_changelog)
        help_menu.addAction(act_changelog)

        act_check_update = QAction(tr("action_check_update"), self)
        act_check_update.triggered.connect(self._check_update_manual)
        help_menu.addAction(act_check_update)

        help_menu.addSeparator()

        act_shortcuts = QAction(tr("action_shortcuts"), self)
        act_shortcuts.triggered.connect(self._open_shortcuts)
        help_menu.addAction(act_shortcuts)

        help_menu.addSeparator()

        act_open_log = QAction(tr("action_open_log_file"), self)
        act_open_log.triggered.connect(self._open_log_file)
        help_menu.addAction(act_open_log)

        # Issue #737: previous session's log is preserved via rotation in
        # logger.setup_logging() — see get_previous_log_path(). Lets a
        # crash/freeze from the last session be retrieved after
        # restarting, without hunting the file down manually first.
        act_open_previous_log = QAction(tr("action_open_previous_log_file"), self)
        act_open_previous_log.triggered.connect(self._open_previous_log_file)
        help_menu.addAction(act_open_previous_log)

        # Issue #907: vis alle steder OpenSAK gemmer data, så brugeren selv
        # kan finde/rydde op i dem (fx rester efter en afinstallation).
        act_file_locations = QAction(tr("action_file_locations"), self)
        act_file_locations.triggered.connect(self._open_file_locations)
        help_menu.addAction(act_file_locations)

        help_menu.addSeparator()

        # Issue #1230: where other users are. Users who came through GitHub
        # or the GSAK forum may never hear of the Facebook group, and some
        # aren't on Facebook at all, so all channels are offered together.
        from opensak.utils.community import COMMUNITY_LINKS
        self._community_menu = QMenu(tr("menu_community"), self)
        for key, url in COMMUNITY_LINKS:
            act = QAction(tr(key), self)
            act.triggered.connect(lambda _=False, u=url: self._open_community_link(u))
            self._community_menu.addAction(act)
        help_menu.addMenu(self._community_menu)

        act_support = QAction(tr("action_support_opensak"), self)
        act_support.triggered.connect(self._open_support_page)
        help_menu.addAction(act_support)

        # ── Vis-dropdown i menulinjen ─────────────────────────────────────────
        menubar.addSeparator()

        # Aktivt filter label
        self._filter_lbl = QLabel("")
        self._filter_lbl.setStyleSheet("color: #e65100; font-style: italic; padding: 0 4px;")
        filter_lbl_action = QWidgetAction(self)
        filter_lbl_action.setDefaultWidget(self._filter_lbl)
        menubar.addAction(filter_lbl_action)

        # Cache-tæller (højrejusteret via spacer)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        spacer_action = QWidgetAction(self)
        spacer_action.setDefaultWidget(spacer)
        menubar.addAction(spacer_action)

        self._count_lbl = QLabel(tr("count_caches", count=0))
        self._count_lbl.setStyleSheet("color: palette(mid); padding: 0 8px;")
        count_action = QWidgetAction(self)
        count_action.setDefaultWidget(self._count_lbl)
        menubar.addAction(count_action)

    def _setup_toolbar(self) -> None:
        tb = QToolBar(tr("toolbar_context_menu"))
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(tb)

        # Databaser
        self._act_db_manager.setText(tr("action_db_manager"))
        self._act_db_manager.setToolTip(tr("action_db_manager") + " (Ctrl+D)")
        tb.addAction(self._act_db_manager)

        self._db_combo = QComboBox()
        self._db_combo.setMinimumWidth(140)
        self._db_combo.setMaximumWidth(220)
        self._db_combo.setToolTip(tr("toolbar_db_combo_tooltip"))
        self._db_combo.currentIndexChanged.connect(self._on_db_combo_changed)
        db_combo_action = QWidgetAction(self)
        db_combo_action.setDefaultWidget(self._db_combo)
        tb.addAction(db_combo_action)

        # Importer
        self._act_import.setText(tr("action_import"))
        self._act_import.setToolTip(tr("action_import") + " (Ctrl+I)")
        tb.addAction(self._act_import)

        tb.addSeparator()

        # Opdater
        refresh_act = QAction(f"⟳  {tr('toolbar_refresh')}", self)
        refresh_act.setToolTip(tr("toolbar_refresh") + " (F5)")
        refresh_act.triggered.connect(self._refresh_cache_list)
        tb.addAction(refresh_act)

        tb.addSeparator()

        # Filter
        self._act_filter = QAction(f"🔍  {tr('toolbar_filter')}", self)
        # Bemærk: INGEN setShortcut() her. _act_filter_menu (View-menuen)
        # ejer Ctrl+F. To QAction'er med identisk genvej på samme vindue
        # giver en "ambiguous shortcut" i Qt, som stille ignoreres — det
        # var årsagen til issue #678 (Ctrl+F virkede slet ikke). Genvejen
        # virker stadig globalt i vinduet via _act_filter_menu, uanset
        # hvilket widget der har fokus (standard WindowShortcut-context).
        self._act_filter.setToolTip(tr("toolbar_filter") + " (Ctrl+F)")
        self._act_filter.triggered.connect(self._open_filter_dialog)
        tb.addAction(self._act_filter)

        # Nulstil filter — rød knap når aktiv, grå når inaktiv
        self._btn_clear_filter = QPushButton("✕")
        self._btn_clear_filter.setToolTip(tr("toolbar_clear_filter"))
        self._btn_clear_filter.setFixedSize(26, 26)
        self._btn_clear_filter.setFlat(True)
        self._btn_clear_filter.clicked.connect(self._clear_filter)
        self._set_clear_filter_active(False)
        clear_filter_action = QWidgetAction(self)
        clear_filter_action.setDefaultWidget(self._btn_clear_filter)
        tb.addAction(clear_filter_action)

        # Filter-profil dropdown
        self._filter_profile_combo = QComboBox()
        self._filter_profile_combo.setMinimumWidth(140)
        self._filter_profile_combo.setMaximumWidth(200)
        self._filter_profile_combo.setToolTip(tr("toolbar_filter_combo_tooltip"))
        self._filter_profile_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents
        )
        filter_combo_action = QWidgetAction(self)
        filter_combo_action.setDefaultWidget(self._filter_profile_combo)
        tb.addAction(filter_combo_action)
        # issue #553: use activated() rather than currentIndexChanged(). A
        # status-bar click (_filter_by_status) sets a filter whose label
        # doesn't match any saved profile, so _populate_filter_profile_combo()
        # falls back to visually showing "None" (index 0) while a filter is
        # still active behind the scenes. If the user then explicitly picks
        # "None" from the dropdown, the index doesn't change (it's already 0),
        # so currentIndexChanged never fires and the filter is never cleared.
        # activated() fires on every user selection regardless of whether the
        # index actually changed, and — unlike currentIndexChanged — it is
        # never emitted by our own programmatic setCurrentIndex() calls, so
        # no blockSignals() workaround is needed here.
        self._filter_profile_combo.activated.connect(
            self._on_filter_profile_combo_changed
        )
        self._populate_filter_profile_combo()

        # Vis-dropdown (issue #681: flyttet hertil fra menulinjen — en
        # QWidgetAction/QComboBox placeret direkte på QMenuBar render'er
        # upålideligt på Windows' native menulinje-styling og var derfor
        # usynlig for brugere på Windows, selvom den fungerede fint på
        # Linux. Værktøjslinjen har ikke dette problem, jf. filter-profil-
        # dropdownen ovenfor som allerede sad her uden problemer.)
        self._quick_filter = QComboBox()
        self._quick_filter.setFixedWidth(140)
        self._quick_filter.addItems([
            tr("quick_all"),
            tr("quick_not_found"),
            tr("quick_found"),
            tr("quick_available"),
            tr("quick_traditional_easy"),
            tr("quick_archived"),
        ])
        self._quick_filter.currentIndexChanged.connect(self._on_quick_filter_changed)
        quick_filter_action = QWidgetAction(self)
        quick_filter_action.setDefaultWidget(self._quick_filter)
        tb.addAction(quick_filter_action)

        tb.addSeparator()

        # ── Issue #607: Column Views — hurtig-skift dropdown, magen til
        # filter-profil-dropdown'en ovenfor. "Vælg kolonner…"-dialogen (View-
        # menuen) kan stadig bruges til at gemme/slette/sætte standard-view;
        # denne combo anvender blot et allerede gemt view øjeblikkeligt på
        # den aktive database, uden at åbne dialogen.
        self._act_columns = QAction(f"▦  {tr('toolbar_columns')}", self)
        self._act_columns.setToolTip(tr("column_dialog_title"))
        self._act_columns.triggered.connect(self._open_column_chooser)
        tb.addAction(self._act_columns)

        self._column_view_combo = QComboBox()
        self._column_view_combo.setMinimumWidth(140)
        self._column_view_combo.setMaximumWidth(200)
        self._column_view_combo.setToolTip(tr("toolbar_column_view_combo_tooltip"))
        self._column_view_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents
        )
        column_view_combo_action = QWidgetAction(self)
        column_view_combo_action.setDefaultWidget(self._column_view_combo)
        tb.addAction(column_view_combo_action)
        # activated() (ikke currentIndexChanged()) — samme begrundelse som
        # filter-profil-comboen ovenfor: skal fyre uanset om index reelt
        # ændrer sig, og fyrer aldrig ved vores egne setCurrentIndex()-kald.
        self._column_view_combo.activated.connect(
            self._on_column_view_combo_changed
        )
        self._populate_column_view_combo()

        tb.addSeparator()

        # GPS
        gps_act = QAction(f"📤  {tr('gps_dialog_title')}", self)
        gps_act.setToolTip(tr("gps_dialog_title") + " (Ctrl+G)")
        gps_act.triggered.connect(self._open_gps_export)
        tb.addAction(gps_act)

        tb.addSeparator()

        # Turplanlægger
        trip_act = QAction(f"🗺️  {tr('toolbar_trip')}", self)
        trip_act.setToolTip(tr("toolbar_trip_tooltip") + " (Ctrl+T)")
        trip_act.triggered.connect(self._open_trip_planner)
        tb.addAction(trip_act)

        tb.addSeparator()

        # Hjem-dropdown
        self._home_combo = QComboBox()
        self._home_combo.setMinimumWidth(130)
        self._home_combo.setMaximumWidth(180)
        self._home_combo.setToolTip(tr("toolbar_home_combo_tooltip"))
        self._home_combo.currentIndexChanged.connect(self._on_home_changed)
        home_combo_action = QWidgetAction(self)
        home_combo_action.setDefaultWidget(self._home_combo)
        tb.addAction(home_combo_action)

        home_act = QAction("⌂", self)
        home_act.setToolTip(tr("toolbar_home_tooltip"))
        home_act.triggered.connect(lambda: self._map_widget.pan_to_home())
        tb.addAction(home_act)

        tb.addSeparator()

        # Issue #674: split-screen format
        self._split_format_combo = QComboBox()
        self._split_format_combo.setToolTip(tr("toolbar_split_format_tooltip"))
        self._split_format_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents
        )
        for fmt in SPLIT_FORMATS:
            self._split_format_combo.addItem(tr(_SPLIT_FORMAT_KEYS[fmt]), fmt)
        self._split_format_combo.setCurrentIndex(SPLIT_FORMATS.index(self._split_format))
        self._split_format_combo.activated.connect(
            lambda idx: self._set_split_format(SPLIT_FORMATS[idx])
        )
        split_format_action = QWidgetAction(self)
        split_format_action.setDefaultWidget(self._split_format_combo)
        tb.addAction(split_format_action)

        # Maksimér kort
        self._act_tb_maximize_map = QAction("⛶", self)
        self._act_tb_maximize_map.setToolTip(tr("toolbar_maximize_map_tooltip"))
        self._act_tb_maximize_map.triggered.connect(self._toggle_maximize_map)
        tb.addAction(self._act_tb_maximize_map)

        # Pop-out kort (feature-gated)
        import opensak.utils.flags as flags
        self._act_tb_popout_map = QAction("⧉", self)
        self._act_tb_popout_map.setToolTip(tr("toolbar_popout_map_tooltip"))
        self._act_tb_popout_map.triggered.connect(self._toggle_popout_map)
        self._act_tb_popout_map.setVisible(flags.map_popout)
        tb.addAction(self._act_tb_popout_map)

        # Indstillinger — kun ikon
        settings_act = QAction("⚙", self)
        settings_act.setToolTip(tr("action_settings").replace("&", "").replace("…", ""))
        settings_act.triggered.connect(self._open_settings)
        tb.addAction(settings_act)

    def _setup_search_bar(self) -> None:
        """Søgelinje på linje 3 under primær toolbar — højrejusteret via HBoxLayout.

        Søgelinjen tvinges altid synlig fordi:
        - Den indeholder essentielle søgefelter (GC code, Name)
        - Qt gemmer toolbar-synlighed i QSettings, så et utilsigtet højreklik-
          uncheck ville skjule den permanent for brugeren
        - Den er planlagt til at indeholde flere felter (status, hurtig-nav)
        """
        from PySide6.QtWidgets import (
            QToolBar, QLabel, QLineEdit, QWidgetAction, QWidget, QSizePolicy, QHBoxLayout
        )
        sb = QToolBar(tr("search"))
        sb.setObjectName("search_toolbar")
        self._search_toolbar = sb
        sb.setMovable(False)
        # Issue #86 follow-up: forhindre at brugeren skjuler søgelinjen via
        # højreklik-menu på toolbar-området. toggleViewAction() er den action
        # Qt bruger i toolbar-kontekstmenuen — ved at deaktivere den fjerner
        # vi muligheden for at skjule søgelinjen utilsigtet.
        sb.toggleViewAction().setEnabled(False)
        sb.toggleViewAction().setVisible(False)
        self.addToolBarBreak()
        self.addToolBar(sb)
        # Tving synlig — overskriver evt. gemt QSettings-state hvor en bruger
        # tidligere har skjult toolbar'en
        sb.setVisible(True)

        # Container-widget med HBoxLayout — spacer skubber felterne til højre
        container = QWidget()
        container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 8, 0)
        row.setSpacing(4)

        # GC-nummer label + felt
        gc_lbl = QLabel(tr("search_gc_label") + ":")
        gc_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        row.addWidget(gc_lbl)

        self._search_gc = QLineEdit()
        self._search_gc.setPlaceholderText("GC12345")  # i18n: ignore — GC code example
        self._search_gc.setFixedWidth(110)
        self._search_gc.setClearButtonEnabled(True)
        self._search_gc.textChanged.connect(self._on_search_changed)
        row.addWidget(self._search_gc)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        row.addWidget(sep)

        # Navn label + felt
        name_lbl = QLabel(tr("col_name") + ":")
        name_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        row.addWidget(name_lbl)

        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText(tr("search_placeholder"))
        self._search_box.setFixedWidth(220)
        self._search_box.setClearButtonEnabled(True)
        self._search_box.textChanged.connect(self._on_search_changed)
        row.addWidget(self._search_box)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.VLine)
        sep2.setFrameShadow(QFrame.Shadow.Sunken)
        row.addWidget(sep2)

        # Quick "Where" box (issue #558) — GSAK-style editable combo with
        # history; same SQL syntax as the Where tab in the filter dialog.
        where_lbl = QLabel(tr("search_where_label") + ":")
        where_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        row.addWidget(where_lbl)

        self._where_combo = QComboBox()
        self._where_combo.setEditable(True)
        # History is managed by _remember_where(), not by Qt's own insert.
        self._where_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        # No inline autocompletion — Enter must apply exactly what was typed
        # (e.g. "distance < 1" must not silently become "distance < 10").
        self._where_combo.setCompleter(None)  # type: ignore[arg-type]  # Qt: None disables
        self._where_combo.setFixedWidth(260)
        self._where_combo.setToolTip(tr("search_where_tooltip"))
        self._where_combo.addItems(get_settings().quick_where_history)
        self._where_combo.setCurrentIndex(-1)
        where_edit = cast(QLineEdit, self._where_combo.lineEdit())
        where_edit.setPlaceholderText(tr("search_where_placeholder"))
        where_edit.setClearButtonEnabled(True)
        where_edit.returnPressed.connect(self._apply_quick_where)
        self._where_combo.activated.connect(lambda _idx: self._apply_quick_where())
        self._where_combo.editTextChanged.connect(self._on_where_text_changed)
        row.addWidget(self._where_combo)

        where_info_btn = QPushButton("ⓘ")
        where_info_btn.setFlat(True)
        where_info_btn.setFixedWidth(26)
        where_info_btn.setToolTip(tr("filter_where_info_tooltip"))
        where_info_btn.clicked.connect(self._show_where_info)
        row.addWidget(where_info_btn)

        # Spacer — skubber felterne til venstre (issue #125)
        row.addStretch()

        container_action = QWidgetAction(self)
        container_action.setDefaultWidget(container)
        sb.addAction(container_action)

    def _setup_statusbar(self) -> None:
        self._statusbar = QStatusBar()
        self.setStatusBar(self._statusbar)
        self._statusbar.showMessage(tr("status_ready"))

    # ── State save/restore ────────────────────────────────────────────────────

    def _restore_state(self) -> None:
        s = get_settings()
        if s.window_geometry:
            self.restoreGeometry(s.window_geometry)
        if s.window_state:
            # Version 2: toolbar-rækkefølge ændret (Filter før GPS/Trip Planner).
            # Hvis gemt state er fra en ældre version ignoreres den automatisk,
            # så toolbar-layoutet altid er korrekt efter en opgradering.
            self.restoreState(s.window_state, 2)
        self._load_sort_for_active_db()

        # Gendan splitter-størrelser som procentandele af vinduets størrelse.
        # Vi gemmer ratios (0.0–1.0) i stedet for absolutte pixels, så
        # layoutet ser fornuftigt ud uanset skærmopløsning (issue #62).
        QTimer.singleShot(0, self._restore_splitter_ratios)

    def _update_title(self) -> None:
        """Opdatér vinduestitel med aktiv database navn og versionsnummer."""
        from opensak import __version__
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        if manager.active:
            self.setWindowTitle(
                tr("window_title_with_db", db_name=manager.active.name) + f"  v{__version__}"
            )
        else:
            self.setWindowTitle(tr("window_title") + f"  v{__version__}")

    def _open_db_manager(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.database_dialog import DatabaseManagerDialog
        dlg = DatabaseManagerDialog(self)
        dlg.database_switched.connect(self._on_database_switched)
        dlg.database_renamed.connect(self._on_database_renamed)
        dlg.exec()
        # #1232: the dialog only signals a switch or a rename, but deleting,
        # removing from the list, opening, scanning the folder, copying and
        # moving change the list too: the toolbar dropdown must show it.
        self._reload_db_combo()

    def _open_custom_fields(self) -> None:
        """Tools → Custom fields… (#1028): define the active database's fields."""
        from opensak.db.manager import get_db_manager
        from opensak.gui.dialogs.custom_fields_dialog import CustomFieldsDialog
        active = get_db_manager().active
        if active is None:
            return
        dlg = CustomFieldsDialog(active.path, active.name, self)
        dlg.fields_changed.connect(self._on_custom_fields_changed)
        dlg.exec()

    def _on_custom_fields_changed(self, renames: list) -> None:
        """Fields were defined, changed or deleted: renamed fields keep their
        column in the cache list, and the list shows the new definitions."""
        from opensak.gui.dialogs.column_dialog import (
            custom_column_id, get_column_widths, get_visible_columns,
            set_column_widths, set_visible_columns,
        )
        if renames:
            visible, widths = list(get_visible_columns()), dict(get_column_widths())
            for old, new in renames:
                old_id, new_id = custom_column_id(old), custom_column_id(new)
                visible = [new_id if c == old_id else c for c in visible]
                if old_id in widths:
                    widths[new_id] = widths.pop(old_id)
            set_visible_columns(visible)
            set_column_widths(widths)
        self._cache_table.reload_columns()
        self._cache_table._model.reload_custom()
        current = self._cache_table.selected_cache()
        if current is not None:
            self._on_found_status_changed(current.gc_code)

    def _open_backup_dialog(self) -> None:
        """File → Back up now… (issue #953)."""
        from opensak.gui.dialogs.backup_dialog import BackupDialog
        BackupDialog(self).exec()

    def _open_restore_dialog(self) -> None:
        """File → Restore from backup… (issue #954)."""
        # Restoring may switch the active database, so it's blocked while the
        # trip planner is active, exactly like the database manager.
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.restore_dialog import RestoreDialog
        dlg = RestoreDialog(self)
        dlg.database_switched.connect(self._on_database_switched)
        dlg.databases_added.connect(self._reload_db_combo)
        # #987: after a settings restore the user may choose to close now;
        # the restore is applied at the next start. Closed once the dialog
        # is gone, through the normal close path (back-up-on-exit included).
        close_requested = []
        dlg.close_app_requested.connect(lambda: close_requested.append(True))
        dlg.exec()
        if close_requested:
            QTimer.singleShot(0, self.close)

    def _on_database_renamed(self, db_info) -> None:
        """
        Kaldes når en database omdøbes i Manage Databases-dialogen (#539).

        En omdøbning skifter ikke hvilken database der vises/redigeres —
        kun dens navn — så vi genindlæser bevidst kun toolbar-dropdown'en
        og vinduestitlen (begge viser database-navnet), i modsætning til
        _on_database_switched som også nulstiller detaljepanel, kort m.v.
        """
        self._reload_db_combo()
        self._update_title()

    def _on_database_switched(self, db_info) -> None:
        """Kaldes når brugeren skifter aktiv database."""
        self._update_title()
        self._reload_db_combo()
        self._detail_panel.clear()
        self._load_sort_for_active_db()
        self._reload_home_combo()
        # Den nye database kan have manglende/forældede distancer — fx et
        # andet hjemmepunkt gemt per database, eller en database som
        # GSAK-backup-importen fyldte, hvis GsakImportWorker ikke nåede at
        # genberegne den i baggrunden (det gør den normalt — dette er kun
        # et sikkerhedsnet). Samme billige tjek som ved opstart (issue
        # #579), så et skift normalt ikke koster en fuld genberegning.
        s = get_settings()
        if s.home_lat and s.home_lon:
            from opensak.db.database import recalculate_distances, distances_up_to_date
            if not distances_up_to_date(s.home_lat, s.home_lon):
                recalculate_distances(s.home_lat, s.home_lon)
        # The rows still loaded in the table belong to the previous database.
        # Empty the table before switching to the new database's columns: if
        # the new database shows the Hints/Notes column and the old rows are
        # LightweightCache (the fast path used when the old database had
        # those columns off), the very next repaint crashed with
        # AttributeError (encoded_hints). The real rows are fetched by
        # _refresh_cache_list (via reload_map below), with the new columns.
        self._cache_table.load_caches([], custom_fields.EMPTY_VALUES)
        # Genindlæs kolonner for den nye database (issue #199)
        self._cache_table.reload_columns()
        # Issue #607 (opfølgning): genindlæs comboen for den nye database —
        # den viser nu automatisk navnet på et gemt view, hvis databasens
        # nuværende kolonneopsætning matcher det byte-for-byte, i stedet for
        # altid at nulstille til "(Ingen)". Dette er stadig ikke en
        # vedvarende, gemt kobling (ingen "følg dette view"-tilstand) — det
        # er blot en frisk sammenligning hver gang.
        if hasattr(self, "_column_view_combo"):
            self._populate_column_view_combo()
        # Reload kort med aktuel lokation for denne DB
        self._map_widget.reload_map(self._refresh_cache_list)
        self._statusbar.showMessage(
            tr("status_db_name", db_name=db_info.name), 4000
        )
        # Issue #549: opening the database may just have migrated it.
        self.show_premigration_backup_notices()

    def show_companion_notices(self) -> None:
        """
        Tell the user about companion databases (#1034) that opening a
        database could not use: a damaged one (moved aside), one of another
        database, or one from a newer OpenSAK. A no-op when there are none.
        """
        from opensak.db import companion
        notices = companion.take_notices()
        if not notices:
            return
        keys = {
            companion.NOTICE_CORRUPT: "companion_corrupt_msg",
            companion.NOTICE_FOREIGN: "companion_foreign_msg",
            companion.NOTICE_NEWER: "companion_newer_msg",
        }
        text = "\n\n".join(
            tr(keys[n.kind], file=n.db_path.name, path=str(n.path))
            for n in notices if n.kind in keys
        )
        if text:
            QMessageBox.warning(self, tr("companion_notice_title"), text)

    def show_premigration_backup_notices(self) -> None:
        """
        Tell the user about databases that were backed up before a schema
        migration (issue #549), so the backup isn't a silent background
        action they never find out about. Called after startup and after
        switching databases; a no-op when no backup was made.

        Also shows what opening the database found about its companion
        database (#1034, show_companion_notices()).
        """
        self.show_companion_notices()
        from opensak.backup.premigration import take_notices
        notices = take_notices()
        if not notices:
            return
        text = "\n\n".join(
            tr("premigration_backup_msg",
               file=n.db_path.name, path=str(n.backup_path))
            for n in notices
        )
        # The other databases in the list are most likely just as old —
        # offer to back up and update them all now, instead of one dialog
        # each time the user switches to one of them.
        from opensak.db.database import needs_migration
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        active = manager.active_path
        pending = [
            db for db in manager.databases
            if db.path != active and db.exists and needs_migration(db.path)
        ]
        if not pending:
            QMessageBox.information(self, tr("premigration_backup_title"), text)
            return
        text += "\n\n" + tr("premigration_apply_all_question", count=len(pending))
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setWindowTitle(tr("premigration_backup_title"))
        msg.setText(text)
        btn_all = msg.addButton(
            tr("premigration_apply_all_btn", count=len(pending)),
            QMessageBox.ButtonRole.AcceptRole,
        )
        btn_ok = msg.addButton(QMessageBox.StandardButton.Ok)
        msg.setDefaultButton(btn_ok)
        msg.exec()
        if msg.clickedButton() is btn_all:
            self._migrate_other_databases(pending)

    def _migrate_other_databases(self, pending: list) -> None:
        """
        Back up and update the *pending* databases to the current schema
        ("Apply to all databases"). Each one is opened on a private engine,
        so the active database stays selected throughout.
        """
        from opensak.backup.premigration import take_notices
        from opensak.db.database import migrate_databases, set_progress_callback
        progress = QProgressDialog(
            tr("premigration_apply_all_progress"), "", 0, len(pending), self
        )
        progress.setWindowTitle(tr("premigration_backup_title"))
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        failed = []
        current = ""

        def _step(step: str) -> None:
            # #1033: the VACUUM after the update can take a while.
            if step == "compacting":
                progress.setLabelText(current + "\n" + tr("db_progress_compacting"))
                QApplication.processEvents()

        set_progress_callback(_step)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for i, db in enumerate(pending):
                current = tr("premigration_apply_all_progress_db", name=db.name)
                progress.setLabelText(current)
                progress.setValue(i)
                QApplication.processEvents()
                failed += migrate_databases([db.path])
            progress.setValue(len(pending))
        finally:
            set_progress_callback(None)
            QApplication.restoreOverrideCursor()
            progress.close()

        names = {db.path: db.name for db in pending}
        parts = [
            tr("premigration_apply_all_done", count=len(pending) - len(failed))
        ]
        backups = take_notices()
        details = ""
        if backups:
            # With many databases the full per-file list made the box taller
            # than the screen, pushing the OK button out of reach. Show only
            # the backup folder(s) here and the full list under
            # "Show Details...", which scrolls.
            folders = dict.fromkeys(str(n.backup_path.parent) for n in backups)
            parts.append(
                tr("premigration_apply_all_backups") + "\n" + "\n".join(folders)
            )
            details = "\n".join(
                f"{names.get(n.db_path, n.db_path.name)}: {n.backup_path}"
                for n in backups
            )
        if failed:
            parts.append(tr("premigration_apply_all_failed") + "\n" + "\n".join(
                f"{names.get(path, path.name)}: {err}" for path, err in failed
            ))
        msg = QMessageBox(self)
        msg.setIcon(
            QMessageBox.Icon.Warning if failed else QMessageBox.Icon.Information
        )
        msg.setWindowTitle(tr("premigration_backup_title"))
        msg.setText("\n\n".join(parts))
        if details:
            msg.setDetailedText(details)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.exec()

    def show_database_fallback_notice(self) -> None:
        """
        Issue #1045: tell the user, once the window is up, that the last
        active database was unavailable at startup and which database was
        opened instead. A no-op when startup didn't have to fall back.
        """
        from opensak.db.manager import get_db_manager
        fallback = get_db_manager().take_startup_fallback()
        if fallback is None:
            return
        missing, used = fallback
        QMessageBox.warning(
            self, tr("db_unavailable_title"),
            tr("db_unavailable_fallback_msg", name=missing.name,
               path=str(missing.path), fallback=used.name),
        )

    def show_settings_restore_notice(self, result: str) -> None:
        """
        #987: tell the user, once the window is up, that the settings chosen
        for restore in the last run were applied at this start — or not.
        """
        from opensak.backup.settings_restore import APPLIED
        if result == APPLIED:
            QMessageBox.information(
                self, tr("restore_settings_title"), tr("restore_settings_applied")
            )
        else:
            QMessageBox.warning(
                self, tr("restore_settings_title"), tr("restore_settings_apply_failed")
            )

    def _reload_db_combo(self) -> None:
        """Genindlæs database-dropdown fra manager."""
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        self._db_combo.blockSignals(True)
        self._db_combo.clear()
        databases = manager.databases
        if not databases:
            self._db_combo.addItem(tr("toolbar_db_no_databases"), None)
        else:
            for db in databases:
                self._db_combo.addItem(db.name, db)
            for i in range(self._db_combo.count()):
                if self._db_combo.itemData(i) == manager.active:
                    self._db_combo.setCurrentIndex(i)
                    break
        self._db_combo.blockSignals(False)

    def _on_db_combo_changed(self, index: int) -> None:
        """Skift aktiv database fra dropdown uden at åbne dialogen."""
        from opensak.db.manager import get_db_manager
        db = self._db_combo.itemData(index)
        if not db:
            return
        manager = get_db_manager()
        if db == manager.active:
            return
        try:
            manager.switch_to(db)
        except Exception as e:
            # Issue #738: show the failure instead of leaving the app
            # looking frozen, and reset the dropdown back to the still-
            # active database — switch_to() only updates manager.active
            # on success, so _reload_db_combo() correctly re-selects the
            # previous one rather than showing the failed switch as if it
            # had gone through.
            self._reload_db_combo()
            QMessageBox.critical(
                self, tr("db_err_switch_failed_title"),
                tr("db_err_switch_failed", name=db.name, error=str(e)),
            )
            return
        self._on_database_switched(db)

    # Under denne pixel-grænse regnes en gendannet splitter-side som
    # (tilnærmelsesvis) kollapset (issue #577). Bruges kun som et
    # sikkerhedsnet ved genindlæsning af en gemt ratio — selve trækket
    # forhindres allerede af setChildrenCollapsible(False) i _setup_ui.
    _MIN_SPLIT_PANE = 40

    def _restore_splitter_ratios(self) -> None:
        """Gendan splitter-størrelser fra gemte procentandele (issue #62).

        Ratios gemmes som floats (0.0–1.0) så layoutet skalerer korrekt
        på tværs af skærmopløsninger og platforme.

        Issue #577: en ratio gemt før denne rettelse (eller på anden
        vis presset mod en yderkant) kan svare til et helt eller næsten
        helt kollapset panel. I stedet for at gengive en evigt
        usynlig/fastlåst tilstand nulstiller vi til default-fordelingen,
        hvis nogen af siderne ville blive mindre end _MIN_SPLIT_PANE.
        """
        s = get_settings()
        if self._split_format == SPLIT_LIST:
            return  # only the info bar is below the list (#674)
        total_v = self._splitter.height()
        ratio_v = s.splitter_ratio_top
        if total_v > 10:
            top = int(total_v * ratio_v)
            bottom = total_v - top
            if top < self._MIN_SPLIT_PANE or bottom < self._MIN_SPLIT_PANE:
                self._splitter.setSizes([380, 400])
                s.splitter_ratio_top = 380 / 780
            else:
                self._splitter.setSizes([top, bottom])
        else:
            self._splitter.setSizes([380, 400])

        self._restore_bottom_ratio()

    def _restore_bottom_ratio(self) -> None:
        """The horizontal part: detail panel and map. Only the tabs format
        shows both (#674); the ratio is applied when it is chosen again."""
        if self._split_format != SPLIT_TABS:
            return
        s = get_settings()
        total_h = self._bottom_splitter.width()
        ratio_h = s.bottom_splitter_ratio_left
        if total_h > 10:
            left = int(total_h * ratio_h)
            right = total_h - left
            if left < self._MIN_SPLIT_PANE or right < self._MIN_SPLIT_PANE:
                self._bottom_splitter.setSizes([560, 540])
                s.bottom_splitter_ratio_left = 560 / 1100
            else:
                self._bottom_splitter.setSizes([left, right])
        else:
            self._bottom_splitter.setSizes([560, 540])

    def _save_splitter_ratios(self) -> None:
        """Gem splitter-størrelser som procentandele (issue #62)."""
        if self._split_format == SPLIT_LIST:
            return  # only the info bar is below the list (#674)
        s = get_settings()
        sizes_v = self._splitter.sizes()
        total_v = sum(sizes_v)
        if total_v > 0:
            s.splitter_ratio_top = sizes_v[0] / total_v

        self._save_bottom_ratio()

    def _save_bottom_ratio(self) -> None:
        if (self._split_format != SPLIT_TABS or self._map_popped_out
                or self._map_maximized):
            return  # the panel or the map is hidden: no ratio to save
        s = get_settings()
        sizes_h = self._bottom_splitter.sizes()
        total_h = sum(sizes_h)
        if total_h > 0:
            s.bottom_splitter_ratio_left = sizes_h[0] / total_h

    def _set_split_format(self, fmt: str) -> None:
        """Issue #674: switch what the split screen shows, and remember it."""
        self._split_format_combo.setCurrentIndex(SPLIT_FORMATS.index(fmt))
        self._split_format_actions[fmt].setChecked(True)
        if fmt == self._split_format:
            return
        if self._map_maximized:
            self._toggle_maximize_map()
        previous = self._split_format
        self._save_splitter_ratios()
        self._split_format = fmt
        get_settings().split_screen_format = fmt
        # Read again: the note may have been edited in the panel meanwhile.
        gc_code = self._detail_panel.current_gc_code
        full = self._load_full_cache(gc_code) if gc_code else None
        self._update_split_layout()
        if full is not None:
            self._detail_panel.show_cache(full)
        if previous == SPLIT_LIST:
            self._restore_splitter_ratios()
        else:
            self._restore_bottom_ratio()

    def _update_split_layout(self) -> None:
        """Issue #674: put the detail panel, the map and the page view where
        the split-screen format wants them, given whether the map is
        maximized, popped out or switched off."""
        fmt = self._split_format
        as_page = fmt not in (SPLIT_TABS, SPLIT_MAP, SPLIT_LIST) and not self._map_maximized
        map_on_page = (as_page and fmt == SPLIT_FULL and not self._map_popped_out
                       and get_settings().map_enabled)
        # "Map only" with the map in its own window: show the tabs, not nothing.
        show_tabs = not self._map_maximized and (
            fmt == SPLIT_TABS or (fmt == SPLIT_MAP and self._map_popped_out))

        if map_on_page:
            self._split_view.attach_map(self._map_stack)
        elif self._split_view.has_map:
            self._split_view.detach_map()
            self._bottom_splitter.insertWidget(1, self._map_stack)
        if not map_on_page:
            self._map_stack.setVisible(not self._map_popped_out)
        self._detail_panel.setVisible(show_tabs)
        self._detail_panel.set_description_active(show_tabs)
        self._split_view.set_format(fmt if as_page else None)
        self._bottom_stack.setCurrentWidget(
            self._split_view if as_page else self._bottom_splitter)

        # "Cache list only": the info bar stays, at its own height.
        list_only = fmt == SPLIT_LIST and not self._map_maximized
        self._bottom_stack.setVisible(not list_only)
        self._bottom_container.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Fixed if list_only else QSizePolicy.Policy.Preferred)

    def _toggle_maximize_map(self) -> None:
        """Toggle map between maximized (full window) and normal panel layout."""
        if self._map_popped_out:
            return
        if self._map_maximized:
            # Restore previous layout
            self._cache_table.setVisible(True)
            self._info_bar.setVisible(True)
            if self._pre_maximize_splitter_sizes:
                self._splitter.setSizes(self._pre_maximize_splitter_sizes)
            self._map_maximized = False
            self._update_split_layout()
            if self._pre_maximize_bottom_sizes:
                self._bottom_splitter.setSizes(self._pre_maximize_bottom_sizes)
            self._act_maximize_map.setText(tr("action_maximize_map"))
            self._act_tb_maximize_map.setText("⛶")
            self._act_tb_maximize_map.setToolTip(tr("toolbar_maximize_map_tooltip"))
        else:
            # Save current sizes and maximize map
            self._pre_maximize_splitter_sizes = self._splitter.sizes()
            self._pre_maximize_bottom_sizes = self._bottom_splitter.sizes()
            self._cache_table.setVisible(False)
            self._info_bar.setVisible(False)
            self._map_maximized = True
            self._update_split_layout()
            total_v = sum(self._splitter.sizes())
            self._splitter.setSizes([0, total_v])
            total_h = sum(self._bottom_splitter.sizes())
            self._bottom_splitter.setSizes([0, total_h])
            self._act_maximize_map.setText(tr("action_restore_map"))
            self._act_tb_maximize_map.setText("◻")
            self._act_tb_maximize_map.setToolTip(tr("toolbar_restore_map_tooltip"))

    def _toggle_popout_map(self) -> None:
        """Pop out the map to its own floating window, or dock it back."""
        if self._map_popped_out:
            self._dock_map_back()
        else:
            self._popout_map()

    def _popout_map(self) -> None:
        """Move the map widget into a separate floating window."""
        # Guard against double-invocation (e.g. rapid double-click)
        if self._map_popped_out:
            return
        # If map is maximized, restore first
        if self._map_maximized:
            self._toggle_maximize_map()

        from opensak.gui.map_popout import MapPopoutWindow
        self._map_popout_window = MapPopoutWindow(self)
        self._map_popout_window.closed.connect(self._on_popout_closed)

        # Reparent map widget into the pop-out window
        self._map_popout_window.take_widget(self._map_widget)
        self._map_popout_window.show()

        self._map_popped_out = True
        # Hide the map stack so the detail panel expands to fill the bottom
        self._update_split_layout()
        self._act_popout_map.setText(tr("action_dock_map"))
        self._act_tb_popout_map.setText("↩")
        self._act_tb_popout_map.setToolTip(tr("toolbar_dock_map_tooltip"))
        # Disable maximize while popped out
        self._act_maximize_map.setEnabled(False)
        self._act_tb_maximize_map.setEnabled(False)

    def _dock_map_back(self) -> None:
        """Return the map widget to the main window's bottom splitter."""
        # Guard against re-entrant calls (closeEvent → closed signal → here again)
        if not self._map_popped_out:
            return

        self._map_popped_out = False

        if self._map_popout_window:
            # Save geometry once (only here, not in closeEvent to avoid duplication)
            self._map_popout_window.save_geometry_to_settings()
            get_settings().sync()
            # Disconnect before closing to prevent re-entrant closed signal
            self._map_popout_window.closed.disconnect(self._on_popout_closed)

        # Reparent map widget back into the bottom splitter at position 1 (right)
        self._map_stack.insertWidget(0, self._map_widget)
        self._update_map_visibility()
        self._map_widget.setMinimumWidth(300)
        self._map_widget.show()

        if self._map_popout_window:
            self._map_popout_window.close()
            self._map_popout_window.deleteLater()
            self._map_popout_window = None

        self._act_popout_map.setText(tr("action_popout_map"))
        self._act_tb_popout_map.setText("⧉")
        self._act_tb_popout_map.setToolTip(tr("toolbar_popout_map_tooltip"))
        # Re-enable maximize
        self._act_maximize_map.setEnabled(True)
        self._act_tb_maximize_map.setEnabled(True)

    def _on_popout_closed(self) -> None:
        """Handle the user closing the pop-out window via its close button."""
        self._dock_map_back()

    def closeEvent(self, event) -> None:
        # Unsaved macro edits: the editor asks Save / Discard / Cancel, and
        # Cancel keeps OpenSAK open.
        macro_dialog = getattr(self, "_macro_dialog", None)
        if macro_dialog is not None and macro_dialog.isVisible() and not macro_dialog.close():
            event.ignore()
            return
        # #959: offer a backup first — before any layout is torn down, so
        # Cancel leaves the window exactly as it was. Closing writes nothing
        # to the database, so deciding here sees the final state.
        if not self._close_after_exit_backup:
            if self._exit_backup is not None:
                event.ignore()   # a backup is running; its progress dialog cancels it
                return
            from opensak.gui.dialogs.exit_backup_dialog import ExitBackupController
            controller = ExitBackupController(self)
            controller.done.connect(self._on_exit_backup_done)
            decision = controller.start()
            if decision is None:
                self._exit_backup = controller
                event.ignore()
                return
            if not decision:
                event.ignore()
                return
        # Restore normal layout before saving so ratios reflect the user's
        # intended panel sizes, not the maximized state.
        if self._map_popped_out:
            self._dock_map_back()
        if self._map_maximized:
            self._toggle_maximize_map()
        s = get_settings()
        s.window_geometry = self.saveGeometry()
        s.window_state    = self.saveState(2)
        self._save_splitter_ratios()
        s.sync()
        # Stop update workers so they don't make network calls after window close
        for attr in ("_update_worker", "_manual_update_worker"):
            worker = getattr(self, attr, None)
            if worker is not None and worker.isRunning():
                worker.quit()
                worker.wait(500)
        # Issue #740: let any in-flight RefreshWorker(s) finish before the
        # window (and its DB session machinery) goes away. quit() is a no-op
        # here (run() doesn't use an event loop) but wait() still blocks
        # briefly for a natural finish, same pattern as the update workers
        # above — best-effort, not a guarantee for a very slow query, but
        # matches the level of rigor already established here.
        for worker in list(self._active_refresh_workers):
            if worker.isRunning():
                worker.quit()
                worker.wait(500)
        # #1048: fresh planner statistics for the next start. After the
        # exit backup; app.py records the backup state only afterwards, so
        # this doesn't count as a change.
        from opensak.db.database import optimize_database
        optimize_database()
        # Tear down the map's WebEngine page before its profile while the event
        # loop is still alive. The map's QWebEngineProfile/QWebEnginePage are
        # parent-less; relying on aboutToQuit (which fires only at app exit) means
        # each closed window leaks them, and Python GC may release the profile
        # before the page — Qt's "Expect troubles!" warning — eventually crashing
        # the Chromium render process across long e2e runs. Cleaning up here makes
        # the teardown deterministic and per-window.
        map_widget = getattr(self, "_map_widget", None)
        if map_widget is not None:
            map_widget._cleanup_webengine()
        split_view = getattr(self, "_split_view", None)
        if split_view is not None:
            split_view.cleanup_webengine()
        super().closeEvent(event)

    def _on_exit_backup_done(self, close: bool) -> None:
        """#959: the on-exit backup finished, failed or was cancelled."""
        self._exit_backup = None
        if close:
            self._close_after_exit_backup = True
            QTimer.singleShot(0, self.close)

    # ── Cache list ────────────────────────────────────────────────────────────

    def _build_active_filterset(self) -> FilterSet:
        """Combine the advanced filter (self._current_filterset, set via the
        filter dialog) with the quick-filter / search-box filters into one
        FilterSet — the same combination _refresh_cache_list() uses to
        populate the main list, factored out (#743) so
        _on_cache_selected()'s split-screen "nearby" query can stay scoped
        to whatever filter is currently active instead of silently
        reverting to an unfiltered view.

        If _current_filterset is empty it has no effect (FilterSet.matches()
        returns True for an empty set), so this is safe in all cases.
        """
        quick_fs = self._build_current_filterset()
        if len(self._current_filterset) > 0 or len(quick_fs) > 0:
            from opensak.filters.engine import FilterSet as _FS
            combined = _FS(mode="AND")
            if len(self._current_filterset) > 0:
                combined.add(self._current_filterset)
            if len(quick_fs) > 0:
                combined.add(quick_fs)
            return combined
        return quick_fs

    def _refresh_cache_list(self, offer_clear_if_empty: bool = False) -> None:
        """Reload caches from DB applying current filters.

        Combines the advanced filter (self._current_filterset, set via the
        filter dialog) with the quick-filter / search-box filters so that
        returning from Settings or any other dialog never discards the active
        filter (fixes #128).

        Issue #740: the actual DB query (apply_filters_auto(), for both the
        table and the map) runs on a background RefreshWorker instead of
        synchronously here. GUI-only work — cache_table.load_caches(),
        map_widget.load_caches(), the count label, the info bar — stays on
        the GUI thread and happens in _on_refresh_result() once the worker
        reports back. If this method is called again before that worker
        finishes (e.g. two quick database switches, or fast typing in the
        search box), the older worker's result is discarded by generation
        number rather than cancelled — see RefreshWorker's docstring.

        #1315: *offer_clear_if_empty* is for bulk actions (clearing flags,
        deleting or moving caches) that can leave the active filter with no
        caches. If the reloaded list is empty, the user is asked whether to
        clear the filter, instead of being left with an empty list and no
        explanation. Ordinary refreshes (typing in a search box, choosing a
        filter) never ask.
        """
        _t0 = time.monotonic()
        fs = self._build_active_filterset()

        self._refresh_generation += 1
        generation = self._refresh_generation
        if offer_clear_if_empty:
            self._offer_clear_filter_generation = generation
        map_enabled = get_settings().map_enabled

        # Issue #647: wait cursor while the worker runs, so a multi-second
        # refresh on a large database no longer looks like nothing is
        # happening. Paired 1:1 with restoreOverrideCursor() in
        # _on_refresh_result()/_on_refresh_error() below — every worker we
        # start here, however many are in flight at once, gets exactly one
        # matching restore when it reports back, so the cursor only returns
        # to normal once the last one finishes.
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        worker = RefreshWorker(
            generation, fs, self._current_sort,
            self._visible_table_columns(),
            fetch_map=map_enabled,
            map_max_caches=get_settings().map_max_caches,
        )
        # Connected to bound methods, not lambdas: with the window as the
        # receiver, Qt drops a result that arrives after the window has been
        # deleted (closed while a slow query was still running) instead of
        # running the slot on a dead window. A lambda has no receiver, so
        # it was still called — "CacheTableView already deleted".
        self._refresh_started_at[generation] = _t0
        worker.result.connect(self._on_refresh_result)
        worker.error.connect(self._on_refresh_error)
        worker.finished.connect(lambda w=worker: self._cleanup_refresh_worker(w))
        self._active_refresh_workers.append(worker)
        worker.start()

    def _discard_pending_refreshes(self) -> None:
        """Make the result of every RefreshWorker still running stale.

        For code that fills the table itself instead of through
        _refresh_cache_list(). #1325: a macro calling opensak.clear_filter()
        and then opensak.filter{} got its filtered list shown at once, but
        the full list the clear had started loading in the background
        arrived afterwards and replaced it, with the filter still active.
        """
        self._refresh_generation += 1
        self._offer_clear_filter_generation = None

    def _on_refresh_result(
        self, generation: int, table_caches: list, map_caches: list,
        custom_values: object = None,
    ) -> None:
        """GUI-thread continuation of _refresh_cache_list() — see RefreshWorker."""
        QApplication.restoreOverrideCursor()
        _t0 = self._refresh_started_at.pop(generation, time.monotonic())
        if generation != self._refresh_generation:
            # Superseded by a newer refresh request — discard silently.
            return
        logger.info(
            "mainwindow: apply_filters_auto returned %s caches (+%.2fs)",
            len(table_caches), time.monotonic() - _t0,
        )

        self._cache_table.load_caches(
            table_caches,
            custom_values if isinstance(custom_values, custom_fields.Values) else None,
        )
        if self._macro_pending_select:
            code, self._macro_pending_select = self._macro_pending_select, None
            self._cache_table.select_by_gc_code(code)
        self._clear_detail_if_filtered_out()
        logger.info(
            "mainwindow: cache_table.load_caches done (+%.2fs)",
            time.monotonic() - _t0,
        )
        if get_settings().map_enabled:
            self._update_map_filter_shape()
            self._map_widget.load_caches(map_caches)
            logger.info(
                "mainwindow: map_widget.load_caches done (+%.2fs)",
                time.monotonic() - _t0,
            )
        count = self._cache_table.row_count()
        if count == 1:
            self._count_lbl.setText(tr("count_cache_single"))
        else:
            self._count_lbl.setText(tr("count_caches", count=count))
        self._update_info_bar()
        logger.info(
            "mainwindow: _refresh_cache_list done (+%.2fs total)",
            time.monotonic() - _t0,
        )
        # #1315: a superseded result returned above, so this is the newest
        # refresh; it covers a pending offer from an earlier bulk action too.
        if self._offer_clear_filter_generation is not None:
            self._offer_clear_filter_generation = None
            self._offer_to_clear_empty_filter()

    def _offer_to_clear_empty_filter(self) -> None:
        """#1315: after a bulk action, ask whether to clear a filter that no
        longer matches any cache. Asks only when the list is empty, a filter
        is in effect and the database still has caches, so clearing the
        filter would show something."""
        if self._cache_table.row_count() != 0:
            return
        if not self._has_active_filter() or not getattr(self, "_db_count", 0):
            return
        reply = QMessageBox.question(
            self,
            tr("filter_no_results_title"),
            tr("filter_now_empty_msg"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._clear_filter()

    def _clear_detail_if_filtered_out(self) -> None:
        """#1313: empty the detail panel when the cache it shows is no longer
        in the list, e.g. after a filter that hides it.

        load_caches() always drops the table's selection, but the detail
        panel kept showing the old cache, so it looked as if it still matched
        the filter. The panel is emptied the same way as when a database is
        opened, and the waypoint actions that act on it are disabled. A cache
        that is still in the list stays shown.
        """
        gc_code = self._detail_panel.current_gc_code
        if gc_code is None:
            return
        if any(c.gc_code == gc_code for c in self._cache_table.get_all_caches()):
            return
        self._detail_panel.clear()
        self._act_wp_edit.setEnabled(False)
        self._act_wp_delete.setEnabled(False)

    def _on_refresh_error(self, generation: int, message: str) -> None:
        """A RefreshWorker's query raised — surface it without crashing the
        refresh chain. Cursor is restored unconditionally (paired with the
        setOverrideCursor() in _refresh_cache_list()) even for a stale
        generation, so the cursor stack never gets left unbalanced."""
        QApplication.restoreOverrideCursor()
        self._refresh_started_at.pop(generation, None)
        logger.error("mainwindow: RefreshWorker failed (generation=%s): %s", generation, message)
        if generation == self._refresh_generation:
            self._offer_clear_filter_generation = None   # #1315: no list to judge
            self._statusbar.showMessage(tr("status_refresh_failed"), 6000)

    def _cleanup_refresh_worker(self, worker: RefreshWorker) -> None:
        """Drop our reference once a RefreshWorker's run() has returned, so it
        can be garbage-collected. Without this, a still-running QThread being
        destroyed can abort the process (same reasoning as ImportWorker's
        completion-signal comment in import_dialog.py)."""
        if worker in self._active_refresh_workers:
            self._active_refresh_workers.remove(worker)
        worker.deleteLater()

    def _update_info_bar(self) -> None:
        """Recalculate and update the GSAK-style info bar (issue #116)."""
        s = get_settings()
        caches = self._cache_table.get_all_caches()

        # Total caches in database (not just filtered)
        with get_session() as session:
            total_in_db = session.query(Cache).count()
        self._db_count = total_in_db

        # Filter name: named profile > generic "Active" > empty (shows None)
        if self._filter_display_name():
            filter_name = self._filter_display_name()
        elif self._current_filterset.active_count() > 0:
            filter_name = tr("infobar_filter_active", count=self._current_filterset.active_count())
        else:
            filter_name = ""

        # Flagged count
        flagged = sum(1 for c in caches if c.user_flag)

        # Center point name
        center_name = s.active_home_name or ""

        # Color-coded counts (from filtered caches)
        # Issue #552 (Mike Wood): geocaching.com and GSAK both count found
        # LOGS in this total, not found CACHES — a relocatable/multi-visit
        # cache the user has found N times contributes N, not 1. found_log_count
        # is cached at import time (see count_own_found_logs() in
        # utils/utils.py). max(..., 1) is a safety net for found=True caches
        # where found_log_count is 0 — e.g. no gc_username/gc_finder_id
        # configured, or a PQ import whose 5-log window didn't include the
        # user's own log — so the count never regresses below the old
        # cache-counting behaviour.
        found = sum(max(c.found_log_count, 1) for c in caches if c.found)
        all_in_filter = len(caches)
        inactive = sum(1 for c in caches if c.archived or not c.available)

        # Owned: match owner_name against stored GC username (issue #270 —
        # GSAK counts the 'Owner' tag, not 'Placed by'; adopted caches can
        # have a different placed_by than the current owner). Comparison is
        # whitespace/case-normalized (issue #272: irregular GPX whitespace).
        gc_user = normalize_geocacher_name(s.gc_username)
        if gc_user:
            owned = sum(
                1 for c in caches
                if normalize_geocacher_name(c.owner_name) == gc_user
            )
        else:
            owned = 0

        self._info_bar.update_counts(
            filter_name=filter_name,
            total_in_db=total_in_db,
            flagged=flagged,
            center_name=center_name,
            found=found,
            all_in_filter=all_in_filter,
            inactive=inactive,
            owned=owned,
        )

    def _filter_by_status(self, status: str) -> None:
        """Klik på et farvet count-felt i info-baren (issue #270).

        Anvender et filter der matcher præcis den status der blev klikket
        på — ligesom man i GSAK kan klikke på status-tællerne i Count panel
        for at filtrere cache-listen til den status.
        """
        if status == "all":
            self._clear_filter()
            return

        from opensak.filters.engine import FoundFilter, AvailabilityFilter, OwnerFilter
        fs = FilterSet(mode="AND")

        if status == "found":
            fs.add(FoundFilter())
            label = tr("infobar_filter_found")
        elif status == "owned":
            s = get_settings()
            gc_user = (s.gc_username or "").strip()
            if not gc_user:
                self._statusbar.showMessage(tr("infobar_owned_no_username"), 5000)
                return
            fs.add(OwnerFilter(gc_user))  # issue #270: match 'owner', not 'placed_by'
            label = tr("infobar_filter_owned")
        elif status == "inactive":
            # Samme definition som i _update_info_bar: archived OR ikke tilgængelig
            fs.add(AvailabilityFilter(show_avail=False, show_unavail=True, show_archived=True))
            label = tr("infobar_filter_inactive")
        else:
            return

        # #1308: "Found" etc. is a label, not a saved profile.
        self._on_filter_applied(fs, self._current_sort, "", label=label)

    def _build_current_filterset(self) -> FilterSet:
        """Build a FilterSet from the current quick filter + search box."""
        fs = FilterSet(mode="AND")
        idx = self._quick_filter.currentIndex()

        if idx == 1:   # Ikke fundne / Not found
            fs.add(NotFoundFilter())
            fs.add(IsOwnerFilter(False))
        elif idx == 2:  # Fundne / Found
            from opensak.filters.engine import FoundFilter
            fs.add(FoundFilter())
        elif idx == 3:  # Tilgængelige ikke fundne / Available not found
            fs.add(AvailableFilter())
            fs.add(NotFoundFilter())
            fs.add(IsOwnerFilter(False))
        elif idx == 4:  # Traditional let / Traditional easy
            fs.add(CacheTypeFilter(["Traditional Cache"]))
            fs.add(DifficultyFilter(max_difficulty=2.0))
            fs.add(TerrainFilter(max_terrain=2.0))
            fs.add(AvailableFilter())
        elif idx == 5:  # Arkiverede / Archived
            from opensak.filters.engine import ArchivedFilter
            fs.add(ArchivedFilter())

        for search_filter in self._search_box_filters():
            fs.add(search_filter)

        return fs

    def _search_box_filters(self) -> list:
        """The filters for the toolbar search boxes (GC code / Name / Where)."""
        filters: list = []

        # GC-nummer søgefelt (søger kun i GC kode)
        gc_search = self._search_gc.text().strip()
        if gc_search:
            from opensak.filters.engine import GcCodeFilter
            filters.append(GcCodeFilter(gc_search))

        # Navn-søgefelt — matcher kun på navn (GSAK-style, issue #86)
        # Issue #80 introduced a combined Name+GC code search here, but
        # users prefer the GSAK convention of separate search fields with
        # clear, single purposes. GC code search lives in its own field.
        name_search = self._search_box.text().strip()
        if name_search:
            from opensak.filters.engine import NameFilter
            filters.append(NameFilter(name_search))

        # Quick "Where" box (issue #558) — only the validated expression
        if self._where_sql_applied:
            from opensak.filters.engine import WhereClauseFilter
            filters.append(WhereClauseFilter(self._where_sql_applied))

        return filters

    def _with_search_boxes(self, filterset: FilterSet) -> FilterSet:
        """*filterset* AND the toolbar search boxes: what the list shows once
        *filterset* is active, as _show_filter_result() resets the preset."""
        filters = self._search_box_filters()
        if not filters:
            return filterset
        combined = FilterSet(mode="AND")
        if len(filterset) > 0:
            combined.add(filterset)
        for search_filter in filters:
            combined.add(search_filter)
        return combined

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _load_full_cache(self, gc_code: GcCode):
        """
        Indlæs en enkelt cache fra DB med alle relationer eager-loaded.

        apply_filters() indlæser ikke logs/waypoints/attributes/trackables
        (raiseload(), #898) for performance ved store databaser. Denne hjælper bruges når brugeren
        vælger en cache, så detaljepanelet altid får komplette data.

        Bruger selectinload() (ikke joinedload()) på de fire samtidige
        one-to-many collections (logs/attributes/waypoints/trackables).
        joinedload() på flere collections samtidig giver et enkelt
        multi-JOIN-query, hvor SQLAlchemy skal deduplikere et cartesian
        produkt af rækkerne (fx 200 logs × 10 attributter × 3 waypoints ×
        7 trackables = titusindvis af rækker for én enkelt cache) — det
        var årsagen til issue #685's flere-sekunders forsinkelse ved valg
        af caches med mange relaterede rækker. selectinload() udsteder i
        stedet ét separat "WHERE cache_id IN (...)"-query pr. collection,
        uden multiplikation.
        """
        from opensak.db.models import Cache as CacheModel
        from sqlalchemy.orm import joinedload, selectinload
        with get_session() as session:
            return session.query(CacheModel).options(
                selectinload(CacheModel.logs),
                selectinload(CacheModel.attributes),
                selectinload(CacheModel.waypoints),
                selectinload(CacheModel.trackables),
                joinedload(CacheModel.user_note),
            ).filter_by(gc_code=gc_code).first()

    # ── Slots ─────────────────────────────────────────────────────────────────

    def _build_nearby_label(self, shown: int, total: int, radius_km: float) -> str:
        """Issue #718: 'Showing nearest X of Y within R km/mi' — only when
        map_nearby_max_caches actually capped the result (total > shown);
        empty string means "no label", so the radius circle alone is the
        indicator, matching the agreed UX (Mike Wood, #718)."""
        if total <= shown:
            return ""
        s = get_settings()
        if s.use_miles:
            radius_disp = radius_km * 0.621371
            unit = "mi"
        else:
            radius_disp = radius_km
            unit = "km"
        return tr("map_nearby_label").format(
            shown=shown, total=total, radius=f"{radius_disp:g}", unit=unit,
        )

    def _on_cache_selected(self, cache: Cache) -> None:
        """Kaldes når brugeren klikker på en cache i tabellen."""
        full = self._load_full_cache(cache.gc_code)
        if not full:
            return
        self._detail_panel.show_cache(full)
        self._map_widget.set_active_cache(full.gc_code)
        self._show_selection_on_map(full)
        self._act_wp_edit.setEnabled(True)
        self._act_wp_delete.setEnabled(True)
        if full.latitude and full.longitude:
            coords = format_coords(full.latitude, full.longitude, get_settings().coord_format)
            self._statusbar.showMessage(
                f"{full.gc_code} — {full.name} ({coords})"
            )

    def _show_selection_on_map(self, full: Cache) -> None:
        """Show the selected cache on the map: its surroundings (nearby
        view, #718), or — with "selected cache only" switched on with the
        map button (#1328) — just the cache and its own waypoints."""
        if get_settings().map_single_cache:
            self._map_widget.show_single_cache(full)
            return
        center_lat, center_lon = effective_coords(full)
        if center_lat is not None and center_lon is not None:
            # Issue #718: split-screen map shows the selected cache's own
            # neighbourhood (radius query, independent of the overview
            # map's map_max_caches cap) instead of relying on the
            # overview's already-loaded marker set — a cache outside that
            # set previously got no map update at all, or the wrong one.
            #
            # Issue #748: query around effective_coords() (corrected
            # coordinates when set), matching the centre
            # show_nearby_for_selection() draws the circle at, and the
            # position map_widget.py actually plots each marker at.
            #
            # Issue #743: pass the currently active filter (advanced +
            # quick/search-box, same combination _refresh_cache_list() uses
            # for the main list) so the split-screen "nearby" view stays
            # scoped to it — previously this queried distance alone, so
            # selecting a cache while a filter was active made the
            # split-screen map silently show every nearby cache regardless
            # of the active filter.
            s = get_settings()
            active_fs = self._build_active_filterset()
            with get_session() as session:
                nearby, total = get_nearby_caches(
                    session, center_lat, center_lon,
                    s.map_nearby_radius_km, s.map_nearby_max_caches,
                    filterset=active_fs,
                )
            label = self._build_nearby_label(len(nearby), total, s.map_nearby_radius_km)
            self._map_widget.show_nearby_for_selection(full, nearby, s.map_nearby_radius_km, label)
        else:
            # No coordinates to build a neighbourhood from — fall back to
            # the old behaviour (pan only works if the cache happens to
            # already be in the currently-loaded overview marker set).
            self._map_widget.pan_to_cache(full.gc_code)

    def _on_map_single_cache_toggled(self, on: bool) -> None:
        """Issue #1328: the map button switched between the selected
        cache alone and the caches around it — redraw the selection."""
        gc_code = self._detail_panel.current_gc_code
        full = self._load_full_cache(gc_code) if gc_code else None
        if full is not None:
            self._show_selection_on_map(full)

    def _on_map_cache_selected(self, gc_code: GcCode) -> None:
        """Kaldes når brugeren klikker på en pin på kortet."""
        full = self._load_full_cache(gc_code)
        if full:
            self._cache_table.select_by_gc_code(gc_code)
            self._detail_panel.show_cache(full)
            self._map_widget.set_active_cache(gc_code)
            self._statusbar.showMessage(
                f"{full.gc_code} — {full.name}"
            )

    def _on_set_corrected_from_map(self, gc_code: GcCode, lat: float, lon: float) -> None:
        """Sæt korrigerede koordinater på en cache via højreklik på kortet."""
        from opensak.db.corrected_coords import set_corrected_coords
        from opensak.coords import format_coords
        from opensak.gui.settings import get_settings

        if not set_corrected_coords(gc_code, lat, lon):
            return

        coords = format_coords(lat, lon, get_settings().coord_format)
        self._statusbar.showMessage(
            tr("map_ctx_corrected_set").format(gc_code=gc_code, coords=coords)
        )
        self._on_corrected_coords_changed(gc_code)

    def _on_corrected_coords_changed(self, gc_code: GcCode) -> None:
        """Update the map pin, table row and detail panel (if this cache is
        currently shown) after corrected coordinates change — whichever entry
        point (detail panel, table context menu, map context menu) made it."""
        self._cache_table.refresh_cache_row(gc_code)
        full = self._load_full_cache(gc_code)
        if full:
            self._map_widget.update_cache(full)
            if getattr(self._detail_panel, "_current_gc_code", None) == gc_code:
                self._detail_panel.show_cache(full)

    def _on_found_status_changed(self, gc_code: GcCode) -> None:
        """Issue #649: refresh table row, map pin, detail panel (if this
        cache is currently shown), and the Info Bar counts after a manual
        Mark as Found/Not Found — found status affects the info bar's
        found-count directly, unlike a corrected-coordinates change."""
        self._cache_table.refresh_cache_row(gc_code)
        full = self._load_full_cache(gc_code)
        if full:
            self._map_widget.update_cache(full)
            if getattr(self._detail_panel, "_current_gc_code", None) == gc_code:
                self._detail_panel.show_cache(full)
        self._update_info_bar()

    def _has_quick_search(self) -> bool:
        """True if any toolbar search box (GC code / Name / Where) is in effect."""
        if not hasattr(self, "_search_gc") or not hasattr(self, "_search_box"):
            return False
        return bool(
            self._search_gc.text().strip()
            or self._search_box.text().strip()
            or self._where_sql_applied
        )

    def _update_quick_search_state(self) -> None:
        """Sync the Clear button and the profile dropdown's 'None' / 'Active
        (unsaved)' entry with the filters in effect."""
        self._set_clear_filter_active(self._has_active_filter())
        self._update_filter_combo_placeholder()

    def _on_search_changed(self, text: str) -> None:
        self._update_quick_search_state()
        min_chars, debounce_ms = self._search_thresholds()
        if text == "":
            # Clearing always fires immediately
            self._search_timer.stop()
            self._refresh_cache_list()
        elif len(text) >= min_chars:
            # Threshold met — fire quickly to feel responsive
            self._search_timer.start(80)
        else:
            # Below threshold — fire after the full debounce so a pause triggers search
            self._search_timer.start(debounce_ms)

    def _search_thresholds(self) -> tuple[int, int]:
        """Return (min_chars, debounce_ms), adaptive if not overridden in settings."""
        s = get_settings()
        user_min   = s.search_min_chars
        user_delay = s.search_debounce_ms
        count = self._db_count
        if count >= 10_000:
            adaptive_min, adaptive_delay = 3, 600
        elif count >= 1_000:
            adaptive_min, adaptive_delay = 2, 400
        else:
            adaptive_min, adaptive_delay = 1, 200
        min_chars   = user_min   if user_min   > 0 else adaptive_min
        debounce_ms = user_delay if user_delay > 0 else adaptive_delay
        return min_chars, debounce_ms

    def _on_quick_filter_changed(self, index: int) -> None:
        self._update_quick_search_state()
        self._refresh_cache_list()

    # ── Quick "Where" box (issue #558) ────────────────────────────────────────

    _WHERE_HISTORY_MAX = 20

    def _apply_quick_where(self) -> None:
        """Enter in the Where box, or picking a history entry: validate and
        apply the expression. Invalid SQL is reported inline and leaves the
        current list untouched, instead of silently showing zero rows."""
        sql = self._where_combo.currentText().strip()
        if sql == self._where_sql_applied and not self._where_error:
            return  # e.g. activated + returnPressed for the same Enter
        if sql:
            from opensak.filters.engine import validate_where_sql
            with get_session() as session:
                error = validate_where_sql(session, sql)
            if error:
                self._set_where_error(error)
                return
            self._remember_where(sql)
        self._set_where_error(None)
        self._where_sql_applied = sql
        self._update_quick_search_state()
        self._refresh_cache_list()

    def _on_where_text_changed(self, text: str) -> None:
        if self._where_error:
            self._set_where_error(None)
        if not text.strip() and self._where_sql_applied:
            # Clearing the box removes the filter immediately, same as the
            # GC code / Name boxes.
            self._apply_quick_where()

    def _remember_where(self, sql: str) -> None:
        """Move *sql* to the top of the persisted history and the dropdown."""
        s = get_settings()
        history = [sql] + [h for h in s.quick_where_history if h != sql]
        history = history[:self._WHERE_HISTORY_MAX]
        s.quick_where_history = history
        self._where_combo.blockSignals(True)
        self._where_combo.clear()
        self._where_combo.addItems(history)
        self._where_combo.setCurrentIndex(0)
        self._where_combo.blockSignals(False)

    def _set_where_error(self, error: str | None) -> None:
        """Lightweight inline feedback for the Where box — red text, the
        error in the tooltip and the status bar (no dialog to host a label)."""
        self._where_error = error
        edit = cast(QLineEdit, self._where_combo.lineEdit())
        if error:
            from opensak.gui.theme import effective_theme
            color = "#ff8a80" if effective_theme(get_settings().theme) == "dark" else "#cc0000"
            edit.setStyleSheet(f"QLineEdit {{ color: {color}; }}")
            message = tr("search_where_invalid", error=error)
            self._where_combo.setToolTip(message)
            self._statusbar.showMessage(message, 8000)
        else:
            edit.setStyleSheet("")
            self._where_combo.setToolTip(tr("search_where_tooltip"))

    def _show_where_info(self) -> None:
        from opensak.gui.dialogs.filter_dialog import show_where_info
        show_where_info(self)

    # ── Drag & drop ───────────────────────────────────────────────────────────

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Accept drag if it contains GPX, ZIP, GGZ or LOC files, or folders."""
        from pathlib import Path

        mime = event.mimeData()
        if mime.hasUrls():
            paths = [u.toLocalFile() for u in mime.urls()]
            if any(
                p.lower().endswith((".gpx", ".zip", ".ggz", ".loc")) or (p and Path(p).is_dir())
                for p in paths
            ):
                event.acceptProposedAction()
                return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        """Open import dialog with dropped GPX/ZIP/GGZ/LOC files or folders pre-loaded."""
        from pathlib import Path
        from opensak.gui.dialogs.import_dialog import ImportDialog

        if self._trip_planner_active():
            self._warn_trip_planner_active()
            event.ignore()
            return

        paths = [
            Path(u.toLocalFile())
            for u in event.mimeData().urls()
            if u.toLocalFile().lower().endswith((".gpx", ".zip", ".ggz", ".loc"))
            or (u.toLocalFile() and Path(u.toLocalFile()).is_dir())
        ]
        if not paths:
            event.ignore()
            return

        event.acceptProposedAction()
        dlg = ImportDialog(self, paths=paths)
        dlg.import_completed.connect(self._refresh_after_import)
        dlg.exec()

    def _open_import_dialog(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.import_dialog import ImportDialog
        dlg = ImportDialog(self)
        dlg.import_completed.connect(self._refresh_after_import)
        dlg.exec()

    def _open_gsak_import_dialog(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.gsak_import_dialog import GsakImportDialog
        dlg = GsakImportDialog(self)
        # GsakImportWorker already brought the distances up to date in the
        # background — only recalculate here if that didn't happen.
        dlg.import_completed.connect(
            lambda: self._refresh_after_import(distances_precomputed=True)
        )
        dlg.databases_changed.connect(self._reload_db_combo)
        dlg.filters_imported.connect(self._on_filter_profiles_imported)
        dlg.locations_imported.connect(self._on_home_points_imported)
        dlg.views_imported.connect(self._populate_column_view_combo)
        dlg.exec()

    def _on_home_points_imported(self) -> None:
        """Issue #1001: GSAK's user locations were added to the list. Only
        an overwritten active location moves the centre — recalculate then."""
        self._reload_home_combo()
        s = get_settings()
        if s.home_lat and s.home_lon:
            from opensak.db.database import recalculate_distances, distances_up_to_date
            if not distances_up_to_date(s.home_lat, s.home_lon):
                recalculate_distances(s.home_lat, s.home_lon)
                self._refresh_cache_list()

    def _on_filter_profiles_imported(self) -> None:
        self._populate_filter_profile_combo(select_name=self._active_filter_name or None)

    def _open_pq_email_check_dialog(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.pq_email_check_dialog import PQEmailCheckDialog
        dlg = PQEmailCheckDialog(self)
        dlg.import_completed.connect(self._refresh_after_import)
        dlg.exec()

    def _refresh_after_import(self, distances_precomputed: bool = False) -> None:
        """Reload both cache table and map after a successful import.

        *distances_precomputed*: the import already recalculated distances
        (GsakImportWorker), so only do it if distances_up_to_date() can't
        confirm them. Other imports always recalculate — the cheap check
        can't see changed coordinates of existing caches.
        """
        from opensak.gui.settings import get_settings
        s = get_settings()
        if s.home_lat and s.home_lon:
            from opensak.db.database import recalculate_distances, distances_up_to_date
            if not (distances_precomputed
                    and distances_up_to_date(s.home_lat, s.home_lon)):
                recalculate_distances(s.home_lat, s.home_lon)
        self._refresh_cache_list()
        count = self._cache_table.row_count()
        self._statusbar.showMessage(
            tr("import_table_loaded", count=count), 5000
        )

    def _refresh_table_only(self) -> None:
        """Reload cache-tabellen uden at opdatere kortet. Bruges efter import."""
        fs = self._build_current_filterset()
        with get_session() as session:
            caches = apply_filters_auto(
                session, fs, self._current_sort,
                columns=self._visible_table_columns(),
            )
        self._discard_pending_refreshes()
        self._cache_table.load_caches(caches)
        count = self._cache_table.row_count()
        if count == 1:
            self._count_lbl.setText(tr("count_cache_single"))
        else:
            self._count_lbl.setText(tr("count_caches", count=count))
        self._statusbar.showMessage(
            tr("import_table_loaded", count=count), 5000
        )

    def _visible_table_columns(self) -> frozenset:
        """Issue #658: currently visible column IDs, passed to
        apply_filters_auto() so it can decide whether "Hints"/"Notes"
        columns need the full ORM path instead of the lightweight one (see
        apply_filters_lightweight()'s docstring)."""
        from opensak.gui.dialogs.column_dialog import get_visible_columns
        return frozenset(get_visible_columns())

    def _fetch_map_caches(self, fs, table_caches: list) -> list:
        """Issue #639: the map shows the nearest N caches (from the active
        home coordinate) of the current filtered set, independent of the
        table's own sort order — not just a slice of whatever the table
        happens to be sorted by. When map_max_caches is 0 (unlimited),
        reuses the table's already-fetched result directly, same as
        before #639 — no extra query, no behavior change. push_limit=True
        pushes the limit into SQL itself (see apply_filters_lightweight()'s
        docstring) rather than fetching every filtered row and slicing in
        Python — measured directly (#639): ~3s Python-slice regardless of
        limit size vs ~0.3-0.5s SQL LIMIT that actually scales with it.
        """
        max_caches = get_settings().map_max_caches
        if not max_caches:
            return table_caches
        with get_session() as session:
            return apply_filters_auto(
                session, fs, SortSpec("distance", ascending=True),
                limit=max_caches, push_limit=True,
            )

    def _update_map_visibility(self) -> None:
        """Issue #638 follow-up: show the real map or the "disabled"
        placeholder page, matching the current map_enabled setting. Called
        at startup and whenever the setting could have changed (Settings
        dialog close). Cheap — just switches which already-constructed
        widget the stack shows, no map reload involved.
        """
        self._map_stack.setCurrentIndex(0 if get_settings().map_enabled else 1)
        self._update_split_layout()

    def _open_settings(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.settings_dialog import SettingsDialog
        dlg = SettingsDialog(self)
        if dlg.exec():
            prev_cache = self._cache_table.selected_cache()
            self._reload_home_combo()
            # Issue #522: editing the active home point's own coordinates (or
            # adding a new point that becomes active) updates settings via
            # _sync_active_home_coords() -> set_active_home(), which never
            # goes through _on_home_changed() — so distances must be
            # recalculated explicitly here, or the persisted Cache.distance
            # column stays stale until the next manual home-point switch.
            # Only when something actually changed, though: a full pass takes
            # seconds on a large database, and most Settings changes don't
            # touch the centre point or the distance method.
            s = get_settings()
            if s.home_lat and s.home_lon:
                from opensak.db.database import recalculate_distances, distances_up_to_date
                if not distances_up_to_date(s.home_lat, s.home_lon):
                    from opensak.gui.dialogs.widgets import busy_box
                    with busy_box(self, tr("recalculating_distances"),
                                  tr("settings_dialog_title")):
                        recalculate_distances(s.home_lat, s.home_lon)
            self._update_map_visibility()
            if s.map_enabled:
                # No point reloading the map page (tiles/JS) if it's not
                # even being shown — same map_enabled guard as load_caches().
                self._map_widget.reload_map(self._refresh_cache_list)
            self._refresh_cache_list()
            self._cache_table.refresh_visuals()
            full = self._load_full_cache(prev_cache.gc_code) if prev_cache else None
            if full:
                self._detail_panel.show_cache(full)
            else:
                self._detail_panel.refresh_sizes()
            if getattr(self, "_macro_dialog", None) is not None:
                self._macro_dialog.refresh_sizes()

    # ── Tastaturgenveje ────────────────────────────────────────────────────────

    def _setup_shortcut_registry(self) -> None:
        # Each entry: (settings_key, label_lang_key, [actions sharing this shortcut])
        #
        # IMPORTANT (issue #678): each settings_key must map to exactly ONE
        # QAction. Qt cannot disambiguate two QActions in the same window
        # holding an identical QKeySequence — it silently does nothing and
        # logs "Ambiguous shortcut overload" instead of picking one. The
        # "filter" key used to list both the View-menu and toolbar filter
        # actions here so they'd stay visually in sync, but that recreated
        # the ambiguous-shortcut condition every time a custom shortcut was
        # saved/applied (_apply_saved_shortcuts() / _open_shortcuts() below
        # loop over ALL actions in the list). _act_filter (toolbar) no
        # longer carries a live shortcut at all — see _setup_toolbar() —
        # so only _act_filter_menu is listed here.
        self._shortcut_registry: list[tuple[str, str, list[QAction]]] = [
            ("manage_databases",  "shortcut_manage_databases",  [self._act_db_manager]),
            ("import",            "shortcut_import",            [self._act_import]),
            ("quit",              "shortcut_quit",              [self._act_quit]),
            ("add_cache",         "shortcut_add_cache",         [self._act_wp_add]),
            ("edit_cache",        "shortcut_edit_cache",        [self._act_wp_edit]),
            ("delete_cache",      "shortcut_delete_cache",      [self._act_wp_delete]),
            ("refresh",           "shortcut_refresh",           [self._act_refresh]),
            ("filter",            "shortcut_filter",            [self._act_filter_menu]),
            ("clear_filter",      "shortcut_clear_filter",      [self._act_clear_filter]),
            ("settings",          "shortcut_settings",          [self._act_settings]),
            ("gps_export",        "shortcut_gps_export",        [self._act_gps_export]),
            ("trip_planner",      "shortcut_trip_planner",      [self._act_trip_planner]),
            ("coord_converter",   "shortcut_coord_converter",   [self._act_coord_converter]),
            ("projection",        "shortcut_projection",        [self._act_projection]),
            ("maximize_map",      "shortcut_maximize_map",      [self._act_maximize_map]),
            ("popout_map",        "shortcut_popout_map",        [self._act_popout_map]),
            ("autofit_columns",   "shortcut_autofit_columns",   [self._act_autofit_columns]),
            # Issue #1314: GSAK-style keys for the user flags.
            ("show_flagged",      "shortcut_show_flagged",      [self._act_show_flagged]),
            ("flag_filtered",     "shortcut_flag_filtered",     [self._act_flag_filtered]),
            ("unflag_filtered",   "shortcut_unflag_filtered",   [self._act_unflag_filtered]),
            ("clear_flags",       "shortcut_clear_flags",       [self._act_clear_flags]),
        ]

    # Issue #1314: settings keys whose default shortcut is set here rather
    # than when the action is created — see _apply_user_flag_shortcut_defaults().
    _USER_FLAG_SHORTCUT_KEYS = ("show_flagged", "flag_filtered", "unflag_filtered", "clear_flags")

    def _apply_user_flag_shortcut_defaults(self) -> None:
        """Issue #1314: give the User Flags actions their GSAK-style default
        keys (F8, Shift+F6, Shift+F7, F7), unless the user chose their own
        in Keyboard Shortcuts, or already uses the key for a macro — the
        issue's own workaround binds a macro to F8. Two actions with the
        same key would both stop working (issue #678)."""
        from PySide6.QtCore import QSettings
        from opensak.gui.dialogs.shortcuts_dialog import _DEFAULTS
        s = QSettings("OpenSAK Project", "OpenSAK")
        macro_keys = {
            seq.toString(QKeySequence.SequenceFormat.PortableText)
            for act in self._macro_shortcut_actions for seq in act.shortcuts()
        }
        for key, _label, actions in self._shortcut_registry:
            # Issue #1336: a saved value, also an empty one (a key the user
            # removed), is the user's choice and wins over the default.
            if key not in self._USER_FLAG_SHORTCUT_KEYS or s.value(f"shortcuts/{key}") is not None:
                continue
            default = QKeySequence(_DEFAULTS[key])
            if default.toString(QKeySequence.SequenceFormat.PortableText) in macro_keys:
                continue
            for act in actions:
                act.setShortcut(default)

    def _apply_saved_shortcuts(self) -> None:
        from PySide6.QtCore import QSettings
        s = QSettings("OpenSAK Project", "OpenSAK")
        for key, _label, actions in self._shortcut_registry:
            saved = s.value(f"shortcuts/{key}")
            if saved is None:
                continue  # never changed: the action keeps its default key
            # Issue #1336: an empty value is a key the user removed in
            # Keyboard Shortcuts — it must stay removed after a restart.
            seq = QKeySequence(str(saved)) if saved else QKeySequence()
            for act in actions:
                act.setShortcut(seq)

    def _open_shortcuts(self) -> None:
        from opensak.gui.dialogs.shortcuts_dialog import ShortcutsDialog
        from PySide6.QtCore import QSettings
        portable = QKeySequence.SequenceFormat.PortableText
        before = {
            key: actions[0].shortcut().toString(portable)
            for key, _label, actions in self._shortcut_registry
        }
        dlg = ShortcutsDialog(self._shortcut_registry, self)
        if dlg.exec():
            new_shortcuts = dlg.get_shortcuts()
            s = QSettings("OpenSAK Project", "OpenSAK")
            for key, _label, actions in self._shortcut_registry:
                seq_str = new_shortcuts.get(key, "")
                if seq_str:
                    s.setValue(f"shortcuts/{key}", seq_str)
                elif before[key]:
                    # Issue #1336: the user removed the key. Save it as an
                    # empty value — removing the setting meant "use the
                    # default", so the default key came back at next start.
                    s.setValue(f"shortcuts/{key}", "")
                # No key before and none now: leave the setting as it is,
                # so a user-flag action that gave its default key to a
                # macro (#1314) still gets it back if the macro goes.
                seq = QKeySequence(seq_str) if seq_str else QKeySequence()
                for act in actions:
                    act.setShortcut(seq)

    def _reload_home_combo(self) -> None:
        """Genindlæs hjemmepunkts-dropdown fra settings.

        Issue #511: hvis det aktive centerpunkt er en cache sat via
        højreklik (dvs. dets navn ikke findes i de gemte hjemmepunkter),
        indsættes det som en midlertidig ekstra post øverst, så den valgte
        cache forbliver synlig som aktivt centrum indtil brugeren vælger et
        gemt hjemmepunkt eller en ny cache.
        """
        s = get_settings()
        points = sort_home_points(s.home_points)
        active = s.active_home_name
        self._home_combo.blockSignals(True)
        self._home_combo.clear()
        if not points:
            self._home_combo.addItem(tr("toolbar_home_no_points"), None)
        else:
            for p in points:
                self._home_combo.addItem(p.name, p.name)
        if active and not any(
            self._home_combo.itemData(i) == active
            for i in range(self._home_combo.count())
        ):
            self._home_combo.insertItem(0, active, active)
        # Sæt aktiv
        for i in range(self._home_combo.count()):
            if self._home_combo.itemData(i) == active:
                self._home_combo.setCurrentIndex(i)
                break
        self._home_combo.blockSignals(False)
        self._sync_active_home_coords()

    def _sync_active_home_coords(self) -> None:
        # _reload_home_combo blocks signals, so _on_home_changed never fires
        # during a reload. This ensures home_lat/home_lon always reflect the
        # active home point before _update_distances reads them.
        s = get_settings()
        name = s.active_home_name
        if not name:
            # Issue #962: with no active home point (e.g. after the settings
            # were reset, or a database whose per-database settings were
            # lost), nothing matched in _reload_home_combo(), so Qt simply
            # showed the first point, usually "★ Home", as if it were
            # selected. home_lat/home_lon then fell back to the built-in
            # default and distances were calculated from there, while
            # re-selecting the shown point fired no signal. Make the point
            # the drop-down shows the active one, so what the user sees is
            # what OpenSAK uses. Every caller recalculates distances
            # afterwards (startup, database switch, Settings closed).
            name = self._home_combo.currentData() or ""
            if not name:
                return  # no points at all — nothing to activate
        for p in s.home_points:
            if p.name == name:
                if p.name == "★ Home":
                    real = s.get_gc_home_point()
                    s.set_active_home(real if real else p)
                else:
                    s.set_active_home(p)
                return

    def _on_home_changed(self, index: int) -> None:
        """Skift aktivt hjemmepunkt — gem per-db og pan kort."""
        name = self._home_combo.itemData(index)
        if not name:
            return
        s = get_settings()
        for p in s.home_points:
            if p.name == name:
                # ★ Home: brug koordinater fra gc_home_location
                if p.name == "★ Home":
                    real = s.get_gc_home_point()
                    point = real if real else p
                else:
                    point = p
                # Gem via settings API
                s.set_active_home(point)
                # Pan kort til ny lokation — INGEN HTML reload
                self._map_widget.pan_to_location(point.lat, point.lon, point.name)
                from opensak.db.database import recalculate_distances
                recalculate_distances(point.lat, point.lon)
                # Opdater distances i cache-listen
                self._refresh_cache_list()
                self._update_info_bar()
                self._statusbar.showMessage(
                    tr("status_home_changed", name=point.name), 3000
                )
                break

    def _set_cache_as_center(self, cache) -> None:
        """Sæt en cache som aktivt centerpunkt (issue #511 — GSAK's
        CenterPoint > Current Cache, tilgået via højreklik i tabellen).

        Genbruger nøjagtig samme mekanisme som skift af hjemmepunkt
        (_on_home_changed): opdaterer home_lat/home_lon — hvilket driver
        både Distance-kolonnen og info-barens "Centerpunkt"-visning — og
        genberegner/persisterer afstand+bearing for alle caches. Punktet er
        ikke et gemt hjemmepunkt, så det optræder ikke i Settings' liste,
        men vises som et midlertidigt valg i hjem-dropdownen og info-baren
        indtil brugeren vælger et andet punkt (gemt hjemmepunkt eller en ny
        cache).
        """
        if cache.latitude is None or cache.longitude is None:
            return
        from opensak.gui.settings import HomePoint
        label = f"📍 {cache.gc_code} — {cache.name}".strip(" —")
        self._activate_center(HomePoint(label, cache.latitude, cache.longitude))

    def _activate_center(self, point) -> None:
        """Make *point* (a HomePoint, saved or not) the active centre: store
        it, show it in the drop-down, pan the map and recalculate and store
        distance and bearing for every cache."""
        s = get_settings()
        s.set_active_home(point)
        self._reload_home_combo()
        self._map_widget.pan_to_location(point.lat, point.lon, point.name)
        from opensak.db.database import recalculate_distances
        recalculate_distances(point.lat, point.lon)
        self._refresh_cache_list()
        self._update_info_bar()
        self._statusbar.showMessage(
            tr("status_home_changed", name=point.name), 3000
        )

    def _initial_load(self) -> None:
        """Første load ved opstart — vent på kort hvis ikke klar.

        Issue #579: en fuld distance-genberegning er dyr på store databaser
        (mange individuelle UPDATE-statements) og er redundant ved almindelig
        opstart, da recalculate_distances() allerede køres ved import,
        hjemmepunkt-skift og lukning af Settings — dvs. de persisterede
        distance/bearing-værdier er i forvejen opdaterede. Vi genberegner
        derfor kun hvis distances_up_to_date() ikke kan bekræfte det (fx en
        database synkroniseret fra en anden maskine med et andet
        hjemmepunkt).
        """
        logger.info("mainwindow: _initial_load starting")
        _t0 = time.monotonic()
        s = get_settings()
        if s.home_lat and s.home_lon:
            from opensak.db.database import recalculate_distances, distances_up_to_date
            if not distances_up_to_date(s.home_lat, s.home_lon):
                logger.info("mainwindow: distances stale, recalculating")
                recalculate_distances(s.home_lat, s.home_lon)
            else:
                logger.info("mainwindow: distances already up to date, skipping recalc")
        logger.info(
            "mainwindow: _initial_load pre-refresh done (+%.2fs)",
            time.monotonic() - _t0,
        )
        if not self._map_widget.is_ready():
            logger.info("mainwindow: map not ready, deferring refresh")
            self._map_widget.set_pending_refresh(self._refresh_cache_list)
        else:
            self._refresh_cache_list()
        logger.info(
            "mainwindow: _initial_load done (+%.2fs total)", time.monotonic() - _t0,
        )

    def _check_setup_complete(self) -> None:
        """Vis velkomst-dialog hvis setup mangler."""
        from opensak.gui.settings import get_settings
        s = get_settings()
        if not s.is_setup_complete():
            from opensak.gui.icon import OpenSAKMessageBox
            msg = OpenSAKMessageBox(self)
            msg.setWindowTitle(tr("setup_welcome_title"))
            msg.setText(tr("setup_welcome_msg"))
            msg.setStandardButtons(
                OpenSAKMessageBox.StandardButton.Ok |
                OpenSAKMessageBox.StandardButton.Cancel
            )
            msg.button(OpenSAKMessageBox.StandardButton.Ok).setText(
                tr("setup_open_settings")
            )
            if msg.exec() == OpenSAKMessageBox.StandardButton.Ok:
                self._open_settings()

    def _next_cw_id(self) -> str:
        """Return the next available CWnnn id for the active database."""
        from opensak.db.database import get_session
        from opensak.db.models import Cache
        import re
        with get_session() as session:
            rows = (
                session.query(Cache.gc_code)
                .filter(Cache.gc_code.like("CW%"))
                .all()
            )
        nums = []
        for (gc,) in rows:
            m = re.fullmatch(r"CW(\d+)", gc or "")
            if m:
                nums.append(int(m.group(1)))
        nxt = max(nums, default=0) + 1
        return f"CW{nxt:03d}"

    def _add_waypoint(self) -> None:
        from opensak.gui.dialogs.waypoint_dialog import WaypointDialog
        from opensak.db.database import get_session
        from opensak.db.models import Cache
        dlg = WaypointDialog(self, next_cw_id=self._next_cw_id())
        if dlg.exec():
            data = dlg.get_data()
            with get_session() as session:
                existing = session.query(Cache).filter_by(
                    gc_code=data["gc_code"]
                ).first()
                if existing:
                    QMessageBox.warning(
                        self,
                        tr("wp_already_exists_title"),
                        tr("wp_already_exists_msg", gc_code=data["gc_code"])
                    )
                    return
                cache = Cache(**data)
                session.add(cache)
                session.flush()   # save_related() har brug for cache.id
                dlg.save_related(session, cache)
            # #1028: custom fields live in the companion, written second
            self._report_custom_save(dlg.save_custom(data["gc_code"]))
            # Issue #662: a newly added cache/custom waypoint had no
            # distance/bearing computed, so it sorted to the bottom of the
            # list (as if distance were unset) until the user switched the
            # center/home point away and back, which happens to trigger a
            # full recalculate_distances() pass. Same pattern already used
            # after import (_refresh_after_import()) and after switching
            # home/center point — applied here too so a freshly added cache
            # shows its distance immediately.
            from opensak.gui.settings import get_settings
            s = get_settings()
            if s.home_lat and s.home_lon:
                from opensak.db.database import recalculate_distances
                recalculate_distances(s.home_lat, s.home_lon)
            self._refresh_cache_list()
            self._statusbar.showMessage(
                tr("status_cache_added", gc_code=data["gc_code"]), 3000
            )

    def _report_custom_save(self, error: Optional[str]) -> None:
        """Show why the Edit cache dialog's custom fields weren't saved."""
        if error:
            QMessageBox.warning(self, tr("warning"), error)

    def _edit_waypoint(self) -> None:
        cache = self._cache_table.selected_cache()
        if not cache:
            return
        self._edit_waypoint_from_cache(cache)

    def _edit_waypoint_from_cache(self, cache) -> None:
        """Åbn WaypointDialog for en given cache (bruges fra menu og højreklik)."""
        from opensak.gui.dialogs.waypoint_dialog import WaypointDialog
        from opensak.db.database import get_session
        from opensak.db.models import Cache

        # apply_filters() defer()'er short_description/long_description/
        # encoded_hints i listevisningen (ydelse på store DB'er). Cache-objektet
        # fra tabel-rækken kan derfor IKKE bruges direkte her — _populate() ville
        # udløse et forsinket load på en allerede lukket session og kaste
        # DetachedInstanceError. Genindlæs altid en komplet kopi først,
        # samme mønster som _on_cache_selected()/_load_full_cache().
        full_cache = self._load_full_cache(cache.gc_code)
        if not full_cache:
            return

        dlg = WaypointDialog(self, cache=full_cache)
        if dlg.exec():
            data = dlg.get_data()
            with get_session() as session:
                c = session.query(Cache).filter_by(
                    gc_code=data["gc_code"]
                ).first()
                if c:
                    for field, value in data.items():
                        if field != "gc_code":
                            setattr(c, field, value)
                    # UserNote (note + korrigerede koordinater) og child-waypoints
                    dlg.save_related(session, c)
            # #1028: custom fields live in the companion, written second
            self._report_custom_save(dlg.save_custom(data["gc_code"]))
            # Issue #662 follow-up: same stale-distance issue as adding a
            # new cache — editing coordinates left Cache.distance/bearing
            # unchanged until the center/home point was switched away and
            # back. recalculate_distances() recomputes for every cache in
            # the database (a full batch SQL update, not just this one row),
            # same as after import/center-point-change — acceptable here
            # since it's still a single fast batched query, not a per-row
            # round trip.
            from opensak.gui.settings import get_settings
            s = get_settings()
            if s.home_lat and s.home_lon:
                from opensak.db.database import recalculate_distances
                recalculate_distances(s.home_lat, s.home_lon)
            self._refresh_cache_list()
            # Detaljepanel/kort viser ellers de gamle waypoints, noter og
            # korrigerede koordinater indtil cachen vælges igen.
            self._on_found_status_changed(data["gc_code"])
            self._statusbar.showMessage(
                tr("status_cache_updated", gc_code=data["gc_code"]), 3000
            )

    def _delete_waypoint(self) -> None:
        """Waypoint → Delete cache… / the Delete key: the selected cache."""
        cache = self._cache_table.selected_cache()
        if not cache:
            return
        self._delete_cache(cache)

    def _delete_cache(self, cache: Cache) -> None:
        """Ask, then delete *cache*. Also used by the cache list's context
        menu (#693), which passes the cache that was right-clicked."""
        from opensak.db.database import get_session
        from opensak.db.models import Cache
        reply = QMessageBox.question(
            self,
            tr("wp_delete_title"),
            tr("wp_delete_msg", gc_code=cache.gc_code, name=cache.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            with get_session() as session:
                c = session.query(Cache).filter_by(
                    gc_code=cache.gc_code
                ).first()
                if c:
                    session.delete(c)
            self._detail_panel.clear()
            self._act_wp_edit.setEnabled(False)
            self._act_wp_delete.setEnabled(False)
            self._refresh_cache_list(offer_clear_if_empty=True)
            self._statusbar.showMessage(
                tr("status_cache_deleted", gc_code=cache.gc_code), 3000
            )

    def _delete_flagged_caches(self) -> None:
        """Slet alle caches med Flag=True i det aktive filter."""
        caches = self._cache_table.get_flagged_caches()
        if not caches:
            QMessageBox.information(
                self,
                tr("delete_flagged_title"),
                tr("delete_flagged_none"),
            )
            return
        reply = QMessageBox.question(
            self,
            tr("delete_flagged_title"),
            tr("delete_flagged_msg", count=len(caches)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            gc_codes = [c.gc_code for c in caches]
            self._bulk_delete_caches(gc_codes)
            self._detail_panel.clear()
            self._act_wp_edit.setEnabled(False)
            self._act_wp_delete.setEnabled(False)
            self._refresh_cache_list(offer_clear_if_empty=True)
            self._statusbar.showMessage(
                tr("status_deleted_count", count=len(gc_codes)), 3000
            )

    def _delete_filtered_caches(self) -> None:
        """Slet alle caches i det aktive filter (uanset flag)."""
        caches = self._cache_table.get_all_caches()
        if not caches:
            QMessageBox.information(
                self,
                tr("delete_filtered_title"),
                tr("delete_filtered_none"),
            )
            return
        reply = QMessageBox.question(
            self,
            tr("delete_filtered_title"),
            tr("delete_filtered_msg", count=len(caches)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            gc_codes = [c.gc_code for c in caches]
            self._bulk_delete_caches(gc_codes)
            self._detail_panel.clear()
            self._act_wp_edit.setEnabled(False)
            self._act_wp_delete.setEnabled(False)
            self._refresh_cache_list(offer_clear_if_empty=True)
            self._statusbar.showMessage(
                tr("status_deleted_count", count=len(gc_codes)), 3000
            )

    def _bulk_delete_caches(self, gc_codes: list[str]) -> None:
        """Delete caches and all child records by GC codes (bulk SQL).

        #645: the delete runs on the GUI thread, about 2 s for 60,000 caches
        and longer on a slow disk or with a virus scanner, so a wait cursor
        and a status message show that OpenSAK is working. The status bar is
        repainted directly rather than through processEvents(), so no other
        event (a refresh result, a click) runs in the middle of the delete.
        """
        from opensak.db.cache_delete import delete_caches
        from opensak.db.database import optimize_database
        self._statusbar.showMessage(tr("status_deleting_count", count=len(gc_codes)))
        self._statusbar.repaint()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            with get_session() as session:
                delete_caches(session, gc_codes)
            optimize_database()   # #1048
        finally:
            QApplication.restoreOverrideCursor()

    def _set_flag_for_filtered(self, flagged: bool) -> None:
        """Issue #293: set or clear the user flag on every cache in the
        active filter (as shown in the grid), after a confirmation."""
        from opensak.db.user_flags import set_user_flag

        title = tr("action_flag_filtered" if flagged else "action_unflag_filtered").rstrip("…")
        caches = self._cache_table.get_all_caches()
        if not caches:
            QMessageBox.information(self, title, tr("delete_filtered_none"))
            return
        reply = QMessageBox.question(
            self,
            title,
            tr("flag_filtered_msg" if flagged else "unflag_filtered_msg", count=len(caches)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        changed = set_user_flag((c.gc_code for c in caches), flagged)
        self._refresh_cache_list(offer_clear_if_empty=True)
        self._statusbar.showMessage(
            tr("status_flags_set" if flagged else "status_flags_unset", count=changed), 3000
        )

    def _show_flagged_only(self) -> None:
        """Issue #1314: filter the list to the flagged caches, like F8 in
        GSAK. Clear filter (Esc) goes back to all caches."""
        from opensak.db.models import Cache as CacheModel
        from opensak.filters.engine import UserFlagFilter
        with get_session() as session:
            any_flagged = session.query(CacheModel.id).filter(
                CacheModel.user_flag == True  # noqa: E712
            ).first() is not None
        if not any_flagged:
            # Not the "no results" dialog of Set filter: there is nothing
            # to adjust, and a hotkey shouldn't open a dialog.
            self._statusbar.showMessage(tr("filter_lp_no_flagged"), 5000)
            return
        fs = FilterSet(mode="AND")
        fs.add(UserFlagFilter(True))
        # #1308: a label, not a saved profile.
        self._on_filter_applied(fs, self._current_sort, "", label=tr("filter_label_flagged"))

    def _clear_all_flags(self) -> None:
        """Fjern alle flag (user_flag=False) på alle caches i aktiv database."""
        reply = QMessageBox.question(
            self,
            tr("action_clear_flags").rstrip("…"),
            tr("clear_flags_msg"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            from opensak.db.models import Cache as CacheModel
            with get_session() as session:
                session.query(CacheModel).filter(
                    CacheModel.user_flag == True  # noqa: E712
                ).update({CacheModel.user_flag: False}, synchronize_session=False)
            self._refresh_cache_list(offer_clear_if_empty=True)
            self._statusbar.showMessage(tr("status_flags_cleared"), 3000)

    def _open_move_caches_dialog(self) -> None:
        """Open the Move Caches dialog."""
        self._open_move_or_copy_dialog(copy_only=False)

    def _open_copy_caches_dialog(self) -> None:
        """Open the Copy Caches dialog."""
        self._open_move_or_copy_dialog(copy_only=True)

    def _open_move_or_copy_dialog(self, copy_only: bool) -> None:
        """Open the Move/Copy Caches dialog."""
        from opensak.gui.dialogs.move_caches_dialog import MoveCachesDialog

        selected = self._cache_table.selected_cache()
        selected_gc = selected.gc_code if selected else None
        flagged = [c.gc_code for c in self._cache_table.get_flagged_caches()]
        all_codes = [c.gc_code for c in self._cache_table.get_all_caches()]

        dlg = MoveCachesDialog(
            self,
            selected_gc_code=selected_gc,
            flagged_gc_codes=flagged,
            all_gc_codes=all_codes,
            copy_only=copy_only,
        )
        dlg.caches_moved.connect(self._on_caches_moved)
        dlg.exec()

    def _on_caches_moved(self) -> None:
        """Refresh UI after caches were moved/copied to another database."""
        self._detail_panel.clear()
        self._act_wp_edit.setEnabled(False)
        self._act_wp_delete.setEnabled(False)
        self._refresh_cache_list(offer_clear_if_empty=True)

    def _on_flags_changed(self) -> None:
        """Opdatér statuslinjen når et flag toggler."""
        flagged = len(self._cache_table.get_flagged_caches())
        total = self._cache_table.row_count()
        if flagged:
            self._statusbar.showMessage(
                tr("status_flagged_count", flagged=flagged, total=total), 3000
            )
        self._update_info_bar()

    def _on_sort_changed(self, col_id: str, ascending: bool) -> None:
        """Kaldes når brugeren klikker en kolonneheader i tabellen."""
        self._current_sort = SortSpec(col_id, ascending=ascending)
        self._save_sort_for_active_db()

    def _save_sort_for_active_db(self) -> None:
        """Gem aktuel sortering og aktivt filter-profil for den aktive database.

        Since #659 stored inside the database file (db_settings), so it
        travels with the database when it's copied, moved or restored.
        """
        from opensak.db import db_settings
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        if not manager.active:
            print("DEBUG save: no active database")
            return
        path = manager.active.path
        for suffix, value in (
            ("field",          self._current_sort.field),
            ("ascending",      self._current_sort.ascending),
            ("filter_profile", self._active_filter_name),
        ):
            db_settings.set_value(
                f"sort.{suffix}", db_settings.legacy_sort_key(path, suffix), value
            )

    def _load_sort_for_active_db(self) -> None:
        """Indlaes gemt sortering og filter-profil for den aktive database (#659: fra databasefilen)."""
        from opensak.db import db_settings
        from opensak.db.manager import get_db_manager
        from opensak.filters.engine import FilterProfile
        manager = get_db_manager()
        if not manager.active:
            print("DEBUG load: no active database")
            return
        path = manager.active.path

        def _get(suffix: str, default: object) -> object:
            return db_settings.get_value(
                f"sort.{suffix}", db_settings.legacy_sort_key(path, suffix), default
            )

        field = str(_get("field", "name"))
        asc_raw = _get("ascending", True)
        ascending = asc_raw if isinstance(asc_raw, bool) else str(asc_raw).lower() in ("true", "1", "yes")
        try:
            self._current_sort = SortSpec(field, ascending=ascending)
        except ValueError as e:
            # Ukendt sort-felt — kan opstå hvis opensak.json (delt på tværs af
            # installerede versioner) er blevet skrevet af en nyere version med
            # et sort-felt denne version ikke kender endnu (fixes crash on
            # startup, se #498). Falder tilbage til default og retter den
            # gemte værdi, så det ikke gentager sig ved næste opstart.
            print(f"DEBUG load: unknown sort field {field!r} ignored ({e}); using 'name'")
            field = "name"
            self._current_sort = SortSpec(field, ascending=ascending)
            db_settings.set_value(
                "sort.field", db_settings.legacy_sort_key(path, "field"), field
            )
        # Genanvend sort-indikatoren i tabellen hvis den allerede er loaded
        if hasattr(self, "_cache_table"):
            self._cache_table.apply_sort(field, ascending)
        # Genindlæs gemt filter-profil for denne database
        profile_name = str(_get("filter_profile", ""))
        if profile_name:
            paths = FilterProfile.list_profiles()
            for path in paths:
                try:
                    profile = FilterProfile.load(path)
                    if profile.name == profile_name:
                        self._current_filterset = profile.filterset
                        # Behold databasens gemte kolonne-sortering — profilens
                        # sort er altid "name" (filter-dialogen har ingen
                        # sort-valg) og ville ellers overskrive brugerens valg.
                        self._active_filter_name = profile.name
                        self._filter_label = ""
                        self._set_clear_filter_active(True)
                        if hasattr(self, "_filter_lbl"):
                            self._filter_lbl.setText(f"🔍 {profile.name}")
                        if hasattr(self, "_filter_profile_combo"):
                            self._populate_filter_profile_combo(select_name=profile.name)
                        return
                except Exception as e:
                    print(f"DEBUG load: error loading {path}: {e}")
        # Ingen gemt profil — nulstil filter
        self._current_filterset = FilterSet()
        self._active_filter_name = ""
        self._filter_label = ""
        self._set_clear_filter_active(self._has_active_filter())
        if hasattr(self, "_filter_lbl"):
            self._filter_lbl.setText("")
        if hasattr(self, "_filter_profile_combo"):
            self._populate_filter_profile_combo(select_name=None)

    # ── Trip Planner guard ────────────────────────────────────────────────────

    def _trip_planner_active(self) -> bool:
        """Returnerer True hvis Trip Planner vinduet er åbent."""
        return (
            hasattr(self, "_trip_planner_win")
            and self._trip_planner_win is not None
            and self._trip_planner_win.isVisible()
        )

    def _warn_trip_planner_active(self) -> None:
        """Bringer Trip Planner i forgrunden og viser en statusbar-besked."""
        if self._trip_planner_win is not None:
            self._trip_planner_win.raise_()
            self._trip_planner_win.activateWindow()
        self._statusbar.showMessage(tr("trip_planner_close_first"), 3000)

    # ── Dialog åbne-metoder ────────────────────────────────────────────────────

    def _open_filter_dialog(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        self._show_filter_dialog(self._current_filterset, self._active_filter_name)

    def _show_filter_dialog(self, filterset, active_name: str,
                            initial_tab: Optional[str] = None) -> None:
        """Åbn "Set filter"-dialogen forudfyldt med et givet filterset/navn.

        Delt af den normale menu-indgang (_open_filter_dialog) og af
        _on_filter_applied's "0 resultater"-genåbning (issue #444), så
        brugerens netop indtastede — men afviste — kriterier ikke går tabt.
        """
        from opensak.gui.dialogs.filter_dialog import FilterDialog
        dlg = FilterDialog(
            self, filterset, active_name,
            current_cache=self._cache_table.selected_cache(),
            map_caches=self._map_widget.loaded_caches(),
            initial_tab=initial_tab,
        )
        dlg.filter_applied.connect(self._on_filter_applied)
        dlg.profile_deleted.connect(self._on_profile_deleted)
        dlg.profile_saved.connect(self._on_profile_saved)
        dlg.exec()

    def _update_map_filter_shape(self) -> None:
        """Show the active filter's line/polygon shape on the map (or remove
        it when the active filter has none)."""
        lp = _find_line_polygon_filter(self._current_filterset)
        if lp is None:
            self._map_widget.set_filter_shape(None)
        else:
            self._map_widget.set_filter_shape(lp.mode, lp.points)

    def _filter_by_map_shape(self, mode: str, points: list) -> None:
        """"Filter by this shape" on the map: open "Set filter" with the
        active filter's criteria plus the drawn shape in the Line/Polygon
        tab. The distance and "Exclude" of an active line/polygon filter are
        kept; it is the shape that is replaced."""
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.filters.engine import FilterSet, LinePolygonFilter
        from opensak.filters.line_polygon import format_points_text
        from opensak.gui.dialogs.filter_dialog import _LP_DEFAULT_DISTANCE
        active = self._current_filterset
        filterset = FilterSet(active.mode, active.negate)
        distance_km = _LP_DEFAULT_DISTANCE * (1.60934 if get_settings().use_miles else 1.0)
        exclude = False
        for f in active._filters:
            if isinstance(f, LinePolygonFilter):
                distance_km, exclude = f.distance_km, f.exclude
            else:
                filterset.add(f)
        try:
            filterset.add(LinePolygonFilter(
                points, mode, distance_km, exclude=exclude,
                text=format_points_text(mode, points),
            ))
        except ValueError:
            return  # too few points — the map only offers this for valid shapes
        self._show_filter_dialog(filterset, "", initial_tab="line_polygon")

    def _on_filter_applied(self, filterset, sort, profile_name: str,
                           label: str = "") -> None:
        with get_session() as session:
            # `sort` from the dialog is always SortSpec("name") — ignore it
            # and keep the user's column sort for this database.
            caches = apply_filters_auto(
                session, self._with_search_boxes(filterset), self._current_sort,
                columns=self._visible_table_columns(),
            )

        if not caches:
            # Issue #444: match GSAK's behavior — warn instead of silently
            # switching to an empty view, and reopen "Set filter" with the
            # same (not-yet-applied) criteria still filled in so the user
            # can adjust them, rather than committing to a filter that
            # hides every cache. The current view/filter is left untouched.
            QMessageBox.warning(
                self, tr("filter_no_results_title"), tr("filter_no_results_msg")
            )
            QTimer.singleShot(0, lambda: self._show_filter_dialog(filterset, profile_name))
            return

        self._show_filter_result(filterset, profile_name, caches, label=label)

    def _show_filter_result(self, filterset, profile_name: str, caches: list,
                            label: str = "") -> None:
        """Make *filterset* the active filter and show its (non-empty) *caches*,
        queried with _with_search_boxes().

        Shared by the "Set filter" dialog, the status-bar count clicks and
        Lua macros (opensak.filter).

        #1308: *profile_name* is a saved profile that *filterset* is, as it
        is, or "" for any other filter; only a profile name becomes the
        active profile (toolbar dropdown) and is stored for the database.
        *label* names a filter that is not a profile, in the 🔍 label, the
        info bar, opensak.filter_name() and {filter} in export file names.
        """
        self._current_filterset = filterset
        self._active_filter_name = profile_name
        self._filter_label = "" if profile_name else label
        self._save_sort_for_active_db()
        self._set_clear_filter_active(True)
        shown = self._filter_display_name() or tr("filter_active_label")
        self._filter_lbl.setText(f"🔍 {shown}")
        # Signals blocked: *caches* is already the result without a preset.
        self._quick_filter.blockSignals(True)
        self._quick_filter.setCurrentIndex(0)
        self._quick_filter.blockSignals(False)
        self._populate_filter_profile_combo(select_name=profile_name)
        self._discard_pending_refreshes()
        self._cache_table.load_caches(caches)
        self._clear_detail_if_filtered_out()
        if get_settings().map_enabled:
            self._update_map_filter_shape()
            self._map_widget.load_caches(
                self._fetch_map_caches(self._with_search_boxes(filterset), caches)
            )
        count = self._cache_table.row_count()
        if count == 1:
            self._count_lbl.setText(tr("count_cache_single"))
        else:
            self._count_lbl.setText(tr("count_caches", count=count))
        self._statusbar.showMessage(tr("status_filter_result", count=count), 3000)
        self._update_info_bar()

    def _on_profile_saved(self, name: str) -> None:
        """Reagér på at en ny filter-profil er gemt i "Set filter"-dialogen.

        Fires uanset om dialogen efterfølgende lukkes med Apply eller bare
        Close/Escape (issue #682), samme mønster som _on_profile_deleted
        (#491). Opdaterer kun toolbar-dropdownen, så den nye profil
        dukker op med det samme — rører ikke det aktive filter/cache-listen,
        da et gem ikke i sig selv skal anvende profilen.
        """
        self._populate_filter_profile_combo(select_name=self._active_filter_name or None)

    def _on_profile_deleted(self, name: str) -> None:
        """Reagér på at en gemt filter-profil er slettet i "Set filter"-dialogen.

        Fires uanset om dialogen efterfølgende lukkes med Apply eller bare
        Close/Escape (issue #491). Hvis den slettede profil var det aktive
        filter i waypoint-listen, sættes filteret til None og cache-tabellen
        opdateres. Rører IKKE quick-search-felterne (GC code / navn) — kun
        det avancerede filter nulstilles, jf. _refresh_cache_list() som
        allerede kombinerer korrekt med et evt. tomt _current_filterset.
        Hvis en anden (ikke-aktiv) profil blev slettet, opdateres kun
        toolbar-dropdownen så den døde profil forsvinder derfra.
        """
        if name and name == self._active_filter_name:
            self._current_filterset = FilterSet()
            self._active_filter_name = ""
            self._filter_label = ""
            self._set_clear_filter_active(self._has_active_filter())
            self._filter_lbl.setText("")
            self._populate_filter_profile_combo(select_name=None)
            self._refresh_cache_list()
            self._statusbar.showMessage(tr("status_filter_reset"), 3000)
        else:
            self._populate_filter_profile_combo(select_name=self._active_filter_name or None)

    def _set_clear_filter_active(self, active: bool) -> None:
        """Sæt klar-filter knappens farve og tilstand — rød når aktiv, grå når inaktiv."""
        self._btn_clear_filter.setEnabled(active)
        if active:
            # Issue #559: knappen havde tidligere kun en diskret ændring i
            # tekstfarve ved mouseover og intet baggrunds-/ramme-respons —
            # i modsætning til alle andre aktive værktøjslinje-knapper, som
            # viser en tydelig hover-highlight. Tilføjet en rødtonet
            # baggrund + afrundede hjørner ved hover, så knappen ser
            # klikbar ud på linje med resten. Ingen hover-regel i "inaktiv"
            # grenen nedenfor — der er den bevidst ikke-interaktiv.
            self._btn_clear_filter.setStyleSheet(
                "QPushButton { color: #d32f2f; font-size: 14px; font-weight: bold; "
                "border: none; border-radius: 4px; }"
                "QPushButton:hover { color: #b71c1c; background-color: rgba(211, 47, 47, 0.12); }"
            )
        else:
            self._btn_clear_filter.setStyleSheet(
                "QPushButton { color: #9e9e9e; font-size: 14px; font-weight: bold; border: none; }"
            )

    def _clear_filter(self) -> None:
        self._current_filterset = FilterSet()
        self._active_filter_name = ""
        self._filter_label = ""
        for field in (self._search_gc, self._search_box):
            field.blockSignals(True)
            field.clear()
            field.blockSignals(False)
        self._where_combo.blockSignals(True)
        self._where_combo.setCurrentIndex(-1)
        self._where_combo.setEditText("")
        self._where_combo.blockSignals(False)
        self._where_sql_applied = ""
        self._set_where_error(None)
        self._quick_filter.blockSignals(True)
        self._quick_filter.setCurrentIndex(0)
        self._quick_filter.blockSignals(False)
        self._set_clear_filter_active(False)
        self._filter_lbl.setText("")
        self._populate_filter_profile_combo(select_name=None)
        # Bug reported on Facebook: clearing the filter (red X / "None" in
        # the dropdown / Escape / the status-bar "All" click) only reset it
        # in the current view — the per-database saved profile reference in
        # opensak.json was never updated, so switching away and back to the
        # same database silently reapplied the filter that had just been
        # cleared. Persist the cleared state immediately, same as selecting
        # a saved profile already does in _on_filter_profile_combo_changed().
        self._save_sort_for_active_db()
        self._refresh_cache_list()
        self._statusbar.showMessage(tr("status_filter_reset"), 3000)

    def _filter_display_name(self) -> str:
        """#1308: the active filter's name for display — the saved profile,
        else the label of a status-bar click or macro filter, else ""."""
        return self._active_filter_name or self._filter_label

    def _is_saved_profile(self, name: str, filterset: FilterSet) -> bool:
        """#1308: True if *name* is a saved filter profile and *filterset* has
        exactly its criteria — e.g. opensak.filter_profile(), or a restored
        filter that was a profile. A macro label that happens to match a
        profile name, with other criteria, is not that profile."""
        if not name:
            return False
        from opensak.filters.engine import FilterProfile
        for path in FilterProfile.list_profiles():
            try:
                profile = FilterProfile.load(path)
            except Exception:
                continue
            if profile.name == name:
                return profile.filterset.to_dict() == filterset.to_dict()
        return False

    def _has_active_filter(self) -> bool:
        """True if any filter is in effect: a saved profile, an unsaved
        filter, a search box or a quick-filter preset (issue #1242)."""
        return bool(self._active_filter_name) or self._has_unsaved_active_filter()

    def _has_unsaved_active_filter(self) -> bool:
        """True if a filter is currently in effect that isn't a saved profile.

        Covers the three ways a filter can end up applied without going
        through "select a saved profile": an unsaved Set-filter dialog
        result, a status-bar count click (issue #270), and the quick GC
        code / name search boxes or the "Vis" quick-filter dropdown — none
        of which set _active_filter_name. Used to decide whether the
        toolbar dropdown's first entry should read "None" or "Active
        (unsaved)" (Allan/Mike: seeing "None" while a filter is visibly
        applied — red Clear button, fewer rows — was confusing).
        """
        if self._active_filter_name:
            return False  # a saved profile is selected — not "unsaved"
        if self._current_filterset.active_count() > 0:
            return True
        if self._has_quick_search():
            return True
        if hasattr(self, "_quick_filter") and self._quick_filter.currentIndex() != 0:
            return True
        return False

    def _update_filter_combo_placeholder(self) -> None:
        """Refresh only the dropdown's first entry ('None' / 'Active (unsaved)').

        Cheap alternative to _populate_filter_profile_combo() for callers
        (quick search box, quick-filter dropdown) that fire on every
        keystroke/selection and shouldn't re-read every saved profile from
        disk each time. No-op while a saved profile is actually selected —
        its name stays put.
        """
        if not hasattr(self, "_filter_profile_combo"):
            return
        if self._filter_profile_combo.currentIndex() != 0:
            return
        text = (tr("toolbar_filter_combo_active") if self._has_unsaved_active_filter()
                else tr("toolbar_filter_combo_none"))
        self._filter_profile_combo.blockSignals(True)
        self._filter_profile_combo.setItemText(0, text)
        self._filter_profile_combo.blockSignals(False)

    def _populate_filter_profile_combo(self, select_name: str | None = None) -> None:
        """Genindlæs alle gemte filter-profiler i toolbar-dropdown.

        Kalder blockSignals for at undgå at currentIndexChanged-signalet
        afirer mens vi udfylder listen.
        """
        from opensak.filters.engine import FilterProfile
        self._filter_profile_combo.blockSignals(True)
        self._filter_profile_combo.clear()
        none_text = (tr("toolbar_filter_combo_active") if self._has_unsaved_active_filter()
                     else tr("toolbar_filter_combo_none"))
        self._filter_profile_combo.addItem(none_text, userData=None)
        paths = FilterProfile.list_profiles()
        for path in paths:
            try:
                profile = FilterProfile.load(path)
                self._filter_profile_combo.addItem(profile.name, userData=path)
            except Exception:
                pass
        # Sæt valgt element
        if select_name:
            idx = self._filter_profile_combo.findText(select_name)
            self._filter_profile_combo.setCurrentIndex(idx if idx >= 0 else 0)
        else:
            self._filter_profile_combo.setCurrentIndex(0)
        self._filter_profile_combo.blockSignals(False)

    def _on_filter_profile_combo_changed(self, index: int) -> None:
        """Bruger har valgt en profil i toolbar-dropdown — anvend filteret øjeblikkeligt."""
        if index == 0:
            # "Ingen" valgt — ryd aktivt filter
            self._clear_filter()
            return
        path = self._filter_profile_combo.itemData(index)
        if path is None:
            return
        from opensak.filters.engine import FilterProfile
        try:
            profile = FilterProfile.load(path)
        except Exception as exc:
            self._statusbar.showMessage(str(exc), 4000)
            return
        self._current_filterset = profile.filterset
        # Profilens sort ignoreres bevidst — se _load_sort_for_active_db().
        self._active_filter_name = profile.name
        self._filter_label = ""
        self._save_sort_for_active_db()
        self._set_clear_filter_active(True)
        self._filter_lbl.setText(f"🔍 {profile.name}")
        # Signals blocked so the preset reset doesn't refresh as well (#1242).
        self._quick_filter.blockSignals(True)
        self._quick_filter.setCurrentIndex(0)
        self._quick_filter.blockSignals(False)
        self._refresh_cache_list()

    def _open_column_chooser(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.column_dialog import ColumnChooserDialog
        dlg = ColumnChooserDialog(self)
        accepted = dlg.exec()
        # Save/Delete/Set-default inde i dialogen skriver til disk uanset om
        # dialogen i sidste ende afsluttes med OK eller Cancel, så toolbar-
        # dropdown'en genindlæses altid — ikke kun ved accept.
        self._populate_column_view_combo()
        if accepted:
            self._cache_table.reload_columns()
            # Issue #658 follow-up: reload_columns() only swaps which
            # columns are drawn — it reuses whatever cache objects are
            # already in the model. If the user just turned on "Hints" or
            # "Notes" and the currently loaded rows are LightweightCache
            # (the fast path used whenever those columns were off), the
            # very next repaint crashes with AttributeError (encoded_hints/
            # user_note.note aren't carried — see LightweightCache's
            # docstring). Re-query only when that's actually the case, so
            # the common case (resizing/reordering/hiding columns) doesn't
            # pay for an extra DB round trip it doesn't need.
            if (self._visible_table_columns() & {"hints", "notes"}
                    and self._cache_table._model.has_lightweight_caches()):
                self._refresh_table_only()

    def _autofit_columns(self) -> None:
        """Size every cache-list column to fit its contents (Ctrl+Alt+W)."""
        self._cache_table.autofit_columns()

    def _populate_column_view_combo(self) -> None:
        """Genindlæs alle gemte Column Views i toolbar-dropdown (#607).

        Vælger automatisk det gemte view, hvis den aktive databases
        nuværende kolonneopsætning (synlige kolonner, bredder,
        container/type-display) matcher et gemt view byte-for-byte —
        ellers "(Ingen)". Dette er en frisk sammenligning hver gang, ikke
        en gemt "denne DB følger dette view"-kobling (den blev bevidst
        fravalgt tidligere), så det ændrer intet ved hvordan OK/anvend
        opfører sig — det gør blot comboen til en korrekt visning af den
        aktuelle tilstand i stedet for altid at stå tomt."""
        from opensak.gui.dialogs.column_dialog import (
            ColumnView, current_column_view_match, get_default_view_name,
        )
        self._column_view_combo.blockSignals(True)
        self._column_view_combo.clear()
        self._column_view_combo.addItem(tr("column_view_none"), None)
        default_name = get_default_view_name()
        match_name = current_column_view_match()
        match_index = 0
        for path in ColumnView.list_views():
            try:
                view = ColumnView.load(path)
            except Exception:
                continue
            label = f"★ {view.name}" if default_name and view.name == default_name else view.name
            self._column_view_combo.addItem(label, path)
            if match_name and view.name == match_name:
                match_index = self._column_view_combo.count() - 1
        self._column_view_combo.setCurrentIndex(match_index)
        self._column_view_combo.blockSignals(False)

    def _on_column_view_combo_changed(self, index: int) -> None:
        """Bruger har valgt et gemt Column View i toolbar-dropdown.

        Anvendes øjeblikkeligt på den aktive database (samme effekt som at
        vælge viewet i "Vælg kolonner…"-dialogen og trykke OK), uden at
        åbne dialogen. Comboen genindlæses bagefter (i stedet for altid at
        blive nulstillet til "(Ingen)") — den vil nu naturligt vise det
        netop anvendte view som valgt, fordi databasens opsætning matcher
        det. Der er stadig ingen vedvarende kobling gemt nogen steder;
        comboen genberegner blot matchet hver gang."""
        if index == 0:
            return
        path = self._column_view_combo.itemData(index)
        if path is None:
            return
        from opensak.gui.dialogs.column_dialog import (
            ALWAYS_VISIBLE, ColumnView,
            set_visible_columns, set_column_widths,
            set_container_display, set_type_display, set_applied_view_name,
        )
        try:
            view = ColumnView.load(path)
        except Exception as exc:
            self._statusbar.showMessage(str(exc), 4000)
            self._populate_column_view_combo()
            return
        visible = list(dict.fromkeys(view.visible_columns + list(ALWAYS_VISIBLE)))
        set_visible_columns(visible)
        set_column_widths(view.widths)
        set_container_display(view.container_display)
        set_type_display(view.type_display)
        set_applied_view_name(view.name)
        self._cache_table.reload_columns()
        # Issue #658 follow-up — same reasoning as _open_column_chooser():
        # reload_columns() doesn't refetch data, so a view that turns on
        # Hints/Notes over currently-loaded LightweightCache rows needs an
        # explicit re-query to avoid an AttributeError on the next repaint.
        if (self._visible_table_columns() & {"hints", "notes"}
                and self._cache_table._model.has_lightweight_caches()):
            self._refresh_table_only()
        self._statusbar.showMessage(
            tr("status_column_view_applied", name=view.name), 3000
        )
        self._populate_column_view_combo()

    def _open_gps_export(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.gps_dialog import GpsExportDialog
        caches = [
            self._cache_table._model.cache_at(i)
            for i in range(self._cache_table.row_count())
        ]
        caches = [c for c in caches if c is not None]
        dlg = GpsExportDialog(self, caches=caches)
        dlg.exec()

    def _open_file_export(self) -> None:
        # Format (GPX / LOC / GGZ) is chosen inside the dialog.
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        caches = [
            self._cache_table._model.cache_at(i)
            for i in range(self._cache_table.row_count())
        ]
        caches = [c for c in caches if c is not None]
        if not caches:
            QMessageBox.information(
                self,
                tr("kml_no_caches_title"),
                tr("kml_no_caches_msg"),
            )
            return
        from opensak.gui.dialogs.file_export_dialog import FileExportDialog
        dlg = FileExportDialog(
            caches, parent=self, filter_name=self._filter_display_name(),
            center_name=get_settings().active_home_name or "",
        )
        dlg.exec()

    def _open_poi_export(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        caches = [
            self._cache_table._model.cache_at(i)
            for i in range(self._cache_table.row_count())
        ]
        caches = [c for c in caches if c is not None]
        if not caches:
            QMessageBox.information(
                self,
                tr("kml_no_caches_title"),
                tr("kml_no_caches_msg"),
            )
            return
        from opensak.gui.dialogs.poi_export_dialog import PoiExportDialog
        dlg = PoiExportDialog(
            caches, parent=self, filter_name=self._filter_display_name(),
            center_name=get_settings().active_home_name or "",
        )
        dlg.exec()

    def _open_kml_export(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        caches = [
            self._cache_table._model.cache_at(i)
            for i in range(self._cache_table.row_count())
        ]
        caches = [c for c in caches if c is not None]
        if not caches:
            QMessageBox.information(
                self,
                tr("kml_no_caches_title"),
                tr("kml_no_caches_msg"),
            )
            return
        from opensak.gui.dialogs.kml_export_dialog import KmlExportDialog
        dlg = KmlExportDialog(caches, parent=self)
        dlg.exec()

    def _open_trip_planner(self) -> None:
        from opensak.gui.dialogs.trip_dialog import TripPlannerDialog
        # Issue #134: only one Trip Planner window at a time — if already open,
        # just bring it to the front instead of opening a second instance.
        if (
            hasattr(self, "_trip_planner_win")
            and self._trip_planner_win is not None
            and self._trip_planner_win.isVisible()
        ):
            self._trip_planner_win.raise_()
            self._trip_planner_win.activateWindow()
            return

        caches = [
            self._cache_table._model.cache_at(i)
            for i in range(self._cache_table.row_count())
        ]
        caches = [c for c in caches if c is not None]
        # show() i stedet for exec() — ikke-modal så kortvinduet kan få fokus
        self._trip_planner_win = TripPlannerDialog(self, caches=caches)
        # Issue #676: TripPlannerDialog sætter WA_DeleteOnClose, så det
        # underliggende C++-objekt destrueres asynkront (næste event-loop-
        # iteration) efter close(). Uden dette ryddede _trip_planner_win
        # ikke sig selv, så et senere isVisible()-kald (i
        # _trip_planner_active() ovenfor, eller direkte her) kunne ramme
        # en allerede-destrueret C++ wrapper og kaste en RuntimeError —
        # "sometimes", fordi det kun sker hvis event-loopet har nået at
        # køre den udskudte sletning inden brugeren prøver at genåbne.
        # destroyed() fyrer pålideligt uanset hvornår/hvordan objektet går
        # væk, så det er det rigtige sted at nulstille referencen.
        self._trip_planner_win.destroyed.connect(self._on_trip_planner_destroyed)
        self._trip_planner_win.show()
        self._trip_planner_win.raise_()
        self._trip_planner_win.activateWindow()

    def _on_trip_planner_destroyed(self) -> None:
        self._trip_planner_win = None

    # ── Lua macros (proof of concept) — MacroHost for opensak.macro ─────────

    def _open_macro_dialog(self) -> None:
        from opensak.gui.dialogs.macro_dialog import MacroDialog
        if getattr(self, "_macro_dialog", None) is None:
            self._macro_dialog = MacroDialog(host=self, parent=self)
        self._macro_dialog.show()
        self._macro_dialog.raise_()
        self._macro_dialog.activateWindow()

    def _macro_manager_instance(self):
        """The Macro manager window, created (hidden) on first use: macro
        shortcuts run through it, so their output is there to look at."""
        from opensak.gui.dialogs.macro_manager import MacroManagerDialog
        if getattr(self, "_macro_manager", None) is None:
            self._macro_manager = MacroManagerDialog(
                host=self, parent=self,
                taken_shortcuts=self._taken_shortcuts,
                shortcuts_changed=self._macro_shortcuts_changed,
                edit_macro=self._edit_macro,
                toolbar_changed=self._macro_toolbar_changed,
            )
        return self._macro_manager

    def _open_macro_manager(self) -> None:
        manager = self._macro_manager_instance()
        manager.reload()
        manager.show()
        manager.raise_()
        manager.activateWindow()

    def _edit_macro(self, path, error: Optional[str] = None) -> None:
        """Open macro *path* in the editor (asking about unsaved changes
        there), marking the line of the Lua *error* if given."""
        self._open_macro_dialog()
        if self._macro_dialog.open_path(path) and error:
            self._macro_dialog.show_error(error)

    def _macro_shortcuts_changed(self) -> None:
        """A shortcut was set in the Macro manager: the shortcut actions, and
        the tooltip of the macro's toolbar button."""
        self._apply_macro_shortcuts()
        self._refresh_macro_toolbar()

    def _apply_macro_shortcuts(self) -> None:
        """(Re)create the main window actions behind the macro shortcuts
        set in the Macro manager."""
        from pathlib import Path
        from opensak.macro.shortcuts import macro_shortcuts
        from opensak.utils import flags
        for act in self._macro_shortcut_actions:
            self.removeAction(act)
            act.deleteLater()
        self._macro_shortcut_actions = []
        if not flags.lua_macros:
            return
        for path, seq in macro_shortcuts().items():
            act = QAction(path.stem, self)
            act.setShortcut(QKeySequence(seq))
            act.setData(str(path))
            act.triggered.connect(
                lambda _=False, p=Path(path), s=seq: self._run_macro_shortcut(p, s))
            self.addAction(act)
            self._macro_shortcut_actions.append(act)

    # ── Macros toolbar (#1271) ───────────────────────────────────────────────

    def _setup_macro_toolbar(self) -> None:
        """The Macros toolbar: one button per macro the user put on it in
        the Macro manager, in the row of the search bar. It is movable, and
        Qt keeps its place and visibility with the window state; it is
        hidden while it has no buttons."""
        tb = QToolBar(tr("macro_toolbar_title"), self)
        tb.setObjectName("macro_toolbar")
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.insertToolBar(self._search_toolbar, tb)
        self._macro_toolbar = tb
        self._macro_toolbar_actions: list[QAction] = []
        self._macro_toolbar_entries: Optional[list[tuple[str, str, str, bool]]] = None
        self._refresh_macro_toolbar()

    def _hide_empty_macro_toolbar(self) -> None:
        """After restoring the window state: a toolbar without buttons is
        never shown, nor offered in the toolbar context menu."""
        empty = not self._macro_toolbar_actions
        self._macro_toolbar.toggleViewAction().setVisible(not empty)
        if empty:
            self._macro_toolbar.setVisible(False)

    def _macro_toolbar_button_entries(self) -> list[tuple[str, str, str, bool]]:
        """(path, label, tooltip, enabled) of each button. A macro that
        can't be read, or needs a newer macro API, gets a disabled button
        whose tooltip says why."""
        from opensak.macro.metadata import read_metadata
        from opensak.macro.runtime import API_VERSION
        from opensak.macro.shortcuts import macro_shortcut
        from opensak.macro.toolbar import toolbar_macros
        from opensak.utils import flags
        if not flags.lua_macros:
            return []
        entries = []
        for path in toolbar_macros():
            info = read_metadata(path)
            label = info.name if len(info.name) <= _MACRO_BUTTON_MAX else (
                info.name[:_MACRO_BUTTON_MAX - 1].rstrip() + "…")
            if info.error:
                tip, enabled = tr("macro_mgr_unreadable", msg=info.error), False
            elif info.needs_newer_api(API_VERSION):
                tip, enabled = tr("macro_mgr_api_newer", needed=info.requires_api,
                                  have=API_VERSION), False
            else:
                tip, enabled = info.description or info.name, True
                seq = macro_shortcut(path)
                if seq:
                    tip += f" ({QKeySequence(seq).toString(QKeySequence.SequenceFormat.NativeText)})"
            if label != info.name:
                tip = f"{info.name}\n{tip}"
            entries.append((str(path), label.replace("&", "&&"), tip, enabled))
        return entries

    def _refresh_macro_toolbar(self) -> None:
        """Rebuild the buttons when the macros on the toolbar, or their
        names, descriptions or shortcuts, changed. Called when the main
        window becomes active, so a macro renamed in the editor or an
        external editor gets its new name."""
        entries = self._macro_toolbar_button_entries()
        if entries == self._macro_toolbar_entries:
            return
        self._macro_toolbar_entries = entries
        tb = self._macro_toolbar
        was_empty = not self._macro_toolbar_actions
        tb.clear()                      # the buttons and the separator after them
        for act in self._macro_toolbar_actions:
            act.deleteLater()
        self._macro_toolbar_actions = []
        from pathlib import Path
        for path_text, label, tip, enabled in entries:
            path = Path(path_text)
            act = QAction(label, tb)
            act.setToolTip(tip)
            act.setEnabled(enabled)
            act.setData(path_text)
            act.triggered.connect(lambda _=False, p=path: self._run_macro_shortcut(p))
            tb.addAction(act)
            button = tb.widgetForAction(act)
            if button is not None:
                button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                button.customContextMenuRequested.connect(
                    lambda pos, p=path, b=button: self._macro_toolbar_menu(p).exec(b.mapToGlobal(pos)))
            self._macro_toolbar_actions.append(act)
        if entries:
            tb.addSeparator()           # apart from the search fields after it
        empty = not entries
        tb.toggleViewAction().setVisible(not empty)
        if empty:
            tb.setVisible(False)
        elif was_empty:
            tb.setVisible(True)         # the user just put a macro on it

    def _macro_toolbar_changed(self) -> None:
        """A macro was put on or taken off the toolbar in the Macro manager.
        A new button shows the toolbar, also if the user had hidden it."""
        before = len(self._macro_toolbar_actions)
        self._refresh_macro_toolbar()
        if len(self._macro_toolbar_actions) > before:
            self._macro_toolbar.setVisible(True)

    def _macro_toolbar_menu(self, path) -> QMenu:
        """Right-click menu of a macro button: move it, edit the macro, or
        take it off the toolbar."""
        from opensak.macro.toolbar import move_on_toolbar, set_on_toolbar, toolbar_macros
        paths = toolbar_macros()
        index = paths.index(path) if path in paths else -1
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def rebuild() -> None:
            self._refresh_macro_toolbar()
            manager = getattr(self, "_macro_manager", None)
            if manager is not None:
                manager.reload()

        def changed() -> None:
            # Later: the button whose menu this is goes when the toolbar
            # is rebuilt, and its signal handler is still running.
            QTimer.singleShot(0, rebuild)

        def move(step: int) -> None:
            if move_on_toolbar(path, step):
                changed()

        def remove() -> None:
            set_on_toolbar(path, False)
            changed()

        left = menu.addAction(tr("macro_toolbar_move_left"))
        left.setEnabled(index > 0)
        left.triggered.connect(lambda _=False: move(-1))
        right = menu.addAction(tr("macro_toolbar_move_right"))
        right.setEnabled(0 <= index < len(paths) - 1)
        right.triggered.connect(lambda _=False: move(1))
        menu.addSeparator()
        edit = menu.addAction(tr("edit"))
        edit.triggered.connect(lambda _=False: self._edit_macro(path))
        remove_act = menu.addAction(tr("macro_toolbar_remove"))
        remove_act.triggered.connect(lambda _=False: remove())
        return menu

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if (event.type() == QEvent.Type.ActivationChange and self.isActiveWindow()
                and hasattr(self, "_macro_toolbar")):
            self._refresh_macro_toolbar()

    def _taken_shortcuts(self, exclude) -> dict[str, str]:
        """Shortcuts in use in the main window (portable text → the action
        or macro using it), except that of macro *exclude*."""
        from pathlib import Path
        from PySide6.QtGui import QShortcut
        from opensak.macro.metadata import read_metadata
        portable = QKeySequence.SequenceFormat.PortableText
        taken: dict[str, str] = {}
        for act in self.findChildren(QAction):
            if act in self._macro_shortcut_actions:
                if Path(act.data()) == Path(exclude):
                    continue
                label = read_metadata(Path(act.data())).name
            else:
                label = act.text().replace("&&", "\0").replace("&", "").replace("\0", "&")
            for seq in act.shortcuts():
                taken.setdefault(seq.toString(portable), label.strip())
        for shortcut in self.findChildren(QShortcut):
            if not shortcut.key().isEmpty():
                taken.setdefault(shortcut.key().toString(portable), shortcut.whatsThis() or "OpenSAK")
        return {k: v for k, v in taken.items() if k}

    def _run_macro_shortcut(self, path, shortcut: str = "") -> None:
        """Run a macro from its *shortcut*. The output goes to the Macro
        manager; with that window closed, the status bar says the macro
        finished, and an error is shown with the choice to edit the macro.
        opensak.shift_key() is true if Shift was held, unless the shortcut
        itself includes Shift (#1038)."""
        from opensak.gui.dialogs.macro_manager import shift_held
        shift = shift_held() and "Shift+" not in QKeySequence(shortcut).toString(
            QKeySequence.SequenceFormat.PortableText)
        manager = self._macro_manager_instance()
        if manager.isVisible():
            manager.select_path(path)
            manager.run_path(path, shift=shift)
            return
        error = manager.run_path(path, parent=self, shift=shift)
        if error is None:
            self._statusbar.showMessage(tr("macro_mgr_shortcut_done", name=path.name), 5000)
            return
        box = QMessageBox(QMessageBox.Icon.Warning, tr("macro_mgr_title"),
                          tr("macro_mgr_shortcut_failed", name=path.name), parent=self)
        box.setInformativeText(error)
        btn_edit = box.addButton(tr("edit"), QMessageBox.ButtonRole.AcceptRole)
        btn_output = box.addButton(tr("macro_mgr_show_output"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is btn_edit:
            self._edit_macro(path, error)
        elif box.clickedButton() is btn_output:
            self._open_macro_manager()
            manager.select_path(path)

    def _open_macro_example(self, name: str) -> None:
        """Copy a shipped example into the macros folder and open the copy."""
        self._open_macro_dialog()
        self._macro_dialog.open_example(name)

    def apply_filter(self, filterset, label: str) -> int:
        """MacroHost: apply *filterset*; like GSAK's MFILTER, an empty result
        leaves the current view untouched and returns 0."""
        with get_session() as session:
            caches = apply_filters_auto(
                session, self._with_search_boxes(filterset), self._current_sort,
                columns=self._visible_table_columns(),
            )
        if caches:
            profile = label if self._is_saved_profile(label, filterset) else ""
            self._show_filter_result(filterset, profile, caches, label=label)
        return len(caches)

    def clear_filter(self) -> None:
        """MacroHost: remove the active filter (the list reloads asynchronously)."""
        self._clear_filter()

    def cache_count(self) -> int:
        """MacroHost: number of caches matching the active filter.

        Asks the database rather than the table: clear_filter() (and any
        other _refresh_cache_list()) reloads the table asynchronously, so its
        row count would still be stale right after the call."""
        with get_session() as session:
            return len(apply_filters_auto(session, self._build_active_filterset()))

    def filtered_caches(self) -> list:
        """MacroHost: caches matching the active filter, in table order —
        from the database for the same reason as cache_count()."""
        with get_session() as session:
            return apply_filters_auto(
                session, self._build_active_filterset(), self._current_sort,
                columns=self._visible_table_columns(),
            )

    def filter_name(self) -> str:
        """MacroHost: name of the active filter ("" = none): the profile, or
        the label of opensak.filter{} (#1308)."""
        return self._filter_display_name()

    def active_filterset(self) -> FilterSet:
        """MacroHost: the whole active filter, quick filter and search boxes
        included (opensak.save_filter)."""
        return self._build_active_filterset()

    def set_sort(self, sort) -> None:
        """MacroHost: sort the list like a column-header click. filtered_caches()
        reads _current_sort, so the new order applies to it at once."""
        self._current_sort = sort
        self._save_sort_for_active_db()
        self._cache_table.apply_sort(sort.field, sort.ascending)

    def database_name(self) -> str:
        """MacroHost: name of the active database."""
        from opensak.export.file_export import active_database_name
        return active_database_name()

    def center_name(self) -> str:
        """MacroHost: name of the active centre point ("" = none)."""
        return get_settings().active_home_name or ""

    def set_center(self, name: str, lat: float, lon: float) -> None:
        """MacroHost: make (lat, lon) the active centre, shown as *name*,
        like a choice in the centre drop-down."""
        from opensak.gui.settings import HomePoint
        self._activate_center(HomePoint(name, lat, lon))

    def set_corrected_coords(self, gc_code, lat, lon) -> bool:
        """MacroHost: set (or clear, with lat/lon = None) corrected coordinates.

        The view is not refreshed here but once in end_macro(): a macro
        importing a large CSV would otherwise reload the table row, map pin
        and detail panel for every single row."""
        from opensak.db.corrected_coords import set_corrected_coords
        if not set_corrected_coords(gc_code, lat, lon, source="macro"):
            return False
        self._macro_changed_codes.add(gc_code)
        return True

    def switch_database(self, name: str) -> None:
        """MacroHost: switch like the toolbar dropdown does, then clear the
        filter the new database may have restored. Raises if the database
        cannot be opened (the previous one stays active)."""
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        db = next((d for d in manager.databases if d.name == name), None)
        if db is None:
            raise ValueError(f"no database named {name!r}")
        if db != manager.active:
            try:
                manager.switch_to(db)
            except Exception:
                self._reload_db_combo()
                raise
            # Pending refreshes belong to the previous database.
            self._macro_changed_codes.clear()
            self._macro_caches_removed = False
            self._macro_caches_added = False
            self._on_database_switched(db)
        self._clear_filter()

    def database_list_changed(self) -> None:
        """MacroHost: a database was created — reload the toolbar dropdown."""
        self._reload_db_combo()

    def caches_removed(self) -> None:
        """MacroHost: caches were moved out of the active database; the view
        is reloaded once in end_macro()."""
        self._macro_caches_removed = True

    def current_code(self) -> Optional[str]:
        """MacroHost: GC code of the cache selected in the grid."""
        cache = self._cache_table.selected_cache()
        return cache.gc_code if cache is not None else None

    def selected_codes(self) -> list[str]:
        """MacroHost: GC codes of the selected grid rows, in grid order."""
        model = self._cache_table._model
        rows = sorted(i.row() for i in self._cache_table.selectionModel().selectedRows())
        return [c.gc_code for c in map(model.cache_at, rows) if c is not None]

    def _macro_dialog_parent(self):
        """Parent for a dialog a macro opens: the macro window if it is
        open, else the main window — brought to the front, since a macro run
        from an editor (#1013) starts while OpenSAK is in the background."""
        parent = getattr(self, "_macro_dialog", None)
        if parent is None or not parent.isVisible():
            parent = self
        if parent.isMinimized():
            parent.showNormal()
        parent.raise_()
        parent.activateWindow()
        return parent

    def confirm(self, message: str) -> bool:
        """MacroHost: Yes/No question, on top of the macro dialog."""
        parent = self._macro_dialog_parent()
        reply = QMessageBox.question(
            parent,
            tr("macro_title"),
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def caches_changed(self, codes, added: bool) -> None:
        """MacroHost: a macro changed (or, with *added*, inserted) caches;
        refreshed once in end_macro() like set_corrected_coords()."""
        self._macro_changed_codes.update(codes)
        if added:
            self._macro_caches_added = True

    def approve_macro_write(self, macro, change=None, editing: bool = False):
        """MacroHost: ask whether the macro file *macro* (None: unsaved) may
        change the databases (OpenSAK's own dialog, on top of the macro
        dialog). A run from an external editor (*editing*) brings OpenSAK to
        the front first, as the user is working in the other editor."""
        from opensak.gui.dialogs.macro_dialog import ask_macro_write_approval
        if editing:
            parent = self._macro_dialog_parent()
        else:
            parent = getattr(self, "_macro_dialog", None) or self
        return ask_macro_write_approval(parent, macro, change, editing)

    def approve_folder(self, target, folder, write: bool, macro=None):
        """MacroHost: ask whether the macro file *macro* may use *folder*
        (OpenSAK's own dialog, on top of the macro dialog)."""
        from opensak.gui.dialogs.macro_dialog import ask_folder_approval
        parent = self._macro_dialog_parent()
        return ask_folder_approval(parent, target, folder, write, macro)

    def approve_host(self, host, macro=None, local: bool = False, secure: bool = True,
                     declared: bool = False):
        """MacroHost: ask whether the macro file *macro* may contact the web
        site *host* (OpenSAK's own dialog, on top of the macro dialog)."""
        from opensak.gui.dialogs.macro_dialog import ask_host_approval
        parent = self._macro_dialog_parent()
        return ask_host_approval(parent, host, macro, local, secure, declared)

    def confirm_declarations(self, macro, info, added, first: bool, editing: bool = False):
        """MacroHost: show what the macro file *macro* declares before it
        first runs (OpenSAK's own dialog, on top of the macro dialog)."""
        from opensak.gui.dialogs.macro_manager import ask_declarations
        parent = self._macro_dialog_parent()
        return ask_declarations(parent, macro, info, added, first)

    def approve_macro_change(self, macro, change, editing: bool = False):
        """MacroHost: ask whether the changed macro file *macro* may have
        again what it was allowed (OpenSAK's own dialog, on top of the
        macro dialog)."""
        from opensak.gui.dialogs.macro_dialog import ask_macro_change
        parent = self._macro_dialog_parent()
        return ask_macro_change(parent, macro, change, editing)

    def choose_file(self, title: str, file_filter: str, save: bool, start_dir):
        """MacroHost: file dialog for opensak.choose_file(), on top of the
        macro dialog."""
        from opensak.gui.dialogs.macro_dialog import choose_file_for_macro
        parent = self._macro_dialog_parent()
        return choose_file_for_macro(parent, title, file_filter, save, start_dir)

    def _macro_parent(self) -> QWidget:
        """Parent of the dialogs a macro opens: the macro window if open."""
        return getattr(self, "_macro_dialog", None) or self

    def message(self, text: str, title: str) -> None:
        """MacroHost: opensak.message()."""
        from opensak.gui.dialogs.macro_form import show_message
        show_message(self._macro_parent(), text, title)

    def input(self, prompt: str, default: str, title: str) -> Optional[str]:
        """MacroHost: opensak.input()."""
        from opensak.gui.dialogs.macro_form import ask_text
        return ask_text(self._macro_parent(), prompt, default, title)

    def choose(self, prompt: str, options: list[str], default: int, title: str) -> Optional[int]:
        """MacroHost: opensak.choose()."""
        from opensak.gui.dialogs.macro_form import ask_choice
        return ask_choice(self._macro_parent(), prompt, options, default, title)

    def choose_folder(self, title: str, start_dir):
        """MacroHost: opensak.choose_folder() and the Browse button of a
        form's folder field."""
        from opensak.gui.dialogs.macro_form import choose_folder_for_macro
        return choose_folder_for_macro(self._macro_parent(), title, start_dir)

    def set_clipboard(self, text: str) -> None:
        """MacroHost: opensak.set_clipboard()."""
        QApplication.clipboard().setText(text)

    def get_clipboard(self) -> str:
        """MacroHost: opensak.get_clipboard()."""
        return QApplication.clipboard().text()

    def show_form(self, form, events):
        """MacroHost: opensak.form{}."""
        from opensak.gui.dialogs.macro_form import FormDialog
        dialog = FormDialog(form, events, self._macro_parent())
        try:
            return dialog.run()
        finally:
            dialog.deleteLater()

    def progress(self, title: str, total: int):
        """MacroHost: opensak.progress()."""
        from opensak.gui.dialogs.macro_form import MacroProgress
        return MacroProgress(self._macro_parent(), title, total)

    def select_cache(self, gc_code: str) -> bool:
        """MacroHost: opensak.select() — like a click on the cache's row.
        After a filter change the list may still be reloading; the cache is
        then selected once the reload arrives."""
        if self._cache_table.select_by_gc_code(gc_code):
            return True
        from opensak.filters.engine import GcCodeFilter
        query = FilterSet(mode="AND")
        active = self._build_active_filterset()
        if active is not None and len(active):
            query.add(active)
        query.add(GcCodeFilter(gc_code, op="in_list"))
        with get_session() as session:
            found = bool(apply_filters_auto(session, query))
        if found and self._refresh_started_at:
            self._macro_pending_select = gc_code
        return found

    def open_file(self, path) -> bool:
        """MacroHost: opensak.open() — the file in its default app."""
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def refresh(self) -> None:
        """MacroHost: opensak.refresh() — apply the deferred refreshes and
        reload the list, waiting (up to _MACRO_REFRESH_WAIT_S) until the new
        list is shown, since the macro keeps the GUI thread busy."""
        self.end_macro()
        self._refresh_cache_list()
        generation = self._refresh_generation
        deadline = time.monotonic() + _MACRO_REFRESH_WAIT_S
        while generation in self._refresh_started_at and time.monotonic() < deadline:
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)

    def keep_alive(self) -> None:
        """MacroHost: keep the windows painted while a macro waits
        (opensak.get_url without a caption, #1391). Clicks and keys wait
        until the macro goes on, so nothing new starts meanwhile."""
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents, 50)

    def locations_changed(self) -> None:
        """MacroHost: opensak.import_gsak() changed the user locations."""
        self._on_home_points_imported()

    def filter_profiles_changed(self) -> None:
        """MacroHost: opensak.import_gsak() wrote filter profiles."""
        self._on_filter_profiles_imported()

    def end_macro(self) -> None:
        """MacroHost: refresh what the macro's cache changes affect. A
        handful of caches get the same per-cache refresh as the other entry
        points; beyond that, or when caches were added (new rows are not in
        the table model yet), one full reload of table and map is cheaper
        than updating each row (refresh_cache_row() scans the whole model
        and _load_full_cache() loads logs etc. per call)."""
        changed, self._macro_changed_codes = self._macro_changed_codes, set()
        added, self._macro_caches_added = self._macro_caches_added, False
        if self._macro_caches_removed:
            self._macro_caches_removed = False
            self._on_caches_moved()
            return
        if not added and len(changed) <= _MACRO_ROW_REFRESH_LIMIT:
            for gc_code in sorted(changed):
                self._on_corrected_coords_changed(gc_code)
            if changed:
                self._update_info_bar()
            return
        self._refresh_cache_list()
        current = getattr(self._detail_panel, "_current_gc_code", None)
        if current in changed:
            full = self._load_full_cache(current)
            if full:
                self._detail_panel.show_cache(full)

    def _open_found_updater(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.found_dialog import FoundUpdaterDialog
        dlg = FoundUpdaterDialog(self)
        dlg.update_completed.connect(self._refresh_cache_list)
        dlg.exec()

    def _open_update_location(self) -> None:
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.update_location_dialog import UpdateLocationDialog
        dlg = UpdateLocationDialog(self)
        dlg.location_updated.connect(self._refresh_cache_list)
        dlg.exec()

    def _open_download_boundaries(self) -> None:
        from opensak.gui.dialogs.boundary_packs_dialog import BoundaryDownloadDialog
        BoundaryDownloadDialog(self).exec()

    def _open_check_boundaries(self) -> None:
        from opensak.gui.dialogs.boundary_packs_dialog import BoundaryCheckDialog
        BoundaryCheckDialog(self).exec()

    def _open_coord_converter(self) -> None:
        """Åbn koordinatkonverter — præ-udfyld med valgt cache hvis mulig."""
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.coord_converter_dialog import CoordConverterDialog
        cache = self._cache_table.selected_cache()
        if cache and cache.latitude and cache.longitude:
            dlg = CoordConverterDialog(cache.latitude, cache.longitude, parent=self)
        else:
            dlg = CoordConverterDialog(parent=self)
        dlg.exec()

    def _open_projection(self) -> None:
        """Åbn koordinatprojektions-dialog — præ-udfyld med valgt cache hvis mulig."""
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.projection_dialog import ProjectionDialog
        cache = self._cache_table.selected_cache()
        if cache and cache.latitude and cache.longitude:
            dlg = ProjectionDialog(cache.latitude, cache.longitude, parent=self)
        else:
            dlg = ProjectionDialog(parent=self)
        dlg.exec()

    def _open_checksum(self) -> None:
        """Åbn tjeksum-beregner — præ-udfyld med valgt cache hvis mulig."""
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.checksum_dialog import ChecksumDialog
        cache = self._cache_table.selected_cache()
        if cache and cache.latitude and cache.longitude:
            dlg = ChecksumDialog(cache.latitude, cache.longitude, parent=self)
        else:
            dlg = ChecksumDialog(parent=self)
        dlg.exec()

    def _open_midpoint(self) -> None:
        """Åbn midtpunkt-beregner — præ-udfyld punkt A med valgt cache hvis mulig."""
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.midpoint_dialog import MidpointDialog
        cache = self._cache_table.selected_cache()
        if cache and cache.latitude and cache.longitude:
            dlg = MidpointDialog(cache.latitude, cache.longitude, parent=self)
        else:
            dlg = MidpointDialog(parent=self)
        dlg.exec()

    def _open_dist_bearing(self) -> None:
        """Åbn afstand & retning — præ-udfyld punkt A med valgt cache hvis mulig."""
        if self._trip_planner_active():
            self._warn_trip_planner_active()
            return
        from opensak.gui.dialogs.distance_bearing_dialog import DistanceBearingDialog
        cache = self._cache_table.selected_cache()
        if cache and cache.latitude and cache.longitude:
            dlg = DistanceBearingDialog(cache.latitude, cache.longitude, parent=self)
        else:
            dlg = DistanceBearingDialog(parent=self)
        dlg.exec()

    def _show_about(self) -> None:
        from opensak import __version__
        from opensak.gui.date_format import format_date
        from opensak.legal import about_legal_html
        from opensak.usage import day_number, first_started
        text = tr("about_text", version=__version__)
        # #1442: required Geocaching credit + trademark disclaimer, in
        # English and untranslated (opensak.legal, not a language key).
        text += about_legal_html()
        # Issue #1050: "Using OpenSAK since <date> — day N", like GSAK.
        first = first_started()
        if first is not None:
            since = tr(
                "about_using_since",
                date=format_date(first, get_settings().date_format),
                day=day_number(first),
            )
            text += f"<p><i>{since}</i></p>"
        QMessageBox.about(self, tr("about_title"), text)

    def _open_user_guide(self) -> None:
        """Open the online User Guide in the default browser."""
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl("https://opensak.com/user-guide.html"))

    def _open_changelog(self) -> None:
        """Open CHANGELOG.md on GitHub for the installed channel (issue #944)."""
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        from opensak import __version__
        from opensak.updater import changelog_url_for_version
        QDesktopServices.openUrl(QUrl(changelog_url_for_version(__version__)))

    def _browse_macros(self) -> None:
        """Macros → Browse and install macros…: the Macro manager, with its
        Browse dialog on top (#1342); its log shows the download."""
        self._open_macro_manager()
        self._macro_manager_instance().open_browse()

    def _open_community_link(self, url: str) -> None:
        """Open one of the Help → Community links in the browser (#1230)."""
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl(url))

    def _open_support_page(self) -> None:
        """Open the Open Collective support/sponsor page in the default browser."""
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl("https://opencollective.com/opensak"))

    def _open_log_file(self) -> None:
        """Åbn logfilen i systemets standard tekstprogram (issue #232)."""
        from opensak.config import get_log_path
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl

        log_path = get_log_path()
        if not log_path.exists():
            QMessageBox.information(
                self,
                tr("action_open_log_file"),
                tr("log_file_not_found", path=str(log_path)),
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path)))

    def _open_previous_log_file(self) -> None:
        """Åbn forrige sessions logfil (issue #737) — bevaret via rotation
        i logger.setup_logging(), så en session der endte i et crash/hæng
        stadig kan hentes efter genstart, uden at brugeren selv skal finde
        og gemme filen før OpenSAK åbnes igen."""
        from opensak.config import get_previous_log_path
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl

        log_path = get_previous_log_path()
        if not log_path.exists():
            QMessageBox.information(
                self,
                tr("action_open_previous_log_file"),
                tr("log_file_not_found", path=str(log_path)),
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path)))

    def _open_file_locations(self) -> None:
        """Vis alle OpenSAK-lagringssteder (issue #907)."""
        from opensak.gui.dialogs.storage_locations_dialog import StorageLocationsDialog

        StorageLocationsDialog(self).exec()

    # ── AppImage selv-integration (#835) ─────────────────────────────────────

    def _maybe_offer_appimage_integration(self) -> None:
        """Kald ved opstart — viser AppImage-integrationsprompt hvis relevant."""
        maybe_prompt_for_integration(self)

    # ── Opdateringsstjek ───────────────────────────────────────────────────────

    def _check_update_background(self) -> None:
        """Kald ved opstart — tjekker lydløst i baggrunden."""
        from opensak import __version__
        from opensak.gui.settings import get_settings
        if not get_settings().updates_check_enabled:
            return
        # Issue #874: Microsoft Store/MSIX-installs opdaterer sig selv
        # automatisk i baggrunden — vores eget tjek her ville blot vise en
        # forvirrende "ny version tilgængelig, download her"-besked om
        # noget brugeren hverken skal eller bør handle på selv (se #883
        # for et reelt eksempel: en Store-bruger fik denne besked ved
        # hver opstart). Springes derfor helt over for MSIX-builds; et
        # manuelt "Check for updates"-klik (_check_update_manual) tjekker
        # stadig, men viser en anden, ikke-handlingsorienteret besked —
        # se _on_update_available().
        from opensak import msix
        if msix.is_msix_packaged():
            return
        # #1111: an earlier request this session found no network — skip
        # instead of waiting for a timeout. Help → Check for updates still
        # tries.
        from opensak import net
        if net.offline_detected():
            return
        self._update_worker = UpdateCheckWorker(
            __version__, parent=self,
            include_prereleases=get_settings().notify_about_betas,
        )
        self._update_worker.update_available.connect(self._on_update_available)
        self._update_worker.start()

    def _check_macro_updates_background(self) -> None:
        """At startup (#1342): fetch the OpenSAK-Macros index in the
        background, at most once a day and only while "Check for macro
        updates at startup" is on, and say in the status bar how many
        macros have an update or were withdrawn. Nothing is installed."""
        from opensak import net
        from opensak.macro import repository as repo
        from opensak.utils import flags
        if not flags.lua_macros or not repo.startup_check_due() or net.offline_detected():
            return
        from opensak.gui.dialogs.macro_repository import start_task
        start_task(self, repo.fetch_index, self._on_macro_index,
                   lambda msg: logger.info("macro update check failed: %s", msg))

    def _on_macro_index(self, index) -> None:
        from opensak.macro import repository as repo
        from opensak.macro.metadata import discover_macros
        from opensak.macro.permissions import macros_dir
        from opensak.macro.runtime import API_VERSION
        repo.note_checked()
        statuses = repo.match_macros(discover_macros(macros_dir()), index, API_VERSION)
        updates = len(repo.updates(statuses))
        withdrawn = len(repo.withdrawn_macros(statuses))
        manager = getattr(self, "_macro_manager", None)
        if manager is not None:
            manager.reload()
        if updates or withdrawn:
            self._statusbar.showMessage(
                tr("macro_repo_startup_notice", updates=updates, withdrawn=withdrawn), 20000)

    def _check_update_manual(self) -> None:
        """Kald fra menuen — viser resultat uanset om der er opdatering."""
        from opensak import __version__
        from opensak.gui.settings import get_settings
        self._manual_update_worker = UpdateCheckWorker(
            __version__, parent=self,
            include_prereleases=get_settings().notify_about_betas,
        )
        self._manual_update_worker.update_available.connect(
            lambda tag, url, is_prerelease: self._on_update_available(
                tag, url, is_prerelease, manual=True
            )
        )
        self._manual_update_worker.check_done.connect(
            self._on_manual_check_done
        )
        self._manual_update_worker.start()
        self._manual_found_update = False

    def _on_manual_check_done(self) -> None:
        """Vises kun ved manuel tjek — hvis ingen opdatering fundet."""
        if not getattr(self, "_manual_found_update", False):
            QMessageBox.information(
                self,
                tr("update_uptodate_title"),
                tr("update_uptodate_msg"),
            )

    def _on_update_available(
        self, latest_tag: str, url: str, is_prerelease: bool = False, *, manual: bool = False
    ) -> None:
        """Vis notifikationsdialog om ny version (stabil eller beta)."""
        self._manual_found_update = True

        # Ved automatisk tjek: ignorer versioner brugeren har valgt at springe over
        if not manual:
            from opensak.gui.settings import get_settings
            if get_settings().updates_skipped_version == latest_tag:
                return

        from opensak import __version__

        # Issue #874: baggrunds-tjekket springes helt over for MSIX (se
        # _check_update_background()), så denne gren nås kun via et
        # manuelt "Check for updates"-klik. Store/MSIX-installs opdaterer
        # allerede automatisk i baggrunden — at tilbyde samme "download og
        # kør selv"-dialog som portable/.exe-brugere får risikerer at
        # blande installationsmetoder på samme maskine. Vis i stedet en
        # simpel infobesked uden nogen handlingsknap.
        from opensak import msix
        if manual and msix.is_msix_packaged():
            QMessageBox.information(
                self,
                tr("update_msix_managed_title"),
                tr("update_msix_managed_msg", latest=latest_tag, current=__version__),
            )
            return

        # Point at the specific release tag, not always `main` — betas live on
        # the `beta` branch and aren't merged to `main` until they go stable,
        # so a hardcoded main link showed the wrong (older) changelog entry
        # for anyone running a beta.
        changelog_url = f"https://github.com/OpenSAK-Org/opensak/blob/{latest_tag}/CHANGELOG.md"

        msg = QMessageBox(self)
        if is_prerelease:
            msg.setWindowTitle(tr("beta_update_available_title"))
            msg.setText(tr("beta_update_available_msg", latest=latest_tag, current=__version__))
        else:
            msg.setWindowTitle(tr("update_available_title"))
            msg.setText(tr("update_available_msg", latest=latest_tag, current=__version__))

        # AppImage-integrerede brugere får "Opgrader nu" (selv-opdatering,
        # issue #836) i stedet for "Åbn releases-side". Kun en billig
        # lokal statustjek her — selve asset-URL-opslaget sker først i
        # AppImageUpdateWorker, når brugeren rent faktisk klikker knappen.
        from opensak import appimage
        can_appimage_self_update = (
            appimage.is_running_as_appimage() and appimage.is_appimage_integrated()
        )
        # Issue #572: Windows/macOS kan ikke erstatte en kørende .exe/.app
        # atomisk som Linux kan (se SelfUpdateWorker's docstring i
        # updater.py) — men vi kan stadig downloade det rigtige,
        # checksum-verificerede asset for brugeren og "åbne" det, i stedet
        # for at sende dem til en browser til at vælge selv.
        import sys
        can_self_download = (
            not can_appimage_self_update and sys.platform in ("win32", "darwin")
        )

        # Bug fundet via feedback fra Mike Wood (GSAK-forum, 22/9): denne
        # infotekst blev tidligere sat ÉN gang, uafhængigt af hvilken
        # primærknap der reelt vises nedenfor — så en macOS/Windows-bruger
        # med #572's "Download & Install"-knap så teksten "Klik 'Download'
        # for at åbne GitHub-releases-siden", selvom knappen rent faktisk
        # downloadede automatisk. Teksten skal nu matche den sti brugeren
        # faktisk får.
        if can_appimage_self_update:
            info_text = tr("update_available_info_appimage")
        elif can_self_download and sys.platform == "darwin":
            # Issue #893: macOS installerer nu selv og lukker derefter OpenSAK.
            info_text = tr("update_available_info_self_install_mac")
        elif can_self_download:
            info_text = tr("update_available_info_self_download")
        else:
            info_text = tr("update_available_info")

        msg.setInformativeText(
            info_text
            + f'  <a href="{changelog_url}">{tr("update_changelog")}</a>'
        )
        msg.setTextFormat(Qt.TextFormat.RichText)

        if can_appimage_self_update:
            btn_primary = msg.addButton(
                tr("update_appimage_upgrade_button"), QMessageBox.ButtonRole.AcceptRole
            )
        elif can_self_download:
            # Escape "&" — Qt would otherwise eat it as a mnemonic marker
            # ("Download & Install" rendered as "Download _Install").
            btn_primary = msg.addButton(
                tr("update_download_button").replace("&", "&&"),
                QMessageBox.ButtonRole.AcceptRole,
            )
        else:
            btn_primary = msg.addButton(
                tr("update_open_releases"), QMessageBox.ButtonRole.AcceptRole
            )
        # More visible spot for supporting the project than the Help menu
        # alone, which users who never open Help would otherwise never see.
        btn_support = msg.addButton(tr("action_support_opensak"), QMessageBox.ButtonRole.HelpRole)
        btn_skip = msg.addButton(tr("update_skip_version"), QMessageBox.ButtonRole.DestructiveRole)
        msg.addButton(tr("update_later"), QMessageBox.ButtonRole.RejectRole)
        msg.setIcon(QMessageBox.Icon.Information)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == btn_primary:
            if can_appimage_self_update:
                self._start_appimage_self_update(latest_tag)
            elif can_self_download:
                self._start_self_download_update(latest_tag)
            else:
                import webbrowser
                webbrowser.open(url)
        elif clicked == btn_skip:
            from opensak.gui.settings import get_settings
            get_settings().updates_skipped_version = latest_tag
        elif clicked == btn_support:
            self._open_support_page()

    def _start_appimage_self_update(self, tag: str) -> None:
        """
        Kald ved klik på "Opgrader nu" for AppImage-integrerede brugere
        (issue #836). Viser en ubestemt "Henter…"-indikator (§7 punkt 4 i
        designdokumentet — ingen procent-visning i v1) mens
        AppImageUpdateWorker finder asset-URL'en, downloader og udskifter
        filen atomisk i baggrunden.
        """
        from opensak.updater import AppImageUpdateWorker

        progress = QProgressDialog(tr("update_appimage_downloading"), "", 0, 0, self)
        progress.setWindowTitle(tr("update_appimage_downloading_title"))
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.show()

        self._appimage_update_worker = AppImageUpdateWorker(tag, parent=self)

        def _on_ok(_installed_path: str) -> None:
            progress.close()
            # Ingen execv-genstart (§7 punkt 5) — brugeren lukker og
            # klikker ikonet igen, robust og forudsigeligt frem for
            # skrøbelig in-process-genstart mens Qt/QtWebEngine kører.
            QMessageBox.information(
                self,
                tr("update_appimage_done_title"),
                tr("update_appimage_done_msg"),
            )

        def _on_error(error: str) -> None:
            progress.close()
            QMessageBox.warning(
                self,
                tr("update_appimage_error_title"),
                tr("update_appimage_error_msg", error=error),
            )

        self._appimage_update_worker.finished_ok.connect(_on_ok)
        self._appimage_update_worker.finished_error.connect(_on_error)
        self._appimage_update_worker.start()

    def _start_self_download_update(self, tag: str) -> None:
        """
        Kald ved klik på "Download & Install" for Windows/macOS-brugere
        (issue #572). Til forskel fra AppImage-flowets ubestemte
        "Henter…"-indikator kender vi her den faktiske downloadstørrelse
        via Content-Length, så fremskridtslinjen viser en reel procent.

        Windows: SelfUpdateWorker erstatter ikke den kørende .exe — når
        download og checksum-verifikation er gennemført, "åbnes" filen
        blot i Explorer, og brugeren fuldfører selv installationen.

        macOS (issue #893): SelfUpdateWorker installerer selv og emitter
        `installed`; OpenSAK lukkes så pænt (se _on_installed). Fejler den
        automatiske installation, kommer `finished_ok` i stedet, med DMG'en
        flyttet til ~/Downloads og åbnet for manuel installation.
        """
        import sys

        from opensak.updater import SelfUpdateWorker

        progress = QProgressDialog(tr("update_downloading"), "", 0, 100, self)
        progress.setWindowTitle(tr("update_downloading_title"))
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.show()

        self._self_update_worker = SelfUpdateWorker(tag, parent=self)

        def _on_progress(downloaded: int, total: int) -> None:
            if total > 0:
                percent = min(100, int(downloaded * 100 / total))
                progress.setValue(percent)
                progress.setLabelText(tr("update_downloading_percent", percent=percent))

        def _on_ok(opened_path: str) -> None:
            progress.close()
            if sys.platform == "darwin":
                # #893-fallback: automatisk installation fejlede — fortæl
                # hvor DMG'en ligger, så den kan findes og slettes bagefter.
                msg = tr("update_download_saved_msg_mac", path=opened_path)
            else:
                msg = tr("update_download_done_msg")
            QMessageBox.information(self, tr("update_download_done_title"), msg)

        def _on_installed(_app_path: str) -> None:
            progress.close()
            QMessageBox.information(
                self,
                tr("update_appimage_done_title"),
                tr("update_installed_msg_mac"),
            )
            # Issue #893: den kørende .app-bundle er nu udskiftet på disken.
            # PyInstaller indlæser moduler/plugins dovent fra bundlen, så en
            # videre kørsel ville blande gammel kode i hukommelsen med den
            # nye versions filer. Luk derfor pænt via den normale closeEvent
            # (gemmer layout osv.) — ingen automatisk genstart (uden for
            # scope i #893); brugeren åbner selv den nye version.
            # #959: ingen backup-prompt — bundlen er allerede udskiftet.
            from opensak.backup.exit_state import suppress_exit_backup
            suppress_exit_backup()
            self.close()

        _ERROR_KEYS = {
            "unsupported_platform": "update_err_unsupported_platform",
            "asset_not_found": "update_err_asset_not_found",
            "checksum_unavailable": "update_err_checksum_unavailable",
            "checksum_mismatch": "update_err_checksum_mismatch",
        }

        def _on_error(error: str) -> None:
            progress.close()
            QMessageBox.warning(
                self,
                tr("update_download_error_title"),
                tr("update_download_error_msg", error=tr(_ERROR_KEYS[error]) if error in _ERROR_KEYS else error),
            )

        self._self_update_worker.progress.connect(_on_progress)
        self._self_update_worker.installed.connect(_on_installed)
        self._self_update_worker.finished_ok.connect(_on_ok)
        self._self_update_worker.finished_error.connect(_on_error)
        self._self_update_worker.start()

