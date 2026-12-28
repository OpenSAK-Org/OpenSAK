"""
src/opensak/gui/dialogs/database_log_purge_dialog.py — Purge logs… in the
Maintenance dialog (#1310): delete old logs of other cachers to make a
large database smaller (the rules are in db/log_purge.py).

1. The user picks the rule (keep the newest N logs per cache, or delete
   logs older than a day), what to keep as well, and the caches: the whole
   database, or the current filter when this is the active database.
2. Preview (read only, in the background): "Deletes X of Y logs in Z
   caches, about N MB". Changing an option asks for a new preview.
3. Delete logs…: after a confirmation, a backup set ("Make a backup
   first" is ticked, #952), the purge in one transaction, Optimize.
4. The space only goes back to the disk after a VACUUM: Compact is offered
   when it pays off, after a check of the free disk space.

Without a geocaching.com account in Settings the user's own logs can't be
recognised, so the dialog only explains that.

Works on the active database (its connections are released first, as for
Compact and Repair) and on any other database in the list. The work is in
run_preview(), run_purge() and run_compact(), which return plain results,
so they can be tested without threads.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from opensak.db import log_purge, maintenance
from opensak.db.ownership import account_configured
from opensak.gui.dialogs.database_maintenance_dialog import (
    CompactOutcome, MaintenanceWorker, Step, compact_lines,
)
from opensak.gui.dialogs.storage_locations_dialog import format_size
from opensak.gui.dialogs.widgets import clamp_dialog_height_to_screen
from opensak.gui.icon import OpenSAKMessageBox as QMessageBox
from opensak.lang import tr

logger = logging.getLogger(__name__)

# Defaults: the newest logs a Pocket Query brings, and one year.
DEFAULT_KEEP_NEWEST = 5
DEFAULT_YEARS = 1

# "Before my first find" choices (the combo's item data).
BEFORE_NONE = "none"
BEFORE_ALL = "all"
BEFORE_FOUND = "found"

# Scope choices.
SCOPE_ALL = "all"
SCOPE_FILTER = "filter"

# Provides the GC codes of the current filter.
FilterCodes = Callable[[], list[str]]


@dataclass
class PurgeOutcome:
    plan: log_purge.PurgePlan
    backup_path: Optional[Path] = None


# ── The work (worker thread) ──────────────────────────────────────────────────

def account() -> log_purge.Account:
    """The account in Settings, to recognise the user's own logs."""
    from opensak.gui.settings import get_settings

    settings = get_settings()
    return settings.gc_finder_id, settings.gc_username


def run_preview(db_path: Path, rules: log_purge.PurgeRules,
                codes: Optional[list[str]], step: Step) -> log_purge.PurgePlan:
    step(tr("purge_step_preview"))
    return log_purge.preview_file(db_path, rules, account(), codes)


def run_purge(db: Any, rules: log_purge.PurgeRules, codes: Optional[list[str]],
              backup: bool, step: Step) -> PurgeOutcome:
    """Back up *db* (when *backup*), purge, then Optimize. The caller has
    released the database's connections. A failed backup raises
    BackupError, and then nothing is deleted."""
    backup_path = None
    if backup:
        from opensak.backup.backupset import KIND_MANUAL, write_backup_set

        step(tr("maint_step_backup"))
        backup_path = write_backup_set([db], KIND_MANUAL).backup_set.path
    step(tr("purge_step_purge"))
    plan = log_purge.purge_file(db.path, rules, account(), codes)
    step(tr("maint_step_optimize", file=tr("maint_db_group")))
    maintenance.optimize_file(db.path)
    return PurgeOutcome(plan, backup_path)


def run_compact(db_path: Path, step: Step) -> maintenance.VacuumResult:
    """VACUUM after a purge (the user asked for it), then Optimize."""
    step(tr("maint_step_compact", file=tr("maint_db_group")))
    result = maintenance.vacuum_file(db_path, force=True)
    if result.ran:
        maintenance.optimize_file(db_path)
    return result


# ── Text ──────────────────────────────────────────────────────────────────────

def preview_text(plan: log_purge.PurgePlan) -> str:
    if not plan.delete_count:
        return tr("purge_preview_nothing", caches=f"{plan.caches:,}", logs=f"{plan.logs:,}")
    return tr("purge_preview", delete=f"{plan.delete_count:,}", logs=f"{plan.logs:,}",
              caches=f"{plan.affected_caches:,}", size=format_size(plan.bytes))


def purge_lines(outcome: PurgeOutcome) -> list[str]:
    lines = []
    if outcome.backup_path is not None:
        lines.append(tr("maint_backup_done", path=str(outcome.backup_path)))
    lines.append(tr("purge_done", count=f"{outcome.plan.delete_count:,}",
                    caches=f"{outcome.plan.affected_caches:,}"))
    return lines


def filter_codes_for(db: Any, widget: Optional[QWidget]) -> Optional[FilterCodes]:
    """The current filter's GC codes, when *db* is the active database and
    *widget* belongs to the main window (it has filtered_caches()); None
    otherwise."""
    from opensak.db.manager import get_db_manager

    active = get_db_manager().active
    if active is None or Path(active.path) != Path(db.path):
        return None
    while widget is not None:
        caches = getattr(widget, "filtered_caches", None)
        if callable(caches):
            return lambda: [c.gc_code for c in caches()]
        widget = widget.parentWidget()
    return None


# ── Dialog ────────────────────────────────────────────────────────────────────

class DatabaseLogPurgeDialog(QDialog):
    """Purge logs of the database *db* (an entry of the database list).
    *filter_codes*: the current filter's GC codes, offered as the scope
    (only for the active database)."""

    # Emitted after logs were deleted (the main window reloads the list).
    purged = Signal()

    def __init__(self, db: Any, parent: Optional[QWidget] = None,
                 filter_codes: Optional[FilterCodes] = None) -> None:
        super().__init__(parent)
        self._db = db
        self._worker: Optional[MaintenanceWorker] = None
        self._filter_codes: Optional[list[str]] = None
        if filter_codes is not None:
            try:
                self._filter_codes = filter_codes()
            except Exception:
                logger.warning("purge: the current filter could not be read", exc_info=True)
        self.preview_plan: Optional[log_purge.PurgePlan] = None
        self._has_account = account_configured(*account())
        self.setWindowTitle(tr("purge_title", name=db.name))
        self.setMinimumSize(620, 520)
        self._setup_ui()
        clamp_dialog_height_to_screen(self, parent)
        self._options_changed()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        intro = QLabel(tr("purge_intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._no_account = QLabel(tr("purge_no_account"))
        self._no_account.setWordWrap(True)
        self._no_account.setStyleSheet("color: #c62828;")
        self._no_account.setVisible(not self._has_account)
        layout.addWidget(self._no_account)

        delete_group = QGroupBox(tr("purge_group_delete"))
        grid = QGridLayout(delete_group)
        self._rb_newest = QRadioButton(tr("purge_keep_newest"))
        self._rb_newest.setChecked(True)
        self._newest = QSpinBox()
        self._newest.setRange(0, 9999)
        self._newest.setValue(DEFAULT_KEEP_NEWEST)
        self._rb_older = QRadioButton(tr("purge_older_than"))
        self._older = QDateEdit(QDate.currentDate().addYears(-DEFAULT_YEARS))
        self._older.setCalendarPopup(True)
        self._older.setDisplayFormat("yyyy-MM-dd")
        rule = QButtonGroup(self)
        rule.addButton(self._rb_newest)
        rule.addButton(self._rb_older)
        grid.addWidget(self._rb_newest, 0, 0)
        grid.addWidget(self._newest, 0, 1)
        grid.addWidget(QLabel(tr("purge_keep_newest_suffix")), 0, 2)
        grid.addWidget(self._rb_older, 1, 0)
        grid.addWidget(self._older, 1, 1)
        grid.setColumnStretch(3, 1)
        layout.addWidget(delete_group)

        keep_group = QGroupBox(tr("purge_group_keep"))
        keep = QVBoxLayout(keep_group)
        own = QCheckBox(tr("purge_keep_own"))
        own.setChecked(True)
        own.setEnabled(False)
        self._keep_coords = QCheckBox(tr("purge_keep_coords"))
        self._keep_owner = QCheckBox(tr("purge_keep_owner"))
        self._keep_owner.setChecked(True)
        for w in (own, self._keep_coords, self._keep_owner):
            keep.addWidget(w)
        before = QHBoxLayout()
        before_label = QLabel(tr("purge_before_find"))
        self._before = QComboBox()
        self._before.addItem(tr("purge_before_none"), BEFORE_NONE)
        self._before.addItem(tr("purge_before_all"), BEFORE_ALL)
        self._before.addItem(tr("purge_before_found"), BEFORE_FOUND)
        self._before_count = QSpinBox()
        self._before_count.setRange(1, 999)
        self._before_count.setValue(1)
        for widget in (before_label, self._before, self._before_count):
            widget.setToolTip(tr("purge_tip_before_find"))
            before.addWidget(widget)
        before.addStretch()
        keep.addLayout(before)
        layout.addWidget(keep_group)

        scope_row = QHBoxLayout()
        scope_row.addWidget(QLabel(tr("purge_scope")))
        self._scope = QComboBox()
        self._scope.addItem(tr("purge_scope_all"), SCOPE_ALL)
        if self._filter_codes is not None:
            self._scope.addItem(tr("purge_scope_filter", count=f"{len(self._filter_codes):,}"),
                                SCOPE_FILTER)
        self._scope.setEnabled(self._scope.count() > 1)
        scope_row.addWidget(self._scope)
        scope_row.addStretch()
        layout.addLayout(scope_row)

        self._summary = QLabel("")
        self._summary.setWordWrap(True)
        layout.addWidget(self._summary)

        row = QHBoxLayout()
        self._backup = QCheckBox(tr("maint_compact_backup"))
        self._backup.setChecked(True)
        self._btn_preview = QPushButton(tr("purge_btn_preview"))
        self._btn_preview.clicked.connect(self.preview)
        self._btn_purge = QPushButton(tr("purge_btn_purge"))
        self._btn_purge.setStyleSheet("QPushButton:enabled { color: #c62828; }")
        self._btn_purge.clicked.connect(self._purge)
        row.addWidget(self._backup)
        row.addStretch()
        row.addWidget(self._btn_preview)
        row.addWidget(self._btn_purge)
        layout.addLayout(row)

        busy_row = QHBoxLayout()
        self._busy = QProgressBar()
        self._busy.setRange(0, 0)
        self._busy.setMaximumWidth(160)
        self._busy.setVisible(False)
        self._step = QLabel("")
        busy_row.addWidget(self._busy)
        busy_row.addWidget(self._step, 1)
        layout.addLayout(busy_row)

        layout.addWidget(QLabel(f"<b>{tr('dist_result_group')}</b>"))
        self._results = QPlainTextEdit()
        self._results.setReadOnly(True)
        self._results.setMinimumHeight(70)
        layout.addWidget(self._results, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._options: list[QWidget] = [
            self._rb_newest, self._newest, self._rb_older, self._older, self._keep_coords,
            self._keep_owner, self._before, self._before_count, self._scope,
        ]
        for signal in (self._rb_newest.toggled, self._newest.valueChanged,
                       self._older.dateChanged, self._keep_coords.toggled,
                       self._keep_owner.toggled, self._before.currentIndexChanged,
                       self._before_count.valueChanged, self._scope.currentIndexChanged):
            signal.connect(self._options_changed)

    # ── Options ───────────────────────────────────────────────────────────────

    def rules(self) -> log_purge.PurgeRules:
        before = self._before.currentData()
        newest = self._rb_newest.isChecked()
        day = self._older.date()
        return log_purge.PurgeRules(
            keep_newest=self._newest.value() if newest else None,
            older_than=None if newest else date(day.year(), day.month(), day.day()),
            keep_coords=self._keep_coords.isChecked(),
            keep_owner=self._keep_owner.isChecked(),
            before_find_all=before == BEFORE_ALL,
            before_find_found=self._before_count.value() if before == BEFORE_FOUND else 0,
        )

    def scope_codes(self) -> Optional[list[str]]:
        """The caches to purge: the filter's GC codes, or None for all."""
        return self._filter_codes if self._scope.currentData() == SCOPE_FILTER else None

    def _options_changed(self, *_args: Any) -> None:
        self.preview_plan = None
        self._summary.setText(tr("purge_preview_hint") if self._has_account else "")
        self._set_busy(self.is_running())

    # ── Preview ───────────────────────────────────────────────────────────────

    def preview(self) -> None:
        if not self._has_account or self.is_running():
            return
        rules, codes = self.rules(), self.scope_codes()
        self._run(lambda step: run_preview(self._db.path, rules, codes, step),
                  self._show_preview)

    def _show_preview(self, plan: log_purge.PurgePlan) -> None:
        self.preview_plan = plan
        self._summary.setText(f"<b>{preview_text(plan)}</b>")
        self._set_busy(False)

    # ── Purge ─────────────────────────────────────────────────────────────────

    def _purge(self) -> None:
        plan = self.preview_plan
        if plan is None or not plan.delete_count or self.is_running():
            return
        reply = QMessageBox.warning(
            self, tr("purge_confirm_title"),
            tr("purge_confirm", delete=f"{plan.delete_count:,}",
               caches=f"{plan.affected_caches:,}"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.purge_now()

    def purge_now(self) -> None:
        """Purge with the current options, without asking (tests)."""
        rules, codes, backup = self.rules(), self.scope_codes(), self._backup.isChecked()
        from opensak.db.database import release_connections

        release_connections(self._db.path)
        self._run(lambda step: run_purge(self._db, rules, codes, backup, step),
                  self._on_purged, failed=self._on_purge_failed)

    def _on_purged(self, outcome: PurgeOutcome) -> None:
        if outcome.backup_path is not None:
            try:
                from opensak.backup.exit_state import record_backup_state
                record_backup_state([self._db])
            except Exception:
                logger.warning("purge: could not record the backup state", exc_info=True)
        self.preview_plan = None
        self._set_busy(False)
        self._append(purge_lines(outcome))
        self._summary.setText("")
        if outcome.plan.delete_count:
            self.purged.emit()
            self.wait_idle()
            self._offer_compact()

    def _on_purge_failed(self, error: str) -> None:
        self._set_busy(False)
        self._append([tr("purge_failed", error=error)])

    # ── Compact ───────────────────────────────────────────────────────────────

    def _offer_compact(self) -> None:
        try:
            stats = maintenance.file_info(self._db.path).stats
        except Exception:
            logger.warning("purge: no file info for the compact offer", exc_info=True)
            return
        if not maintenance.is_worthwhile(stats, maintenance.MANUAL_MIN_RECLAIM_BYTES,
                                         maintenance.MANUAL_MIN_RECLAIM_FRACTION):
            return
        space = maintenance.check_free_space(self._db.path, stats)
        if not space.ok:
            folder, needed, free_disk = space.shortages[0]
            QMessageBox.warning(self, tr("maint_compact_confirm_title"), tr(
                "maint_compact_no_space", file=tr("maint_db_group"), needed=format_size(needed),
                folder=str(folder), free=format_size(free_disk)))
            return
        reply = QMessageBox.question(
            self, tr("maint_compact_confirm_title"),
            tr("purge_compact_offer", free=format_size(stats.free_bytes),
               needed=format_size(space.needed)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.compact_now()

    def compact_now(self) -> None:
        from opensak.db.database import release_connections

        release_connections(self._db.path)
        self._run(lambda step: run_compact(self._db.path, step), self._on_compacted)

    def _on_compacted(self, result: maintenance.VacuumResult) -> None:
        self._set_busy(False)
        self._append(compact_lines(CompactOutcome(results=[result])))

    # ── Running jobs ──────────────────────────────────────────────────────────

    def is_running(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _run(self, job: Callable[[Step], object], done: Callable[[Any], None],
             failed: Optional[Callable[[str], None]] = None) -> None:
        if self.is_running():
            return
        self._set_busy(True)
        worker = MaintenanceWorker(job, self)
        worker.step.connect(self._step.setText)
        worker.succeeded.connect(done)
        worker.failed.connect(failed or self._on_failed)
        self._worker = worker
        worker.start()

    def _on_failed(self, error: str) -> None:
        self._set_busy(False)
        self._append([tr("maint_failed", file=self._db.name, error=error)])

    def _set_busy(self, busy: bool) -> None:
        self._busy.setVisible(busy)
        if not busy:
            self._step.setText("")
        for w in self._options:
            w.setEnabled(not busy and self._has_account)
        self._backup.setEnabled(not busy and self._has_account)
        if not busy and self._has_account:
            self._newest.setEnabled(self._rb_newest.isChecked())
            self._older.setEnabled(self._rb_older.isChecked())
            self._before_count.setEnabled(self._before.currentData() == BEFORE_FOUND)
            self._scope.setEnabled(self._scope.count() > 1)
        self._update_buttons(busy)

    def _update_buttons(self, busy: Optional[bool] = None) -> None:
        if busy is None:
            busy = self.is_running()
        self._btn_preview.setEnabled(not busy and self._has_account)
        self._btn_purge.setEnabled(not busy and self.preview_plan is not None
                                   and self.preview_plan.delete_count > 0)

    def _append(self, lines: list[str]) -> None:
        if not lines:
            return
        stamp = time.strftime("%H:%M:%S")
        self._results.appendPlainText("\n".join(f"{stamp}  {line}" for line in lines))

    def reject(self) -> None:
        # A running purge or VACUUM can't be interrupted safely.
        if self.is_running():
            return
        super().reject()

    def wait_idle(self, msecs: int = 60000) -> None:
        """Block until the running step is done (for tests and closing)."""
        if self._worker is not None:
            self._worker.wait(msecs)
