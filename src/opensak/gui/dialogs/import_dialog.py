"""
src/opensak/gui/dialogs/import_dialog.py — GPX / PQ zip import dialog.

Supports selecting and importing multiple files in one session, and
folders: every GPX / zip file directly in a folder is imported, looked up
when the import starts. Files are imported sequentially in a background
thread.

The target database, the file and folder list and the import options
(#1415: update mode, locked fields, found status, additional waypoints,
show summary, clear database, macro after the import, user flag, country / state / county
lookup, found symbol, update symbol, decode HTML entities, keep the
selected cache; #520: move the files to the trash) can be saved under a
name and loaded again (see
opensak.importer.gpx_import_settings); the settings of the most recent
import are restored when the dialog opens.
"""

from __future__ import annotations
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFileDialog, QProgressBar,
    QTextEdit, QListWidget, QListWidgetItem,
    QAbstractItemView, QComboBox, QCheckBox, QGroupBox, QRadioButton,
    QButtonGroup, QWidget, QDialog, QDialogButtonBox, QGridLayout, QLineEdit,
)

from opensak.gui.settings import get_settings
from opensak.gui.icon import OpenSAKMessageBox as QMessageBox
from opensak.lang import tr
from opensak.gui.dialogs.widgets import WorkerGuardMixin, clamp_dialog_height_to_screen
from opensak.gui.dialogs.file_export_dialog import SavedSettingsDialog
from opensak.utils.cancel import CancelFlag
from opensak.importer.gpx_import_settings import (
    FOUND_STATUS_MODES, FOUND_SYMBOL, LOCATION_FIELDS, LOCKABLE_FIELDS, UPDATE_MODES, WAYPOINT_MODES,
    GpxImportOptions, GpxImportProfile, GpxImportSettings,
    before_import,
    files_to_trash, folder_import_files, import_file, move_to_trash,
)

if TYPE_CHECKING:
    from opensak.gui.dialogs.update_location_dialog import ReverseGeocodeWorker

def locked_field_label(name: str) -> str:
    """The text of a field of GpxImportOptions.locked_fields (#1415)."""
    keys = {
        "name": "col_name", "cache_type": "import_lock_cache_type",
        "container": "col_container", "coordinates": "detail_coords",
        "difficulty": "import_lock_difficulty", "terrain": "import_lock_terrain",
        "placed_by": "col_placed_by", "owner": "import_lock_owner",
        "hidden_date": "col_hidden_date", "status": "import_lock_status",
        "country": "col_country", "state": "col_state", "county": "col_county",
        "descriptions": "import_lock_descriptions", "hint": "col_hints",
        "attributes": "filter_tab_attributes", "trackables": "col_trackables",
    }
    return tr(keys[name])


class LockedFieldsDialog(QDialog):
    """#1415, GSAK's "Lock fields": choose the fields an import leaves as
    they are on caches already in the database."""

    COLUMNS = 3

    def __init__(self, locked: tuple[str, ...], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("import_lock_dialog_title"))
        layout = QVBoxLayout(self)
        hint = QLabel(tr("import_lock_dialog_hint"))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        grid = QGridLayout()
        self._checks: dict[str, QCheckBox] = {}
        for i, name in enumerate(LOCKABLE_FIELDS):
            chk = QCheckBox(locked_field_label(name))
            chk.setChecked(name in locked)
            self._checks[name] = chk
            grid.addWidget(chk, i // self.COLUMNS, i % self.COLUMNS)
        layout.addLayout(grid)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        clear_btn = buttons.addButton(tr("import_lock_clear"),
                                      QDialogButtonBox.ButtonRole.ResetRole)
        clear_btn.clicked.connect(self._clear)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _clear(self) -> None:
        for chk in self._checks.values():
            chk.setChecked(False)

    def locked_fields(self) -> tuple[str, ...]:
        return tuple(n for n in LOCKABLE_FIELDS if self._checks[n].isChecked())


class ImportWorker(QThread):
    """Imports a list of files sequentially in a background thread."""
    file_started  = Signal(int, str)     # (index, filename)
    file_finished = Signal(int, object)  # (index, ImportResult)
    file_error    = Signal(int, str)     # (index, error message)
    progress      = Signal(int)          # cache count within current file
    total         = Signal(int)          # total wpt count for current file (-1 = unknown)
    flags_cleared = Signal(int)          # #1415: user flags cleared before the files
    caches_deleted = Signal(int)         # #1415: caches deleted before the files
    start_failed  = Signal(str)          # the steps before the files failed; nothing imported
    files_trashed = Signal(list, list)   # #520: (paths moved to the trash, errors of kept files)
    # Completion is reported via QThread.finished (emitted after run() returns
    # and isRunning() is already false), NOT a custom signal emitted from inside
    # run(). Emitting from run()'s tail let the dialog proceed — and tests tear
    # the dialog down — while the QThread was still finishing, which aborts the
    # process ("QThread: Destroyed while thread is still running", SIGABRT).

    def __init__(self, paths: list[Path], target_db_path: Path | None = None,
                 options: GpxImportOptions | None = None):
        super().__init__()
        self.paths = paths
        self.target_db_path = target_db_path  # None → use currently active DB
        self.options = options
        # #1265: set by Cancel; checked before each file and, inside a file,
        # after each committed batch (import_gpx/import_zip should_cancel).
        self.cancel = CancelFlag()

    def run(self) -> None:
        from opensak.db.database import get_session, optimize_database, session_for
        from opensak.db.manager import get_db_manager
        from opensak.importer import _count_wpts
        from opensak.utils.utils import get_import_type, ImportType

        # Another database than the active one gets a private session —
        # never swap the app-wide engine from this thread (see session_for).
        active_path = get_db_manager().active_path
        other_db = (
            self.target_db_path is not None
            and self.target_db_path != active_path
        )

        def _session():
            return session_for(self.target_db_path) if other_db else get_session()

        # #1415: once per import, before the first file.
        if self.options is not None and self.options.has_steps_before:
            try:
                with _session() as session:
                    before = before_import(session, self.options)
            except Exception as e:
                self.start_failed.emit(str(e) or type(e).__name__)
                return
            if before.caches_deleted:
                self.caches_deleted.emit(before.caches_deleted)
            if before.flags_cleared:
                self.flags_cleared.emit(before.flags_cleared)

        done: list = []   # (path, ImportResult or None) for "Delete files"
        for i, path in enumerate(self.paths):
            if self.cancel.is_set():
                break
            self.file_started.emit(i, path.name)
            done.append((path, None))
            try:
                if get_import_type(path) == ImportType.GPX:
                    try:
                        self.total.emit(_count_wpts(path))
                    except Exception:
                        self.total.emit(-1)
                else:
                    self.total.emit(-1)
                with _session() as session:
                    result = import_file(path, session, progress_cb=self.progress.emit,
                                         should_cancel=self.cancel.is_set,
                                         options=self.options)

                done[-1] = (path, result)
                self.file_finished.emit(i, result)

            except ValueError as e:
                self.file_error.emit(i, str(e))
            except Exception:
                import traceback
                self.file_error.emit(i, traceback.format_exc())
        # #520: only when the import ran to the end (not cancelled).
        if self.options is not None and self.options.delete_files and not self.cancel.is_set():
            trashed, errors = move_to_trash(files_to_trash(done))
            self.files_trashed.emit(trashed, errors)
        # #1048: fresh planner statistics after the import.
        optimize_database(self.target_db_path or active_path)
        # No explicit completion signal — QThread.finished fires automatically
        # once this method returns, and the dialog reacts to that instead.


class ImportDialog(WorkerGuardMixin, SavedSettingsDialog):
    """Dialog for importing one or more GPX or PQ zip files.

    *paths* (e.g. files or folders dropped on the main window) replace
    the file and folder list of the restored "last used" settings; the
    target database is kept.

    _selected_paths holds the list entries (files and folders, one per
    row); the folders among them are in _folders. _run_paths are the files
    an import of these entries covers — the worker's indices refer to it —
    and _run_rows the list row each of them belongs to.
    """

    import_completed = Signal()   # emitted when at least one file imported successfully

    _profile_cls = GpxImportProfile
    _settings_tr_keys = {
        "label":         "import_settings_label",
        "save_title":    "import_settings_save_title",
        "overwrite_msg": "import_settings_overwrite_msg",
        "delete_msg":    "import_settings_delete_msg",
        "load_error":    "import_settings_load_error",
    }

    def __init__(self, parent=None, paths: list[Path] | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("import_dialog_title"))
        self.setMinimumWidth(540)
        self.setMinimumHeight(420)
        # Issue #811: defensive cap, consistent with the other dialogs
        # audited for the same certification finding. The file list is
        # already height-capped and the log is a QTextEdit (own internal
        # scrollbar), so no additional QScrollArea needed here.
        clamp_dialog_height_to_screen(self, parent)
        self._worker: ImportWorker | None = None
        self._geo_worker: ReverseGeocodeWorker | None = None
        # The running import's cancel flag; kept after _worker is dropped,
        # so _on_all_done() can tell a cancelled import (#1265).
        self._import_cancel: CancelFlag | None = None
        # Database of the running import (None = the active one).
        self._target_db_path: Path | None = None
        self._selected_paths: list[Path] = []
        self._folders: set[Path] = set()
        self._run_paths: list[Path] = []
        self._run_rows: list[int] = []
        self._failed_rows: set[int] = set()
        self._any_success = False
        # #1415: the caches the running import saved, and its options —
        # the location lookup afterwards works on these.
        self._imported_codes: set[str] = set()
        self._new_codes: set[str] = set()   # those of them the import added
        # #1415, "Show summary" off: something the user must see happened
        # (errors, warnings, failed files), so the dialog stays open.
        self._had_problems = False
        self._post_macro = ""   # the macro chosen in the options (#1415)
        # #1415: the macro to run when the dialog closes (set by a finished
        # import, read by the main window after exec()).
        self.post_macro_to_run: Path | None = None
        self._locked_fields: tuple[str, ...] = ()
        self._run_options = GpxImportOptions()
        self._db_combo: QComboBox | None = None
        self._setup_ui()
        self._populate_db_combo()
        settings = GpxImportProfile.load_last_used()
        if paths is not None:
            settings.files = [str(p) for p in paths if not p.is_dir()]
            settings.folders = [str(p) for p in paths if p.is_dir()]
        self._apply_settings(settings)

    def _populate_db_combo(self) -> None:
        """Fill the database combo with all known databases; pre-select the active one."""
        if self._db_combo is None:
            return
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        active_path = manager.active_path
        self._db_combo.clear()
        active_index = 0
        for i, db in enumerate(manager.databases):
            label = db.name
            if db.path == active_path:
                label += f"  {tr('import_target_db_active')}"
                active_index = i
            self._db_combo.addItem(label, userData=db.path)
        self._db_combo.setCurrentIndex(active_index)

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # ── File selection ────────────────────────────────────────────────────
        file_lbl = QLabel(tr("import_select_files_label"))
        layout.addWidget(file_lbl)

        # ── Database selector ─────────────────────────────────────────────────
        db_row = QHBoxLayout()
        db_lbl = QLabel(tr("import_target_db_label"))
        db_row.addWidget(db_lbl)
        self._db_combo = QComboBox()
        self._db_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._db_combo.setMinimumWidth(180)
        db_row.addWidget(self._db_combo)
        db_row.addStretch()
        layout.addLayout(db_row)

        # File list widget
        self._file_list = QListWidget()
        self._file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._file_list.setMaximumHeight(130)
        self._file_list.setAlternatingRowColors(True)
        layout.addWidget(self._file_list)

        # Browse + Remove + Import + Close row
        btn_row = QHBoxLayout()

        self._browse_btn = QPushButton(tr("import_browse"))
        self._browse_btn.clicked.connect(self._browse)
        btn_row.addWidget(self._browse_btn)

        self._browse_folder_btn = QPushButton(tr("settings_folder_perm_add"))
        self._browse_folder_btn.setToolTip(tr("import_browse_folder_tip"))
        self._browse_folder_btn.clicked.connect(self._browse_folder)
        btn_row.addWidget(self._browse_folder_btn)

        self._remove_btn = QPushButton(tr("import_remove_selected"))
        self._remove_btn.setEnabled(False)
        self._remove_btn.clicked.connect(self._remove_selected)
        btn_row.addWidget(self._remove_btn)

        btn_row.addStretch()

        self._import_btn = QPushButton(tr("import_start"))
        self._import_btn.setEnabled(False)
        self._import_btn.clicked.connect(self._start_import)
        btn_row.addWidget(self._import_btn)

        self._close_btn = QPushButton(tr("close"))
        self._close_btn.clicked.connect(self._on_close_clicked)
        btn_row.addWidget(self._close_btn)

        layout.addLayout(btn_row)

        # ── Options (#1415) ───────────────────────────────────────────────────
        self._options_group = self._build_options_group()
        layout.addWidget(self._options_group)

        # ── Saved settings ────────────────────────────────────────────────────
        self._settings_group = self._build_settings_group()
        layout.addWidget(self._settings_group)

        # ── Progress ──────────────────────────────────────────────────────────
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)   # indeterminate
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        # ── Result log ────────────────────────────────────────────────────────
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setPlaceholderText(tr("import_log_placeholder"))
        layout.addWidget(self._log)

        # Connect selection change for remove button state
        self._file_list.itemSelectionChanged.connect(self._on_selection_changed)

    def _build_options_group(self) -> QGroupBox:
        """The options of the import (#1415), as in GSAK's Load GPX dialog."""
        group = QGroupBox(tr("gps_opt_group"))
        box = QVBoxLayout(group)

        # GSAK's "Database update options": which caches are added / updated.
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel(tr("import_opt_update_mode")))
        self._mode_combo = QComboBox()
        mode_texts = {
            "always":   tr("import_mode_always"),
            "newer":    tr("import_mode_newer"),
            "existing": tr("import_mode_existing"),
            "add":      tr("import_mode_add"),
        }
        for mode in UPDATE_MODES:
            self._mode_combo.addItem(mode_texts[mode], userData=mode)
        self._mode_combo.setToolTip(tr("import_opt_update_mode_tip"))
        mode_row.addWidget(self._mode_combo)
        mode_row.addStretch()
        box.addLayout(mode_row)

        # GSAK's "Found status update".
        found_row = QHBoxLayout()
        found_row.addWidget(QLabel(tr("import_opt_found_status")))
        self._found_combo = QComboBox()
        found_texts = {
            "found_only": tr("import_found_found_only"),
            "always":     tr("import_found_always"),
            "never":      tr("import_found_never"),
        }
        for mode in FOUND_STATUS_MODES:
            self._found_combo.addItem(found_texts[mode], userData=mode)
        self._found_combo.setToolTip(tr("import_opt_found_status_tip"))
        found_row.addWidget(self._found_combo)
        found_row.addStretch()
        box.addLayout(found_row)

        # GSAK's "Found symbol" and "Update symbol".
        sym_row = QHBoxLayout()
        sym_label = QLabel(tr("import_opt_found_symbol"))
        sym_label.setToolTip(tr("import_opt_found_symbol_tip"))
        sym_row.addWidget(sym_label)
        self._found_symbol_edit = QLineEdit()
        self._found_symbol_edit.setPlaceholderText(FOUND_SYMBOL)
        self._found_symbol_edit.setToolTip(tr("import_opt_found_symbol_tip"))
        self._found_symbol_edit.setMaximumWidth(200)
        sym_row.addWidget(self._found_symbol_edit)
        sym_row.addSpacing(12)
        self._chk_update_symbol = QCheckBox(tr("import_opt_update_symbol"))
        self._chk_update_symbol.setToolTip(tr("import_opt_update_symbol_tip"))
        sym_row.addWidget(self._chk_update_symbol)
        sym_row.addStretch()
        box.addLayout(sym_row)

        # GSAK's "Additional waypoints".
        wpt_row = QHBoxLayout()
        wpt_row.addWidget(QLabel(tr("import_opt_waypoints")))
        self._wpt_combo = QComboBox()
        wpt_texts = {
            "child":   tr("import_wpts_child"),
            "exclude": tr("import_wpts_exclude"),
        }
        for mode in WAYPOINT_MODES:
            self._wpt_combo.addItem(wpt_texts[mode], userData=mode)
        self._wpt_combo.setToolTip(tr("import_opt_waypoints_tip"))
        wpt_row.addWidget(self._wpt_combo)
        wpt_row.addStretch()
        box.addLayout(wpt_row)

        # GSAK's "Lock fields": fields an import leaves as they are on caches
        # already in the database.
        lock_row = QHBoxLayout()
        lock_label = QLabel(tr("import_opt_lock_fields"))
        lock_label.setToolTip(tr("import_opt_lock_fields_tip"))
        lock_row.addWidget(lock_label)
        self._lock_summary = QLabel()
        self._lock_summary.setWordWrap(True)
        self._lock_summary.setToolTip(tr("import_opt_lock_fields_tip"))
        lock_row.addWidget(self._lock_summary, 1)
        self._lock_btn = QPushButton(tr("import_lock_choose"))
        self._lock_btn.setToolTip(tr("import_opt_lock_fields_tip"))
        self._lock_btn.clicked.connect(self._choose_locked_fields)
        lock_row.addWidget(self._lock_btn)
        box.addLayout(lock_row)
        self._show_locked_fields()

        self._chk_set_user_flag = QCheckBox(tr("import_opt_set_user_flag"))
        self._chk_set_user_flag.setToolTip(tr("import_opt_set_user_flag_tip"))
        box.addWidget(self._chk_set_user_flag)

        # The two below only work together with "Set the user flag", as in
        # GSAK; they keep their state while it is off, but are greyed out
        # and not used (GpxImportOptions.flag_only_matched /
        # clear_flags_first).
        self._chk_flag_only_matched = QCheckBox(tr("import_opt_flag_only_matched"))
        self._chk_flag_only_matched.setToolTip(tr("import_opt_flag_only_matched_tip"))
        self._chk_clear_user_flags = QCheckBox(tr("import_opt_clear_user_flags"))
        self._chk_clear_user_flags.setToolTip(tr("import_opt_clear_user_flags_tip"))
        for chk in (self._chk_flag_only_matched, self._chk_clear_user_flags):
            row = QHBoxLayout()
            row.addSpacing(20)
            row.addWidget(chk)
            row.addStretch()
            box.addLayout(row)

        self._chk_set_user_flag.toggled.connect(self._update_option_states)

        # #520: Delete files when finished — to the trash, never for good.
        self._chk_delete_files = QCheckBox(tr("import_opt_delete_files"))
        self._chk_delete_files.setToolTip(tr("import_opt_delete_files_tip"))
        box.addWidget(self._chk_delete_files)
        hint = QLabel(tr("import_opt_delete_files_hint"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        hint_row = QHBoxLayout()
        hint_row.addSpacing(20)
        hint_row.addWidget(hint, 1)
        box.addLayout(hint_row)

        # GSAK's "Clear database before loading": asked again before each
        # import, never restored from "last used".
        self._chk_clear_db = QCheckBox(tr("import_opt_clear_database"))
        self._chk_clear_db.setToolTip(tr("import_opt_clear_database_tip"))
        box.addWidget(self._chk_clear_db)

        # GSAK's "Post load macro".
        macro_row = QHBoxLayout()
        macro_label = QLabel(tr("import_opt_post_macro"))
        macro_label.setToolTip(tr("import_opt_post_macro_tip"))
        macro_row.addWidget(macro_label)
        self._post_macro_label = QLabel()
        macro_row.addWidget(self._post_macro_label, 1)
        self._post_macro_btn = QPushButton(tr("import_browse"))
        self._post_macro_btn.clicked.connect(self._choose_post_macro)
        macro_row.addWidget(self._post_macro_btn)
        self._post_macro_clear = QPushButton("✕")
        self._post_macro_clear.setToolTip(tr("import_post_macro_clear_tip"))
        self._post_macro_clear.setFixedWidth(self._post_macro_clear.sizeHint().height())
        self._post_macro_clear.clicked.connect(lambda: self._set_post_macro(""))
        macro_row.addWidget(self._post_macro_clear)
        box.addLayout(macro_row)
        self._set_post_macro("")

        # GSAK's "Show summary".
        self._chk_show_summary = QCheckBox(tr("import_opt_show_summary"))
        self._chk_show_summary.setToolTip(tr("import_opt_show_summary_tip"))
        box.addWidget(self._chk_show_summary)

        # GSAK's "Decode HTML entities" and "Keep current cache focus".
        self._chk_decode_html = QCheckBox(tr("import_opt_decode_html"))
        self._chk_decode_html.setToolTip(tr("import_opt_decode_html_tip"))
        box.addWidget(self._chk_decode_html)
        self._chk_keep_focus = QCheckBox(tr("import_opt_keep_focus"))
        self._chk_keep_focus.setToolTip(tr("import_opt_keep_focus_tip"))
        box.addWidget(self._chk_keep_focus)

        # #1415: country / state / county from the coordinates of the
        # imported caches (GSAK's County/State update, without letter codes).
        self._loc_row = QWidget()
        loc_box = QVBoxLayout(self._loc_row)
        loc_box.setContentsMargins(0, 4, 0, 0)
        loc_box.addWidget(QLabel(tr("import_opt_locations")))
        fields_row = QHBoxLayout()
        fields_row.addSpacing(20)
        self._chk_loc: dict[str, QCheckBox] = {}
        for name in LOCATION_FIELDS:
            chk = QCheckBox(tr(f"col_{name}"))
            chk.toggled.connect(self._update_option_states)
            self._chk_loc[name] = chk
            fields_row.addWidget(chk)
        fields_row.addStretch()
        loc_box.addLayout(fields_row)
        loc_mode_row = QHBoxLayout()
        loc_mode_row.addSpacing(20)
        self._rb_loc_empty = QRadioButton(tr("import_opt_loc_only_empty"))
        self._rb_loc_empty.setToolTip(tr("import_opt_loc_only_empty_tip"))
        self._rb_loc_always = QRadioButton(tr("import_opt_loc_always"))
        self._rb_loc_always.setToolTip(tr("import_opt_loc_always_tip"))
        self._loc_mode = QButtonGroup(self)
        for rb in (self._rb_loc_empty, self._rb_loc_always):
            self._loc_mode.addButton(rb)
            loc_mode_row.addWidget(rb)
        loc_mode_row.addStretch()
        loc_box.addLayout(loc_mode_row)
        box.addWidget(self._loc_row)
        # Without the boundary lookup there is nothing to choose.
        from opensak.utils import flags
        self._loc_row.setVisible(flags.reverse_geocoding)

        # GSAK's "Use defaults": the options only, not the database or files.
        reset_row = QHBoxLayout()
        reset_row.addStretch()
        self._reset_btn = QPushButton(tr("import_opt_reset"))
        self._reset_btn.setToolTip(tr("import_opt_reset_tip"))
        self._reset_btn.clicked.connect(self._reset_options)
        reset_row.addWidget(self._reset_btn)
        box.addLayout(reset_row)

        self._update_option_states()
        return group

    def _reset_options(self) -> None:
        """#1415: all options back to their defaults (GSAK's "Use defaults");
        the database and the file list stay."""
        self._apply_options(GpxImportOptions())

    @property
    def keep_focus(self) -> bool:
        """#1415, "Keep the selected cache": the main window selects the
        cache it showed before, after an import that changed the list."""
        return self._run_options.keep_focus and self._any_success

    def _set_post_macro(self, path: str) -> None:
        """#1415: show *path* as the macro to run after the import."""
        self._post_macro = path
        self._post_macro_label.setText(Path(path).name if path else tr("import_lock_none"))
        self._post_macro_label.setToolTip(path or tr("import_opt_post_macro_tip"))
        self._post_macro_clear.setEnabled(bool(path))

    def _choose_post_macro(self) -> None:
        from opensak.macro.permissions import macros_dir
        start = str(Path(self._post_macro).parent) if self._post_macro else str(macros_dir())
        path, _ = QFileDialog.getOpenFileName(
            self, tr("import_post_macro_choose_title"), start, "Lua (*.lua)")
        if path:
            self._set_post_macro(str(Path(path)))

    def _queue_post_macro(self) -> None:
        """#1415: after an import that went through (something imported, not
        cancelled), remember the macro to run when the dialog closes. It
        runs on the open database, so not after an import into another one."""
        path = self._run_options.post_macro
        cancelled = self._import_cancel is not None and self._import_cancel.is_set()
        if not path or not self._any_success or cancelled:
            return
        from opensak.db.manager import get_db_manager
        active = get_db_manager().active_path
        if (self._target_db_path is not None and active is not None
                and Path(self._target_db_path).resolve() != Path(active).resolve()):
            self._append_log(tr("import_post_macro_other_db", name=Path(path).name))
            return
        if not Path(path).is_file():
            self._append_log(tr("import_post_macro_missing", path=path))
            self._had_problems = True
            return
        self.post_macro_to_run = Path(path)
        if self._run_options.show_summary:
            self._append_log(tr("import_post_macro_queued", name=Path(path).name))

    def _show_locked_fields(self) -> None:
        """The locked fields as text next to the "Choose…" button."""
        self._lock_summary.setText(
            ", ".join(locked_field_label(f) for f in self._locked_fields)
            or tr("import_lock_none"))

    def _choose_locked_fields(self) -> None:
        dlg = LockedFieldsDialog(self._locked_fields, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._locked_fields = dlg.locked_fields()
            self._show_locked_fields()

    def _update_option_states(self) -> None:
        on = self._chk_set_user_flag.isChecked()
        self._chk_flag_only_matched.setEnabled(on)
        self._chk_clear_user_flags.setEnabled(on)
        # The mode only matters with at least one field to look up.
        if hasattr(self, "_chk_loc"):
            any_field = any(c.isChecked() for c in self._chk_loc.values())
            self._rb_loc_empty.setEnabled(any_field)
            self._rb_loc_always.setEnabled(any_field)

    def _collect_options(self) -> GpxImportOptions:
        return GpxImportOptions(
            set_user_flag=self._chk_set_user_flag.isChecked(),
            user_flag_only_matched=self._chk_flag_only_matched.isChecked(),
            clear_user_flags=self._chk_clear_user_flags.isChecked(),
            delete_files=self._chk_delete_files.isChecked(),
            location_fields=tuple(n for n in LOCATION_FIELDS if self._chk_loc[n].isChecked()),
            location_only_empty=not self._rb_loc_always.isChecked(),
            update_mode=self._mode_combo.currentData() or "always",
            locked_fields=self._locked_fields,
            found_status=self._found_combo.currentData() or "found_only",
            additional_waypoints=self._wpt_combo.currentData() or "child",
            show_summary=self._chk_show_summary.isChecked(),
            clear_database=self._chk_clear_db.isChecked(),
            post_macro=self._post_macro,
            decode_html=self._chk_decode_html.isChecked(),
            found_symbol=self._found_symbol_edit.text().strip() or FOUND_SYMBOL,
            update_symbol=self._chk_update_symbol.isChecked(),
            keep_focus=self._chk_keep_focus.isChecked(),
        )

    def _apply_options(self, options: GpxImportOptions) -> None:
        self._chk_set_user_flag.setChecked(options.set_user_flag)
        self._chk_flag_only_matched.setChecked(options.user_flag_only_matched)
        self._chk_clear_user_flags.setChecked(options.clear_user_flags)
        self._chk_delete_files.setChecked(options.delete_files)
        self._chk_show_summary.setChecked(options.show_summary)
        self._chk_clear_db.setChecked(options.clear_database)
        self._set_post_macro(options.post_macro)
        self._chk_decode_html.setChecked(options.decode_html)
        self._found_symbol_edit.setText(options.found_symbol)
        self._chk_update_symbol.setChecked(options.update_symbol)
        self._chk_keep_focus.setChecked(options.keep_focus)
        self._mode_combo.setCurrentIndex(max(0, self._mode_combo.findData(options.update_mode)))
        self._found_combo.setCurrentIndex(
            max(0, self._found_combo.findData(options.found_status)))
        self._wpt_combo.setCurrentIndex(
            max(0, self._wpt_combo.findData(options.additional_waypoints)))
        self._locked_fields = tuple(options.locked_fields)
        self._show_locked_fields()
        for name, chk in self._chk_loc.items():
            chk.setChecked(name in options.location_fields)
        (self._rb_loc_empty if options.location_only_empty
         else self._rb_loc_always).setChecked(True)
        self._update_option_states()

    # ── Settings ──────────────────────────────────────────────────────────────

    def _collect_settings(self) -> GpxImportSettings:
        database = (
            self._db_combo.currentData()
            if self._db_combo is not None and self._db_combo.count() > 0
            else None
        )
        return GpxImportSettings(
            database=str(database) if database is not None else "",
            files=[str(p) for p in self._selected_paths if p not in self._folders],
            folders=[str(p) for p in self._selected_paths if p in self._folders],
            options=self._collect_options(),
        )

    def _apply_settings(self, settings: GpxImportSettings) -> None:
        if self._db_combo is not None and settings.database:
            for i in range(self._db_combo.count()):
                if str(self._db_combo.itemData(i)) == settings.database:
                    self._db_combo.setCurrentIndex(i)
                    break
        self._apply_options(settings.options)
        self._file_list.clear()
        self._selected_paths = []
        self._folders = set()
        self._update_run()
        self._remove_btn.setEnabled(False)
        # Files and folders that have been moved or deleted since are left out.
        files = [Path(f) for f in settings.files]
        folders = [Path(f) for f in settings.folders]
        existing_files = [p for p in files if p.is_file()]
        existing_folders = [p for p in folders if p.is_dir()]
        missing = len(files) + len(folders) - len(existing_files) - len(existing_folders)
        self._log.clear()
        if missing:
            self._append_log(tr("import_settings_missing_files", count=missing))
        self.add_files(existing_files)
        self.add_folders(existing_folders)

    # ── File management ───────────────────────────────────────────────────────

    def _filter_companion_wpts(self, new_paths: list[Path]) -> list[Path]:
        from opensak.importer import _is_companion_gpx

        gpx_in_new = [p for p in new_paths if p.suffix.lower() == ".gpx"]
        if not gpx_in_new:
            return new_paths

        # Identify which new GPX files are companion (waypoints-only) files.
        new_companions = {p for p in gpx_in_new if _is_companion_gpx(p)}
        if not new_companions:
            return new_paths

        # Only filter companions when at least one main cache GPX is present
        # (in the new batch or already in the list). If all files are companions,
        # the user is importing them standalone — keep all.
        has_main = any(p not in new_companions for p in gpx_in_new)
        if not has_main:
            has_main = any(
                p.suffix.lower() == ".gpx" and not _is_companion_gpx(p)
                for p in self._selected_paths
            )
        if not has_main:
            return new_paths

        return [p for p in new_paths if p not in new_companions]

    def add_files(self, paths: list[Path]) -> None:
        """Add files to the import list (used by drag & drop from MainWindow)."""
        paths = self._filter_companion_wpts(paths)
        existing_names = {
            p.name for p in self._selected_paths if p not in self._folders
        }
        for p in paths:
            if p.name not in existing_names:
                self._add_entry(p)
                existing_names.add(p.name)
        self._update_run()

    def add_folders(self, folders: list[Path]) -> None:
        """Add folders to the import list: each imports every GPX / zip file
        directly in it, looked up when the import starts."""
        for folder in folders:
            if folder not in self._folders:
                self._folders.add(folder)
                self._add_entry(folder)
        self._update_run()

    def _add_entry(self, path: Path) -> None:
        self._selected_paths.append(path)
        item = QListWidgetItem(self._entry_text("⏳", len(self._selected_paths) - 1))
        item.setToolTip(str(path))
        self._file_list.addItem(item)

    def _entry_text(self, icon: str, row: int) -> str:
        path = self._selected_paths[row]
        if path in self._folders:
            return f"{icon}  📁 {path.name or path}"
        return f"{icon}  {path.name}"

    def _set_row_icon(self, row: int, icon: str) -> None:
        item = self._file_list.item(row)
        if item:
            item.setText(self._entry_text(icon, row))

    def _update_run(self) -> None:
        """Work out the files an import of the current entries covers.

        Folders are looked up again on every call, so a later import picks
        up files added to them since. A file listed twice (on its own and
        in a folder) is imported once.
        """
        self._run_paths, self._run_rows = [], []
        seen: set[Path] = set()
        for row, entry in enumerate(self._selected_paths):
            files = folder_import_files(entry) if entry in self._folders else [entry]
            for f in files:
                if f not in seen:
                    seen.add(f)
                    self._run_paths.append(f)
                    self._run_rows.append(row)
        self._import_btn.setEnabled(bool(self._selected_paths))

    def _browse(self) -> None:
        settings = get_settings()
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("import_browse_title"),
            settings.last_import_dir,
            tr("import_file_filter")
        )
        if paths:
            self.add_files([Path(s) for s in paths])
            if self._selected_paths:
                settings.last_import_dir = str(Path(paths[-1]).parent)

    def _browse_folder(self) -> None:
        settings = get_settings()
        folder = QFileDialog.getExistingDirectory(
            self, tr("import_browse_folder_title"), settings.last_import_dir,
        )
        if folder:
            self.add_folders([Path(folder)])
            settings.last_import_dir = str(Path(folder))

    def _remove_selected(self) -> None:
        selected_rows = sorted(
            [self._file_list.row(item) for item in self._file_list.selectedItems()],
            reverse=True
        )
        for row in selected_rows:
            self._file_list.takeItem(row)
            self._folders.discard(self._selected_paths.pop(row))

        self._update_run()
        self._remove_btn.setEnabled(False)

    def _on_selection_changed(self) -> None:
        self._remove_btn.setEnabled(bool(self._file_list.selectedItems()))

    # ── Import ────────────────────────────────────────────────────────────────

    def _start_import(self) -> None:
        if not self._selected_paths:
            return
        self._update_run()
        if not self._run_paths:
            self._log.clear()
            self._append_log(tr("import_folder_empty"))
            return
        if self._chk_clear_db.isChecked() and not self._confirm_clear_database():
            return

        self._import_btn.setEnabled(False)
        self._browse_btn.setEnabled(False)
        self._browse_folder_btn.setEnabled(False)
        self._remove_btn.setEnabled(False)
        # Loading other settings would replace the list being imported.
        self._settings_group.setEnabled(False)
        self._options_group.setEnabled(False)
        # Issue #802 / #1265: Close becomes Cancel while the import runs;
        # _on_close_clicked() sets the worker's cancel flag instead of
        # closing, and the import stops after the batch in progress.
        self._close_btn.setText(tr("cancel"))
        self._close_btn.setEnabled(True)
        self._progress.setVisible(True)
        self._any_success = False
        self._failed_rows = set()
        self._imported_codes = set()
        self._new_codes = set()
        self._had_problems = False
        self.post_macro_to_run = None
        self._run_options = self._collect_options()
        self._log.clear()

        # Reset all list item icons to waiting
        for row in range(self._file_list.count()):
            self._set_row_icon(row, "⏳")

        target_db_path = (
            self._db_combo.currentData()
            if self._db_combo is not None and self._db_combo.count() > 0
            else None
        )
        self._target_db_path = target_db_path
        try:
            GpxImportProfile.save_last_used(self._collect_settings())
        except OSError:
            pass  # failing to remember the settings must not block the import
        self._worker = ImportWorker(list(self._run_paths), target_db_path=target_db_path,
                                    options=self._run_options)
        self._import_cancel = self._worker.cancel
        self._worker.flags_cleared.connect(self._on_flags_cleared)
        self._worker.caches_deleted.connect(self._on_caches_deleted)
        self._worker.start_failed.connect(self._on_start_failed)
        self._worker.files_trashed.connect(self._on_files_trashed)
        self._worker.file_started.connect(self._on_file_started)
        self._worker.file_finished.connect(self._on_file_finished)
        self._worker.file_error.connect(self._on_file_error)
        self._worker.progress.connect(self._on_progress)
        self._worker.total.connect(self._on_total)
        # React to QThread.finished (thread already stopped) rather than a signal
        # emitted from inside run(). Connect _on_all_done before deleteLater so it
        # runs first; both are queued, and by the time they run isRunning() is
        # false, so deleting the worker can never abort the process.
        self._worker.finished.connect(self._on_all_done)
        # Issue #802 follow-up: without this, self._worker kept pointing at
        # a QThread whose C++ object deleteLater() (connected right below)
        # had already destroyed — a later Close click's isRunning() check
        # then hit "RuntimeError: Internal C++ object already deleted."
        # _on_worker_finished only runs once run() has returned and
        # isRunning() is already false, so it's always safe here.
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _confirm_clear_database(self) -> bool:
        """#1415: "Clear database before loading" deletes every cache of the
        target database — ask each time, naming the database and the count.
        No is the default."""
        from opensak.db.database import session_on
        from opensak.db.models import Cache
        target = (self._db_combo.currentData()
                  if self._db_combo is not None and self._db_combo.count() > 0 else None)
        name = (self._db_combo.currentText()
                if self._db_combo is not None and self._db_combo.count() > 0 else "")
        try:
            with session_on(target) as session:
                count = session.query(Cache).count()
        except Exception:
            count = -1
        if count == 0:
            return True
        reply = QMessageBox.warning(
            self, tr("import_clear_db_title"),
            tr("import_clear_db_confirm", name=name, count=count if count >= 0 else "?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _on_caches_deleted(self, count: int) -> None:
        self._append_log(tr("import_caches_deleted", count=count))
        # The grid must drop them even if no file imports.
        self._any_success = True

    def _on_file_started(self, index: int, name: str) -> None:
        row = self._run_rows[index]
        self._set_row_icon(row, "🔄")
        self._file_list.scrollToItem(self._file_list.item(row))
        self._append_log(tr("import_running_file", name=name))
        self._progress.setRange(0, 0)  # indeterminate while pre-counting

    def _on_total(self, total: int) -> None:
        if total > 0:
            self._progress.setRange(0, total)
            self._progress.setValue(0)
        else:
            self._progress.setRange(0, 0)

    def _on_progress(self, count: int) -> None:
        if count < 0:
            self._replace_last_log_line(f"  {tr('import_saving')}")
        elif count % 100 == 0 and count > 0:
            self._replace_last_log_line(f"  {tr('import_progress', count=count)}")
        if count >= 0 and self._progress.maximum() > 0:
            self._progress.setValue(count)

    def _on_file_finished(self, index: int, result) -> None:
        path = self._run_paths[index]
        row = self._run_rows[index]
        # A folder stays marked failed when one of its files failed.
        # Issue #648: a file that only gave warnings and imported nothing is
        # not a plain success.
        nothing = (result.created == 0 and result.updated == 0 and result.waypoints == 0
                   and result.flag_only == 0)
        if row not in self._failed_rows:
            self._set_row_icon(row, "⚠️" if result.warnings and nothing else "✅")

        lines = [
            tr("import_complete", name=path.name),
            f"  {tr('import_new_caches'):<20} {result.created}",
            f"  {tr('import_updated'):<20} {result.updated}",
            f"  {tr('import_waypoints'):<20} {result.waypoints}",
            f"  {tr('import_skipped'):<20} {result.skipped}",
        ]
        if result.flag_only:
            lines.insert(3, f"  {tr('import_flag_only'):<20} {result.flag_only}")
        if result.not_updated:
            lines.append(f"  {tr('import_not_updated'):<20} {result.not_updated}")
        if result.not_added:
            lines.append(f"  {tr('import_not_added'):<20} {result.not_added}")
        if result.found_cleared:
            lines.append(f"  {tr('import_found_cleared'):<20} {result.found_cleared}")
        # Issue #648: the importer's warnings (waypoints without a cache,
        # .loc files, unknown custom fields) were never shown here.
        if result.warnings:
            lines.append(tr("gsak_import_warnings_header", count=len(result.warnings)))
            for w in result.warnings:
                lines.append(f"    ⚠ {w}")
        if result.errors:
            lines.append(tr("import_errors_header", count=len(result.errors)))
            for e in result.errors_shown():
                lines.append(f"    - {e}")

        self._append_log("\n".join(lines))
        if result.errors or result.warnings:
            self._had_problems = True

        if result.created > 0 or result.updated > 0 or result.flag_only > 0:
            self._any_success = True
        self._imported_codes |= result.gc_codes
        self._new_codes |= result.new_codes

    def _on_flags_cleared(self, count: int) -> None:
        self._append_log(tr("import_user_flags_cleared", count=count))
        # The grid shows the flags: refresh it even if no file imports.
        self._any_success = True

    def _on_files_trashed(self, trashed: list, errors: list) -> None:
        """#520: report the files moved to the trash, and take them off
        the list (folder entries stay), so Import again doesn't miss them."""
        if trashed:
            self._append_log(tr("import_files_trashed", count=len(trashed)))
        for e in errors:
            self._append_log(tr("import_trash_failed", error=e))
        if errors:
            self._had_problems = True
        gone = set(trashed)
        for row in reversed(range(len(self._selected_paths))):
            path = self._selected_paths[row]
            if path in gone and path not in self._folders:
                self._file_list.takeItem(row)
                self._selected_paths.pop(row)
        self._update_run()
        # Still running: _on_all_done() (and the location step) re-enable it.
        self._import_btn.setEnabled(False)
        if gone:
            try:
                GpxImportProfile.save_last_used(self._collect_settings())
            except OSError:
                pass

    def _on_start_failed(self, msg: str) -> None:
        self._append_log(tr("import_start_failed", error=msg))
        self._had_problems = True

    def _on_file_error(self, index: int, msg: str) -> None:
        path = self._run_paths[index]
        row = self._run_rows[index]
        self._failed_rows.add(row)
        self._set_row_icon(row, "❌")
        self._append_log(f"{tr('import_failed')} {path.name}\n{msg}")
        self._had_problems = True

    def _on_all_done(self) -> None:
        self._progress.setVisible(False)

        cancelled = self._import_cancel is not None and self._import_cancel.is_set()
        if cancelled:
            self._had_problems = True
            self._append_log(tr("import_cancelled"))
        else:
            self._append_log(tr("import_all_done", count=len(self._run_paths)))

        if self._any_success:
            self.import_completed.emit()

        from opensak.utils import flags
        if (flags.reverse_geocoding and self._any_success and not cancelled
                and self._run_options.location_fields and self._imported_codes):
            self._start_geocoding()
        else:
            self._browse_btn.setEnabled(True)
            self._browse_folder_btn.setEnabled(True)
            self._settings_group.setEnabled(True)
            self._options_group.setEnabled(True)
            self._import_btn.setText(tr("import_again"))
            self._import_btn.setEnabled(True)
            self._close_btn.setText(tr("close"))
            self._close_btn.setEnabled(True)
            self._close_if_quiet()

    def _close_if_quiet(self) -> None:
        """#1415, "Show summary" off: close the dialog once everything is
        done, unless there is something to read (errors, warnings, failed
        files, cancelled). Queued, so the workers' finished handlers run
        first; the main window's status bar then shows the result.
        Everything is done here, so the macro after the import is queued
        first."""
        self._queue_post_macro()
        if not self._run_options.show_summary and not self._had_problems:
            QTimer.singleShot(0, self.accept)

    def _start_geocoding(self) -> None:
        from opensak.gui.dialogs.update_location_dialog import ReverseGeocodeWorker
        from opensak.geo.reverse_geocode import rows_for_codes

        self._append_log(tr("import_geocode_running"))

        # The database imported into — not necessarily the active one.
        # #1415: the imported caches only, with the fields and mode chosen.
        options = self._run_options
        rows = rows_for_codes(self._imported_codes, self._target_db_path,
                              fields=options.location_fields,
                              only_empty=options.location_only_empty,
                              locked=options.locked_location_fields(),
                              new_codes=self._new_codes)

        if not rows:
            self._finish_geocoding()
            return

        self._progress.setRange(0, 0)  # indeterminate — batch runs instantly
        self._progress.setVisible(True)
        self._geocode_rows = rows

        # Issue #802: the geocode step *can* be cancelled responsively
        # (ReverseGeocodeWorker checks a flag between rows), so relabel
        # Close to Cancel and keep it enabled/clickable — _on_close_clicked()
        # routes the click to request_cancel() instead of closing.
        self._close_btn.setText(tr("cancel"))
        self._close_btn.setEnabled(True)

        # parent=self (issue #802, matching #801's fix in
        # update_location_dialog.py): keeps the C++ object owned by the
        # dialog, so Python refcounting can never delete a running thread
        # on its own.
        self._geo_worker = ReverseGeocodeWorker(
            rows, parent=self, db_path=self._target_db_path,
            fields=options.location_fields, only_empty=options.location_only_empty,
        )
        self._geo_worker.all_done.connect(self._on_geocode_done)
        self._geo_worker.cancelled.connect(self._on_geocode_done)
        self._geo_worker.finished.connect(self._on_geo_worker_finished)
        self._geo_worker.finished.connect(self._geo_worker.deleteLater)
        self._geo_worker.start()

    def _on_geocode_done(self, result) -> None:
        self._progress.setVisible(False)
        self._append_log(tr(
            "update_loc_done",
            updated=result.updated,
            skipped=result.skipped,
            errors=result.errors,
        ))
        if result.updated > 0:
            self.import_completed.emit()
        if result.errors or getattr(result, "cancelled", False):
            self._had_problems = True
        self._finish_geocoding()

    def _finish_geocoding(self) -> None:
        self._browse_btn.setEnabled(True)
        self._browse_folder_btn.setEnabled(True)
        self._settings_group.setEnabled(True)
        self._options_group.setEnabled(True)
        self._import_btn.setText(tr("import_again"))
        self._import_btn.setEnabled(True)
        # Issue #802: revert Close back from its "Cancel" state.
        self._close_btn.setText(tr("close"))
        self._close_btn.setEnabled(True)
        self._close_if_quiet()

    def _on_worker_finished(self) -> None:
        """run() has returned and the thread has stopped — only now is it
        safe to drop our reference. Mirrors update_location_dialog.py's
        ReverseGeocodeWorker handling (#801/#802)."""
        self._worker = None

    def _on_geo_worker_finished(self) -> None:
        """See _on_worker_finished() above — same reasoning, for the
        reverse-geocode step's worker."""
        self._geo_worker = None

    def _on_close_clicked(self) -> None:
        """
        Issue #802: the Close button used to stay enabled throughout an
        import (and the follow-up "Looking up missing location data" step),
        and clicking it mid-operation blocked the GUI thread on
        closeEvent()'s synchronous worker.wait() — a freeze that looked and
        felt like a hang or crash on a large import.

        While the import or the geocode step runs, the button is relabelled
        "Cancel" and routed here instead of closing (#1265: Escape and the
        window's close button too, via _close_while_running()). Both steps
        only set a flag here and return immediately: the import stops after
        the batch in progress (ImportWorker.cancel) and _on_all_done()
        reports it; ReverseGeocodeWorker checks its flag between rows and
        reports via cancelled → _on_geocode_done() → _finish_geocoding().
        """
        cancelled_geocode = False
        try:
            if self._geo_worker is not None and self._geo_worker.isRunning():
                self._geo_worker.request_cancel()
                cancelled_geocode = True
        except RuntimeError:
            # Belt-and-suspenders alongside the _on_*_finished nulling
            # above (#802 follow-up): the C++ QThread object can in theory
            # already be gone by the time this runs. Treat that the same
            # as "not running" rather than crashing.
            self._geo_worker = None
        if cancelled_geocode:
            self._close_btn.setEnabled(False)
            return

        try:
            if self._worker is not None and self._worker.isRunning():
                # #1265: Cancel during the import itself — it stops after
                # the batch in progress; _on_all_done() reports it.
                self._worker.cancel.set()
                self._close_btn.setEnabled(False)
                return
        except RuntimeError:
            self._worker = None

        self.accept()

    def _guarded_workers(self):
        return (self._worker, self._geo_worker)

    def _close_while_running(self) -> None:
        # #1265: Escape and the window's close button do what Cancel does.
        self._on_close_clicked()

    # ── Log helpers ───────────────────────────────────────────────────────────

    def _append_log(self, text: str) -> None:
        current = self._log.toPlainText()
        separator = "\n" + ("─" * 40) + "\n" if current else ""
        self._log.setPlainText(current + separator + text)
        self._log.verticalScrollBar().setValue(
            self._log.verticalScrollBar().maximum()
        )

    def _replace_last_log_line(self, new_line: str) -> None:
        text = self._log.toPlainText()
        lines = text.rsplit("\n", 1)
        self._log.setPlainText(lines[0] + "\n" + new_line)
