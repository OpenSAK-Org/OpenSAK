"""move_caches_dialog.py — Dialog for moving or copying caches to another database.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QButtonGroup,
)
from PySide6.QtCore import Qt, QThread, Signal

from opensak.db.transfer import (
    CustomFieldsDiffer, TransferOptions, TransferResult, count_existing, run_transfer,
)
from opensak.db.transfer_settings import TransferProfile, TransferSettings
from opensak.gui.dialogs.file_export_dialog import SavedSettingsDialog
from opensak.lang import tr
from opensak.gui.dialogs.widgets import WorkerGuardMixin, clamp_dialog_height_to_screen
from opensak.utils import flags
from opensak.utils.cancel import CancelFlag


class _MoveWorker(QThread):
    """Background thread that copies caches to the target DB, optionally
    deleting them from the source DB."""

    finished = Signal(int)   # number of caches moved/copied
    cancelled = Signal(int)  # cancelled; number moved/copied until then
    error = Signal(str)

    def __init__(
        self,
        gc_codes: list[str],
        source_db_path: Path,
        target_db_path: Path,
        copy_only: bool = False,
        options: Optional[TransferOptions] = None,
    ):
        super().__init__()
        self.gc_codes = gc_codes
        self.source_db_path = source_db_path
        self.target_db_path = target_db_path
        self.copy_only = copy_only
        self.options = options
        self.result = TransferResult()   # set before finished / cancelled
        self.cancel = CancelFlag()

    def run(self) -> None:
        try:
            # Checked between chunks only: a chunk written to the target is
            # always deleted from the source as well (#1265).
            self.result = run_transfer(
                self.gc_codes, self.source_db_path, self.target_db_path,
                copy_only=self.copy_only, options=self.options,
                should_cancel=self.cancel.is_set,
            )
        except CustomFieldsDiffer as exc:
            self.error.emit(tr("transfer_custom_fields_differ", names=", ".join(exc.names)))
            return
        except Exception as exc:
            self.error.emit(str(exc))
            return
        if self.cancel.is_set():
            self.cancelled.emit(self.result.written)
        else:
            self.finished.emit(self.result.written)


class MoveCachesDialog(WorkerGuardMixin, SavedSettingsDialog):
    """Dialog that lets the user move or copy caches to another database."""

    # The view of the active database has to be reloaded. Not sent when the
    # target is opened instead (open_target_path).
    caches_moved = Signal()

    _profile_cls = TransferProfile
    _settings_tr_keys = {
        "label":         "shortcut_settings",
        "save_title":    "transfer_settings_save_title",
        "overwrite_msg": "transfer_settings_overwrite_msg",
        "delete_msg":    "transfer_settings_delete_msg",
        "load_error":    "transfer_settings_load_error",
    }

    def __init__(
        self,
        parent,
        selected_gc_code: Optional[str],
        flagged_gc_codes: list[str],
        all_gc_codes: list[str],
        copy_only: bool = False,
    ):
        super().__init__(parent)
        clamp_dialog_height_to_screen(self, parent)
        self._copy_only = copy_only
        self._title_key = "copy_caches_title" if copy_only else "move_caches_title"
        self.setWindowTitle(tr(self._title_key))
        self.setMinimumWidth(380)

        self._selected_gc_code = selected_gc_code
        self._flagged_gc_codes = flagged_gc_codes
        self._all_gc_codes = all_gc_codes
        self._worker: Optional[_MoveWorker] = None
        # The database to open when the dialog has closed (#1499).
        self.open_target_path: Optional[Path] = None

        self._setup_ui()
        self._populate_db_combo()
        self._apply_settings(TransferProfile.load_last_used())

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # ── Scope selection ───────────────────────────────────────────────
        scope_key = "copy_caches_scope_label" if self._copy_only else "move_caches_scope_label"
        scope_lbl = QLabel(tr(scope_key))
        layout.addWidget(scope_lbl)

        self._scope_group = QButtonGroup(self)

        self._radio_selected = QRadioButton(
            tr("move_caches_scope_selected", gc_code=self._selected_gc_code or "—")
        )
        self._radio_selected.setEnabled(self._selected_gc_code is not None)
        self._scope_group.addButton(self._radio_selected, 0)
        layout.addWidget(self._radio_selected)

        self._radio_flagged = QRadioButton(
            tr("move_caches_scope_flagged", count=len(self._flagged_gc_codes))
        )
        self._radio_flagged.setEnabled(len(self._flagged_gc_codes) > 0)
        self._scope_group.addButton(self._radio_flagged, 1)
        layout.addWidget(self._radio_flagged)

        self._radio_all = QRadioButton(
            tr("move_caches_scope_all", count=len(self._all_gc_codes))
        )
        self._radio_all.setEnabled(len(self._all_gc_codes) > 0)
        self._scope_group.addButton(self._radio_all, 2)
        layout.addWidget(self._radio_all)

        # Default to selected if available, else flagged, else all
        if self._selected_gc_code:
            self._radio_selected.setChecked(True)
        elif self._flagged_gc_codes:
            self._radio_flagged.setChecked(True)
        else:
            self._radio_all.setChecked(True)

        # ── Target database ───────────────────────────────────────────────
        db_row = QHBoxLayout()
        target_key = "copy_caches_target_label" if self._copy_only else "move_caches_target_label"
        db_lbl = QLabel(tr(target_key))
        db_row.addWidget(db_lbl)
        self._db_combo = QComboBox()
        self._db_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents
        )
        self._db_combo.setMinimumWidth(180)
        db_row.addWidget(self._db_combo)
        db_row.addStretch()
        layout.addLayout(db_row)

        self._build_options(layout)
        layout.addWidget(self._build_settings_group())

        self._open_target = QCheckBox(tr("transfer_open_target"))
        layout.addWidget(self._open_target)

        # ── Progress ──────────────────────────────────────────────────────
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        # ── Buttons ───────────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_key = "coord_conv_copy_btn" if self._copy_only else "move_caches_btn_move"
        self._move_btn = QPushButton(tr(btn_key))
        self._move_btn.clicked.connect(self._start_move)
        btn_row.addWidget(self._move_btn)

        self._close_btn = QPushButton(tr("close"))
        self._close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._close_btn)

        layout.addLayout(btn_row)

    def _build_options(self, layout: QVBoxLayout) -> None:
        """What happens to caches that are / aren't in the target (#1499)."""
        def combo(*items: tuple[str, str]) -> QComboBox:
            box = QComboBox()
            for value, key in items:
                box.addItem(tr(key), value)
            return box

        exists_group = QGroupBox(tr("transfer_if_exists"))
        exists_layout = QVBoxLayout(exists_group)
        self._if_exists = combo(
            ("replace", "transfer_exists_replace"),
            ("newer", "transfer_exists_newer"),
            ("skip", "transfer_exists_skip"),
            ("flag", "transfer_exists_flag"),
            ("duplicate", "transfer_exists_duplicate"),
        )
        self._if_exists.currentIndexChanged.connect(self._update_enabled)
        exists_layout.addWidget(self._if_exists)
        self._merge_logs = QCheckBox(tr("transfer_merge_logs"))
        self._merge_logs.setToolTip(tr("transfer_merge_tip"))
        self._merge_waypoints = QCheckBox(tr("transfer_merge_waypoints"))
        self._merge_waypoints.setToolTip(tr("transfer_merge_tip"))
        self._flag_existing = QCheckBox(tr("transfer_set_flag"))
        for box in (self._merge_logs, self._merge_waypoints, self._flag_existing):
            exists_layout.addWidget(box)
        layout.addWidget(exists_group)

        missing_group = QGroupBox(tr("transfer_if_missing"))
        missing_layout = QVBoxLayout(missing_group)
        self._if_missing = combo(
            ("add", "transfer_missing_add"),
            ("skip", "transfer_missing_skip"),
        )
        self._if_missing.currentIndexChanged.connect(self._update_enabled)
        missing_layout.addWidget(self._if_missing)
        self._flag_new = QCheckBox(tr("transfer_set_flag"))
        missing_layout.addWidget(self._flag_new)
        layout.addWidget(missing_group)

        self._custom_fields = combo(
            ("sync", "transfer_fields_sync"),
            ("ignore", "transfer_fields_ignore"),
            ("error", "transfer_fields_error"),
        )
        fields_row = QFormLayout()
        fields_label = QLabel(tr("transfer_custom_fields"))
        fields_row.addRow(fields_label, self._custom_fields)
        layout.addLayout(fields_row)
        # Custom fields are part of the companion database (#1028).
        fields_label.setVisible(flags.companion_db)
        self._custom_fields.setVisible(flags.companion_db)

    def _update_enabled(self) -> None:
        if_exists = self._if_exists.currentData()
        replaces = if_exists in ("replace", "newer")
        self._merge_logs.setEnabled(replaces)
        self._merge_waypoints.setEnabled(replaces)
        self._flag_existing.setEnabled(replaces or if_exists == "duplicate")
        self._flag_new.setEnabled(self._if_missing.currentData() == "add")

    def _collect_settings(self) -> TransferSettings:
        return TransferSettings(
            if_exists=self._if_exists.currentData(),
            if_missing=self._if_missing.currentData(),
            merge_logs=self._merge_logs.isChecked(),
            merge_waypoints=self._merge_waypoints.isChecked(),
            flag_existing=self._flag_existing.isChecked(),
            flag_new=self._flag_new.isChecked(),
            custom_fields=self._custom_fields.currentData(),
            open_target=self._open_target.isChecked(),
        )

    def _apply_settings(self, settings: TransferSettings) -> None:
        for box, value in (
            (self._if_exists, settings.if_exists),
            (self._if_missing, settings.if_missing),
            (self._custom_fields, settings.custom_fields),
        ):
            box.setCurrentIndex(max(0, box.findData(value)))
        self._merge_logs.setChecked(settings.merge_logs)
        self._merge_waypoints.setChecked(settings.merge_waypoints)
        self._flag_existing.setChecked(settings.flag_existing)
        self._flag_new.setChecked(settings.flag_new)
        self._open_target.setChecked(settings.open_target)
        self._update_enabled()

    def _confirm_text(self, gc_codes: list[str], target_path: Path) -> str:
        """The question before the transfer: what will happen to the caches
        that are in the target already, and to the others."""
        confirm_key = "copy_caches_confirm" if self._copy_only else "move_caches_confirm"
        parts = [tr(confirm_key, count=len(gc_codes),
                    target=self._db_combo.currentText().strip())]
        existing = count_existing(target_path, gc_codes)
        if existing:
            parts.append(tr("transfer_confirm_existing", count=existing,
                            action=self._if_exists.currentText()))
        if self._if_missing.currentData() == "skip" and (
                existing is None or existing < len(gc_codes)):
            parts.append(tr("transfer_confirm_missing",
                            count=len(gc_codes) - (existing or 0),
                            action=self._if_missing.currentText()))
        if not self._copy_only and (
                self._if_missing.currentData() == "skip"
                or existing and self._if_exists.currentData() in ("newer", "skip", "flag")):
            parts.append(tr("transfer_confirm_move_stay"))
        return "\n\n".join(parts)

    def _result_text(self, text: str) -> str:
        """*text* followed by the numbers of the transfer that aren't 0."""
        result = self._worker.result if self._worker is not None else TransferResult()
        lines = [
            tr(key, count=count) for key, count in (
                ("transfer_result_added", result.added),
                ("transfer_result_replaced", result.replaced),
                ("transfer_result_duplicated", result.duplicated),
                ("transfer_result_flagged", result.flagged),
                ("transfer_result_skipped", result.skipped),
            ) if count
        ]
        return "\n\n".join([text, "\n".join(lines)]) if lines else text

    def _populate_db_combo(self) -> None:
        from opensak.db.manager import get_db_manager

        manager = get_db_manager()
        active_path = manager.active_path
        self._db_combo.clear()
        first_other = -1
        for i, db in enumerate(manager.databases):
            label = db.name
            if db.path == active_path:
                label += f"  ({tr('move_caches_current_db')})"
            else:
                if first_other < 0:
                    first_other = i
            self._db_combo.addItem(label, userData=db.path)

        # Pre-select first database that is NOT the active one
        if first_other >= 0:
            self._db_combo.setCurrentIndex(first_other)

    def _get_gc_codes(self) -> list[str]:
        checked = self._scope_group.checkedId()
        if checked == 0:
            return [self._selected_gc_code] if self._selected_gc_code else []
        elif checked == 1:
            return list(self._flagged_gc_codes)
        else:
            return list(self._all_gc_codes)

    def _start_move(self) -> None:
        from opensak.db.manager import get_db_manager

        gc_codes = self._get_gc_codes()
        if not gc_codes:
            QMessageBox.information(
                self,
                tr(self._title_key),
                tr("copy_caches_none_selected" if self._copy_only
                   else "move_caches_none_selected"),
            )
            return

        target_path = self._db_combo.currentData()
        manager = get_db_manager()

        if target_path == manager.active_path:
            QMessageBox.warning(
                self,
                tr(self._title_key),
                tr("move_caches_same_db"),
            )
            return

        reply = QMessageBox.question(
            self,
            tr(self._title_key),
            self._confirm_text(gc_codes, Path(target_path)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._move_btn.setEnabled(False)
        # #1265: Close becomes Cancel while the caches are transferred.
        self._close_btn.setText(tr("cancel"))
        self._progress.setVisible(True)

        source_path = manager.active_path
        if source_path is None:
            return

        settings = self._collect_settings()
        TransferProfile.save_last_used(settings)
        self._worker = _MoveWorker(
            gc_codes=gc_codes,
            source_db_path=source_path,
            target_db_path=Path(target_path),
            copy_only=self._copy_only,
            options=settings,
        )
        self._worker.finished.connect(self._on_finished)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _close_while_running(self) -> None:
        # #1265: Cancel, Escape and the window's close button stop the
        # transfer after the chunk in progress.
        if self._worker is not None:
            self._worker.cancel.set()
        self._close_btn.setEnabled(False)

    def _idle(self) -> None:
        self._progress.setVisible(False)
        self._move_btn.setEnabled(True)
        self._close_btn.setText(tr("close"))
        self._close_btn.setEnabled(True)

    def _on_finished(self, count: int) -> None:
        self._idle()
        done_key = "copy_caches_done" if self._copy_only else "move_caches_done"
        QMessageBox.information(
            self,
            tr(self._title_key),
            self._result_text(tr(done_key, count=count)),
        )
        if self._worker is not None and self._open_target.isChecked():
            self.open_target_path = self._worker.target_db_path
        else:
            self.caches_moved.emit()
        # Sent from run(), which returns right after it — wait for that, or
        # the guard (#1265) would refuse to close.
        if self._worker is not None:
            self._worker.wait()
        self.accept()

    def _on_cancelled(self, count: int) -> None:
        self._idle()
        key = "copy_caches_cancelled" if self._copy_only else "move_caches_cancelled"
        QMessageBox.information(self, tr(self._title_key),
                                self._result_text(tr(key, count=count)))
        if count:
            self.caches_moved.emit()

    def _on_error(self, message: str) -> None:
        self._idle()
        QMessageBox.critical(
            self,
            tr(self._title_key),
            tr("copy_caches_error" if self._copy_only else "move_caches_error",
               message=message),
        )

