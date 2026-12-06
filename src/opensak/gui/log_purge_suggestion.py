"""
src/opensak/gui/log_purge_suggestion.py — suggest a log cleanup when the
logs make a database large (#1310).

After a database is opened (at startup or when switching) and after an
import, the main window calls check(). It estimates in the background how
much of the file the logs take (log_purge.estimate_size(), a few thousand
logs sampled, so it stays fast on a file of gigabytes). When they take at
least half of a file of 200 MB or more (log_purge.should_suggest()), it asks
once whether to open Purge logs….

It asks at most once per database while OpenSAK runs. "Don't ask again for
this database" turns it off for good; that is stored in the database itself
(db_settings, log_purge.SUGGEST_OFF_KEY), so it travels with the file.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QCheckBox, QWidget

from opensak.db import db_settings, log_purge
from opensak.gui.dialogs.database_maintenance_dialog import MaintenanceWorker, Step
from opensak.gui.dialogs.storage_locations_dialog import format_size
from opensak.gui.icon import OpenSAKMessageBox as QMessageBox
from opensak.lang import tr

logger = logging.getLogger(__name__)


def _active_db() -> Any:
    from opensak.db.manager import get_db_manager

    return get_db_manager().active


def suggestion_off() -> bool:
    """True when the user turned the suggestion off for the active database."""
    return bool(db_settings.get_value(log_purge.SUGGEST_OFF_KEY, None, False))


class LogPurgeSuggester(QObject):
    """Checks the active database and asks; *window* is the main window
    (parent of the questions and the dialog; it has filtered_caches() and
    reloads the list after a purge)."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._asked: set[Path] = set()
        self._worker: Optional[MaintenanceWorker] = None

    def check(self) -> None:
        """Start the check for the active database, unless it was asked
        about already, is turned off, or a check is running."""
        db = _active_db()
        if db is None or Path(db.path) in self._asked:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        try:
            if suggestion_off():
                return
        except Exception:
            logger.warning("purge suggestion: setting not readable", exc_info=True)
            return
        path = Path(db.path)

        def job(_step: Step) -> log_purge.SizeEstimate:
            return log_purge.estimate_size(path)

        worker = MaintenanceWorker(job, self._window)
        worker.succeeded.connect(lambda estimate: self._checked(db, estimate))
        worker.failed.connect(lambda error: logger.info("purge suggestion: %s", error))
        self._worker = worker
        worker.start()

    def wait_idle(self, msecs: int = 30000) -> None:
        if self._worker is not None:
            self._worker.wait(msecs)

    def _checked(self, db: Any, estimate: log_purge.SizeEstimate) -> None:
        active = _active_db()
        if active is None or Path(active.path) != Path(db.path):
            return      # switched meanwhile: the new one gets its own check
        if not log_purge.should_suggest(estimate):
            return
        self._asked.add(Path(db.path))
        self.ask(db, estimate)

    def ask(self, db: Any, estimate: log_purge.SizeEstimate) -> None:
        box = QMessageBox(self._window)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("purge_suggest_title"))
        box.setText(tr("purge_suggest", name=db.name, size=format_size(estimate.log_bytes),
                       percent=f"{estimate.log_fraction * 100:.0f}",
                       file=format_size(estimate.file_bytes)))
        never = QCheckBox(tr("purge_suggest_never"))
        box.setCheckBox(never)
        open_button = box.addButton(tr("maint_btn_purge"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("update_later"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if never.isChecked():
            db_settings.set_value(log_purge.SUGGEST_OFF_KEY, None, True)
        if box.clickedButton() is open_button:
            self.open_dialog(db)

    def open_dialog(self, db: Any) -> None:
        from opensak.gui.dialogs.database_log_purge_dialog import (
            DatabaseLogPurgeDialog, filter_codes_for,
        )

        dlg = DatabaseLogPurgeDialog(db, self._window, filter_codes_for(db, self._window))
        refresh = getattr(self._window, "_refresh_cache_list", None)
        if callable(refresh):
            dlg.purged.connect(lambda: refresh())
        dlg.exec()
        dlg.wait_idle()
        dlg.deleteLater()
