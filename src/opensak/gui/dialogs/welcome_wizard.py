"""
src/opensak/gui/dialogs/welcome_wizard.py — Velkomst-wizard til første opstart.

Issue #210: Bruger vælger installations-mappe og database-mappe ved første opstart.
Issue #358: Kan også genåbnes manuelt fra Settings → Advanced.
Issue #986: Backup-mappe som eget trin.
Issue #985: Tilbyder at tilføje databaser der allerede ligger i den valgte
databasemappe.

6 trin:
  1. Velkomst + sprog-valg
  2. Installationsmappe (settings + logs)
  3. Databasemappe
  4. Backup-mappe
  5. GC profil (brugernavn + hjemkoordinat)
  6. Færdig
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QStackedWidget,
    QVBoxLayout, QWidget, QComboBox,
)

from opensak.gui.icon import OpenSAKMessageBox as QMessageBox
from opensak.lang import tr, AVAILABLE_LANGUAGES, current_language
from opensak.gui.dialogs.widgets import DirRow as _DirRow
from opensak.gui.dialogs.widgets import clamp_dialog_height_to_screen
from opensak.gui.widgets.current_location import CurrentLocationButton

logger = logging.getLogger(__name__)


# ── Individuelle trin ─────────────────────────────────────────────────────────

def _make_header(title: str, subtitle: str = "") -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 8)
    lbl = QLabel(title)
    font = QFont()
    font.setPointSize(13)
    font.setBold(True)
    lbl.setFont(font)
    lay.addWidget(lbl)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setWordWrap(True)
        sub.setStyleSheet("color: palette(mid);")
        lay.addWidget(sub)
    return w


def _page_welcome() -> tuple[QWidget, QComboBox]:
    """Trin 1: Velkomst + sprog-valg."""
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addWidget(_make_header(
        tr("setup_welcome_title"),
        tr("wizard_welcome_subtitle"),
    ))

    lay.addSpacing(12)
    lay.addWidget(QLabel(tr("wizard_language_label")))

    lang_combo = QComboBox()
    for code, name in AVAILABLE_LANGUAGES.items():
        lang_combo.addItem(name, code)
    # Vælg nuværende sprog
    cur = current_language()
    for i in range(lang_combo.count()):
        if lang_combo.itemData(i) == cur:
            lang_combo.setCurrentIndex(i)
            break
    lay.addWidget(lang_combo)
    lay.addStretch()
    return page, lang_combo


def _page_install_dir(default: Path) -> tuple[QWidget, _DirRow]:
    """Trin 2: Vælg installationsmappe (settings + logs)."""
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addWidget(_make_header(
        tr("wizard_install_dir_title"),
        tr("wizard_install_dir_subtitle"),
    ))
    lay.addSpacing(8)
    row = _DirRow(default)
    lay.addWidget(row)
    note = QLabel(tr("wizard_install_dir_note"))
    note.setWordWrap(True)
    note.setStyleSheet("color: palette(mid); font-size: 11px;")
    lay.addWidget(note)
    lay.addStretch()
    return page, row


def _page_db_dir(default: Path) -> tuple[QWidget, _DirRow]:
    """Trin 3: Vælg databasemappe."""
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addWidget(_make_header(
        tr("wizard_db_dir_title"),
        tr("wizard_db_dir_subtitle"),
    ))
    lay.addSpacing(8)
    row = _DirRow(default)
    lay.addWidget(row)
    note = QLabel(tr("wizard_db_dir_note"))
    note.setWordWrap(True)
    note.setStyleSheet("color: palette(mid); font-size: 11px;")
    lay.addWidget(note)
    lay.addStretch()
    return page, row


def _page_backup_dir(default: Path) -> tuple[QWidget, _DirRow]:
    """Trin 4: Vælg backup-mappe (#986)."""
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addWidget(_make_header(
        tr("wizard_backup_dir_title"),
        tr("wizard_backup_dir_subtitle"),
    ))
    lay.addSpacing(8)
    row = _DirRow(default)
    lay.addWidget(row)
    note = QLabel(tr("backup_folder_tip"))
    note.setWordWrap(True)
    note.setStyleSheet("color: palette(mid); font-size: 11px;")
    lay.addWidget(note)
    lay.addStretch()
    return page, row


def _page_gc_profile() -> tuple[QWidget, QLineEdit, QLineEdit]:
    """Trin 5: GC brugernavn + hjemkoordinat."""
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addWidget(_make_header(
        tr("wizard_gc_title"),
        tr("wizard_gc_subtitle"),
    ))
    lay.addSpacing(8)

    lay.addWidget(QLabel(tr("wizard_gc_username_label")))
    username_edit = QLineEdit()
    username_edit.setPlaceholderText(tr("wizard_gc_username_placeholder"))
    lay.addWidget(username_edit)

    lay.addSpacing(8)
    lay.addWidget(QLabel(tr("wizard_gc_home_label")))
    home_edit = QLineEdit()
    home_edit.setPlaceholderText("N55 47.123 E012 25.456")  # i18n: ignore — coordinate example
    lay.addWidget(home_edit)
    lay.addWidget(CurrentLocationButton(home_edit))

    hint = QLabel(tr("wizard_gc_skip_hint"))
    hint.setWordWrap(True)
    hint.setStyleSheet("color: palette(mid); font-size: 11px;")
    lay.addWidget(hint)
    lay.addStretch()
    return page, username_edit, home_edit


def _page_done() -> QWidget:
    """Trin 6: Færdig."""
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.addStretch()
    lay.addWidget(_make_header(
        tr("wizard_done_title"),
        tr("wizard_done_subtitle"),
    ))
    lay.addStretch()
    return page


# ── Hoved-wizard dialog ───────────────────────────────────────────────────────

class WelcomeWizard(QDialog):
    """
    Velkomst-wizard der vises ved første opstart (issue #210).

    Returnerer via exec() — brug result() til at tjekke om brugeren
    gennemførte (QDialog.DialogCode.Accepted) eller annullerede.

    Efter Accepted er install_dir, db_dir, gc_username og gc_home_location
    gemt i settings_store / AppSettings.

    Issue #1288: with *first_run* (the wizard shown at startup) Cancel, the
    window's close button and Esc ask, then quit OpenSAK without saving, so
    the wizard shows again next time; "Use default folders" saves the
    defaults and continues (Accepted). Run again from Settings, Cancel just
    closes and "Use default folders" isn't shown.
    """

    def __init__(self, parent=None, *, first_run: bool = False):
        super().__init__(parent)
        self._first_run = first_run
        self.setWindowTitle(tr("wizard_window_title"))
        self.setMinimumSize(520, 430)
        # Issue #811: defensive cap, consistent with the other dialogs
        # audited for the same certification finding. Each page here is
        # short (1-2 fields), so this is low-risk in practice — no
        # QScrollArea added since there's nothing substantial to scroll.
        clamp_dialog_height_to_screen(self, parent)
        self.setWindowFlags(
            self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint
        )

        from opensak.settings_store import get_install_dir, get_db_dir
        self._default_install = get_install_dir()
        # Issue #358: brug den faktiske nuværende databasemappe som default —
        # ikke installationsmappen. De er kun ens ved selve første opstart
        # (get_db_dir() falder netop tilbage til get_install_dir() i det
        # tilfælde), men ved genkørsel af wizarden skal det IKKE foreslå at
        # flytte en allerede valgt databasemappe tilbage til install-mappen.
        self._default_db = get_db_dir()
        # Issue #986: the folder in use now — the default when none is set,
        # the chosen one when the wizard is run again from Settings.
        from opensak.backup.backupset import get_backup_dir
        self._default_backup = get_backup_dir()

        # Issue #985: databases found in the chosen database folder that the
        # user chose to add, and the folder they were found in — so going
        # Back and Next again without changing the folder doesn't ask twice.
        self._dbs_to_add: list[Path] = []
        self._scanned_db_dir: Path | None = None

        self._setup_ui()
        self._update_buttons()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 16)

        # Trin-indikator
        self._step_lbl = QLabel()
        self._step_lbl.setStyleSheet("color: palette(mid); font-size: 11px;")
        root.addWidget(self._step_lbl)

        # Stak af sider
        self._stack = QStackedWidget()
        root.addWidget(self._stack, 1)

        # Byg alle sider
        p1, self._lang_combo = _page_welcome()
        p2, self._install_row = _page_install_dir(self._default_install)
        p3, self._db_row = _page_db_dir(self._default_db)
        p_backup, self._backup_row = _page_backup_dir(self._default_backup)
        p5, self._username_edit, self._home_edit = _page_gc_profile()
        p6 = _page_done()

        for p in (p1, p2, p3, p_backup, p5, p6):
            self._stack.addWidget(p)
        self._db_page_index = self._stack.indexOf(p3)
        self._backup_page_index = self._stack.indexOf(p_backup)

        # Knapper
        btn_lay = QHBoxLayout()
        self._back_btn = QPushButton(tr("wizard_back"))
        self._next_btn = QPushButton(tr("wizard_next"))
        self._next_btn.setDefault(True)
        # Issue #1288: a real Cancel. "Skip setup" used to be the only way
        # out, but it saved the defaults and marked the wizard as done.
        self._cancel_btn = QPushButton(tr("wizard_cancel"))
        self._skip_btn = QPushButton(tr("wizard_skip"))
        self._skip_btn.setFlat(True)
        self._skip_btn.setToolTip(
            tr("wizard_skip_tooltip", button=tr("settings_run_wizard_button"))
        )
        self._skip_btn.setVisible(self._first_run)

        btn_lay.addWidget(self._cancel_btn)
        btn_lay.addWidget(self._skip_btn)
        btn_lay.addStretch()
        btn_lay.addWidget(self._back_btn)
        btn_lay.addWidget(self._next_btn)
        root.addLayout(btn_lay)

        self._back_btn.clicked.connect(self._go_back)
        self._next_btn.clicked.connect(self._go_next)
        self._cancel_btn.clicked.connect(self.reject)
        self._skip_btn.clicked.connect(self._skip)

        # Sprog-skift trigger genindlæsning af UI-tekster
        self._lang_combo.currentIndexChanged.connect(self._on_lang_changed)

    @property
    def _current(self) -> int:
        return self._stack.currentIndex()

    @property
    def _total(self) -> int:
        return self._stack.count()

    def _update_buttons(self):
        i = self._current
        last = self._total - 1
        self._back_btn.setEnabled(i > 0)
        if i == last:
            self._next_btn.setText(tr("wizard_finish"))
        else:
            self._next_btn.setText(tr("wizard_next"))
        self._step_lbl.setText(
            tr("wizard_step_of", current=i + 1, total=self._total)
        )

    def _on_lang_changed(self):
        """Gem sproget og genindlæs applikationssproget øjeblikkeligt."""
        code = self._lang_combo.currentData()
        from opensak.config import set_language
        from opensak.lang import load_language
        set_language(code)
        load_language(code)

    def _go_back(self):
        if self._current > 0:
            self._stack.setCurrentIndex(self._current - 1)
            self._update_buttons()

    def _go_next(self):
        if self._current == self._db_page_index:
            self._offer_found_databases()
        if self._current == self._backup_page_index and not self._check_backup_dir():
            return
        if self._current == self._total - 1:
            self._finish()
        else:
            self._stack.setCurrentIndex(self._current + 1)
            self._update_buttons()

    def _skip(self):
        """Use default folders: save the defaults and continue (#1288)."""
        self._save_all(use_defaults=True)
        self.accept()

    def reject(self) -> None:
        """
        Cancel, the window's close button and Esc all end here (#1288). On
        first run that quits OpenSAK, so ask first; nothing is saved and the
        wizard shows again next time.
        """
        if self._first_run and not self._confirm_quit():
            return
        super().reject()

    def _confirm_quit(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("wizard_quit_title"))
        box.setText(tr("wizard_quit_msg"))
        quit_btn = box.addButton(tr("crash_dialog_quit"), QMessageBox.ButtonRole.DestructiveRole)
        stay_btn = box.addButton(tr("wizard_continue_setup"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(stay_btn)
        box.setEscapeButton(stay_btn)
        box.exec()
        return box.clickedButton() is quit_btn

    def _finish(self):
        """Gem alle valg og luk wizard."""
        # Issue #986: the install or database folder may have been changed
        # after the backup page was passed, so check again before saving.
        if not self._check_backup_dir():
            self._stack.setCurrentIndex(self._backup_page_index)
            self._update_buttons()
            return
        self._save_all(use_defaults=False)
        self.accept()

    def _offer_found_databases(self) -> None:
        """
        Issue #985: if the chosen database folder already holds OpenSAK
        databases that aren't in the list (a reinstall, a new machine), offer
        to add them. Only asked again when the folder has changed.
        """
        folder = self._db_row.path
        if folder == self._scanned_db_dir:
            return
        self._scanned_db_dir = folder
        self._dbs_to_add = []

        from opensak.db.discover import find_unregistered_databases
        from opensak.gui.dialogs.found_databases_dialog import ask_which_to_add
        found = find_unregistered_databases(folder, self._registered_db_paths(folder))
        if found:
            self._dbs_to_add = ask_which_to_add(found, folder, self)

    @staticmethod
    def _registered_db_paths(folder: Path) -> list[Path]:
        """
        Paths already in the database list, read from opensak.json rather
        than the DatabaseManager: creating the manager before databases.dir
        is saved would put the Default database in the wrong folder (#973).

        With no list yet (a fresh install), <folder>/Default.db is counted as
        registered too: the manager picks it up as the Default database by
        itself, so offering it would only confuse.
        """
        from opensak.settings_store import get_store
        entries = get_store().get("databases.list") or []
        paths = [
            Path(e["path"]) for e in entries
            if isinstance(e, dict) and e.get("path")
        ]
        if not paths:
            paths.append(folder / "Default.db")
        return paths

    def _add_found_databases(self, db_dir: Path) -> None:
        """Issue #985: add the databases chosen in _offer_found_databases()."""
        chosen = [p for p in self._dbs_to_add if p.parent == db_dir]
        if not chosen:
            return
        from opensak.db.manager import get_db_manager
        manager = get_db_manager()
        for path in chosen:
            try:
                manager.open_database(path)
            except Exception as exc:  # noqa: BLE001 — one bad file must not stop the rest
                logger.warning("wizard: could not add %s: %s", path, exc)

    def _check_backup_dir(self) -> bool:
        """
        Issue #986: check the backup folder against the install and database
        folders chosen on the earlier pages (not saved yet). Return False if
        it can't be used; #1032: a folder inside them is allowed after a
        confirmation.
        """
        from opensak.gui.dialogs.backup_folder_check import confirm_backup_folder
        return confirm_backup_folder(
            self,
            self._backup_row.path,
            title=tr("wizard_backup_dir_title"),
            install_dir=self._install_row.path,
            db_dir=self._db_row.path,
        )

    def _save_all(self, use_defaults: bool = False):
        from opensak.settings_store import (
            set_install_dir, get_store, reset_store,
            get_install_dir, get_db_dir,
        )
        from opensak.gui.settings import get_settings

        # Issue #562: den faktiske (nuværende) install/db-mappe FØR vi
        # skifter — bruges til at afgøre om der reelt er noget at flytte.
        # self._default_install/_default_db kan ikke bruges her, da de kun
        # afspejler værdien ved wizardens åbning, ikke nødvendigvis den
        # aktuelle disk-sandhed.
        old_install_dir = get_install_dir()
        old_db_dir = get_db_dir()

        # Installationsmappe
        install_dir = (
            self._default_install if use_defaults
            else self._install_row.path
        )
        # Databasemappe
        db_dir = (
            self._default_db if use_defaults
            else self._db_row.path
        )

        # Opret mapper
        install_dir.mkdir(parents=True, exist_ok=True)
        db_dir.mkdir(parents=True, exist_ok=True)

        # Issue #562: hvis installationsmappen ændres (typisk ved genkørsel
        # af wizarden fra Settings → Advanced), skal opensak.json — som
        # indeholder ALLE settings, inkl. listen over kendte databaser —
        # flyttes MED. Ellers loader den nye SettingsStore nedenfor fra en
        # tom/ikke-eksisterende fil på den nye sti, og hele opsætningen
        # (inkl. databases.list) ser ud til at "forsvinde", selvom den
        # gamle opensak.json stadig ligger uberørt i den gamle mappe.
        if install_dir != old_install_dir:
            # Issue #908: beregnes FØR opensak.json flyttes, mens den gamle
            # store (med databases.list) stadig er den aktive.
            db_entries_to_keep = self._database_entries_to_keep(
                old_install_dir, old_db_dir
            )
            old_settings_existed = (old_install_dir / "opensak.json").exists()
            moved = self._move_settings_file(old_install_dir, install_dir)
            if old_settings_existed and not moved:
                QMessageBox.warning(
                    self,
                    tr("wizard_settings_file_exists_title"),
                    tr("wizard_settings_file_exists_msg", path=str(install_dir)),
                )
            # Issue #562 follow-up: den gamle installationsmappe kan have
            # mere brugerskabt indhold end bare opensak.json — bl.a.
            # icons/-mappen (#519, brugerdefinerede ikoner) og
            # gc_token.json (Geocaching.com OAuth-token). At navngive kun
            # kendte filnavne enkeltvis ramte ikke icons/, så mappen kunne
            # aldrig blive helt tom og dermed aldrig fjernet. Flyt i stedet
            # ALT tilbageværende (filer og undermapper) generisk.
            self._move_remaining_install_dir_contents(
                old_install_dir, install_dir, keep=db_entries_to_keep
            )
            self._cleanup_old_dir(old_install_dir)

        # Gem installationsmappe i bootstrap.json
        set_install_dir(install_dir)

        # Gem databasemappe i store
        reset_store()  # nulstil så den finder den (evt. flyttede) opensak.json
        store = get_store()

        # Issue #562: hvis databasemappen ændres, tilbyd at flytte de
        # fysiske .db-filer (+ -shm/-wal sidecars) med til den nye mappe —
        # samme mønster og tekster som Settings → Advanced's direkte
        # database-mappe-felt bruger. Springes over ved "Skip wizard"
        # (use_defaults), da der her ikke er foretaget noget aktivt valg.
        if db_dir != old_db_dir and not use_defaults:
            self._offer_move_databases(old_db_dir, db_dir)

        store.set("databases.dir", str(db_dir))
        store.set("_wizard_completed", True)

        # Issue #985: only now that databases.dir is saved may the manager be
        # created (#973). Skip never adds anything — no active choice made.
        if not use_defaults:
            self._add_found_databases(db_dir)

        # Issue #986: store the backup folder only when the user went through
        # the wizard. Skip leaves backup.dir unset, so the default applies.
        # The folder itself is created on first use, not here.
        if not use_defaults:
            from opensak.backup.backupset import BackupError, set_backup_dir
            try:
                set_backup_dir(self._backup_row.path)
            except BackupError as exc:  # already checked in _finish()
                logger.warning("wizard: backup folder not saved: %s", exc)

        # #562 follow-up: hvis databasemappen lå som en undermappe af den
        # gamle installationsmappe (fx "…/myOpenSAK" + "…/myOpenSAK/Data"),
        # var installationsmappen stadig ikke-tom da den blev forsøgt ryddet
        # op ovenfor — Data-undermappen var der jo endnu. Prøv én gang til
        # nu hvor databasemappen er flyttet/ryddet, i tilfælde af at
        # installationsmappen er blevet tom i mellemtiden.
        if install_dir != old_install_dir:
            self._cleanup_old_dir(old_install_dir)

        # GC profil
        if not use_defaults:
            s = get_settings()
            username = self._username_edit.text().strip()
            if username:
                old_account = (s.gc_finder_id, s.gc_username)
                s.gc_username = username
                # #1140: a new account changes which caches are the user's own.
                # That rewrites every registered database, so show it's working.
                from opensak.db.ownership import account_changed, account_change_needs_recalc
                if account_change_needs_recalc(*old_account):
                    from opensak.gui.dialogs.widgets import busy_box
                    with busy_box(self, tr("updating_own_caches"),
                                  self.windowTitle()):
                        account_changed(*old_account)
            home = self._home_edit.text().strip()
            if home:
                from opensak.coords import parse_coords
                if parse_coords(home) is not None:
                    s.gc_home_location = home

    @staticmethod
    def _cleanup_old_dir(folder: Path, extra_files: tuple = ()) -> None:
        """
        Best-effort oprydning af en mappe der ikke længere skal bruges.

        Issue #562 follow-up: "Flyt og slet" (databaser) og skift af
        installationsmappe efterlod tidligere den gamle mappe liggende
        (evt. med tomme undermapper, fx et separat "Data"-niveau) selvom
        alt indhold reelt var flyttet/slettet. Sletter de navngivne
        "kendte" ekstra-filer (fx en tilbageværende log-fil, der alligevel
        nulstilles ved næste opstart) og fjerner derefter selve mappen —
        men KUN hvis den er reelt tom bagefter. Rører aldrig andre/ukendte
        filer, og går aldrig længere op i mappetræet end den givne mappe
        selv, for ikke ved et uheld at fjerne overordnede mapper brugeren
        ikke bad om at få ryddet.

        Fejler stille i alle tilfælde (fil i brug, mappe ikke tom, mappen
        findes ikke længere, osv.) — ikke kritisk, brugeren kan altid rydde
        manuelt, og en delvist gennemført flytning må ikke fremstå som en
        fejl i selve flytningen.
        """
        for name in extra_files:
            f = folder / name
            try:
                if f.exists():
                    f.unlink()
            except OSError:
                pass
        try:
            if folder.exists() and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass

    @staticmethod
    def _database_entries_to_keep(old_install_dir: Path, old_db_dir: Path) -> set[Path]:
        """
        Find de elementer i den gamle installationsmappe, der hører til
        databaserne og derfor IKKE må flyttes af den generiske flytning.

        Issue #908: _move_remaining_install_dir_contents() flyttede ALT —
        også .db-filerne (eller en indlejret databasemappe som "…/Data"),
        når databasemappen lå i installationsmappen. databases.dir,
        databases.list og databases.active pegede derefter stadig på den
        gamle placering, så databaserne "forsvandt" fra OpenSAK. Databaser
        flyttes i stedet udelukkende af _offer_move_databases() /
        move_databases_to(), som opdaterer stierne korrekt og spørger
        brugeren først.

        Returnerer resolvede stier på ØVERSTE niveau under old_install_dir:
          - databasemappen selv (eller dens øverste forfader), hvis den er
            en undermappe af installationsmappen,
          - registrerede databasefiler (+ -shm/-wal) direkte i mappen, og
            øverste undermappe for registrerede databaser dybere nede,
          - alle *.db(-shm/-wal)-filer, hvis databasemappen ER
            installationsmappen (standard-layoutet) — også uregistrerede.
        Companion databases (#1034, *.companion.db3 with their -shm/-wal)
        count as part of their database in both cases.
        """
        from opensak.db import companion
        from opensak.settings_store import get_store

        keep: set[Path] = set()
        try:
            root = old_install_dir.resolve()
            db_dir = old_db_dir.resolve()
        except OSError:
            return keep

        def _top_level(path: Path) -> Path | None:
            if path == root or not path.is_relative_to(root):
                return None
            return root / path.relative_to(root).parts[0]

        top = _top_level(db_dir)
        if top is not None:
            keep.add(top)

        for entry in get_store().get("databases.list", []) or []:
            raw = entry.get("path") if isinstance(entry, dict) else None
            if not raw:
                continue
            try:
                db_path = Path(raw).resolve()
            except OSError:
                continue
            if db_path.parent == root:
                # #1034: the companion database moves with its database.
                companion_file = companion.companion_path(db_path)
                for base in (db_path, companion_file):
                    for suffix in ("", "-shm", "-wal"):
                        keep.add(base.with_name(base.name + suffix))
            else:
                top = _top_level(db_path)
                if top is not None:
                    keep.add(top)

        if db_dir == root:
            try:
                for f in root.iterdir():
                    if f.is_file() and f.name.endswith((
                        ".db", ".db-shm", ".db-wal",
                        companion.SUFFIX, companion.SUFFIX + "-shm", companion.SUFFIX + "-wal",
                    )):
                        keep.add(f.resolve())
            except OSError:
                pass

        return keep

    @staticmethod
    def _move_remaining_install_dir_contents(
        old_install_dir: Path,
        new_install_dir: Path,
        keep: set[Path] | frozenset[Path] = frozenset(),
    ) -> None:
        """
        Flyt alt tilbageværende indhold i den gamle installationsmappe til
        den nye — fx den brugerdefinerede icons/-mappe (#519), gc_token.json
        (Geocaching.com OAuth-token), og alt andet der måtte dukke op her i
        fremtiden. opensak.json er allerede håndteret separat på dette
        tidspunkt (_move_settings_file, med sin egen synlige advarsel ved
        kollision) og findes derfor ikke længere i den gamle mappe.

        Issue #562 follow-up: at navngive kun specifikke kendte filer (først
        kun opensak.json, siden også gc_token.json) ramte ikke icons/-mappen
        — den blev hverken flyttet eller ryddet væk, og den gamle mappe
        kunne derfor aldrig blive helt tom og dermed aldrig fjernes, uanset
        hvor meget andet der blev ryddet op.

        Sletter først log-filerne — de skal IKKE flyttes, kun væk: de
        nulstilles alligevel ved næste opstart (se logger.py), så en flyttet
        log ville bare være en forældet engangs-snapshot på den nye
        placering.

        Flytter derefter alt resterende (filer OG undermapper som helhed) —
        men rører aldrig noget der allerede findes med samme navn på
        destinationen, for ikke at overskrive noget der kan være bevidst
        (fx hvis den nye mappe allerede har sin egen icons/-mappe).

        Springer over alt i `keep` (databaser, se
        _database_entries_to_keep(), issue #908) og bootstrap.json.

        Best-effort: enkelte filer/mapper der ikke kan flyttes (i brug,
        navnekollision) springes stille over — resten flyttes stadig, og
        den efterfølgende _cleanup_old_dir()-oprydning fjerner kun selve
        mappen hvis den reelt endte helt tom.
        """
        for name in ("opensak.log", "opensak.log.1", "opensak.log.previous"):
            f = old_install_dir / name
            try:
                if f.exists():
                    f.unlink()
            except OSError:
                pass

        try:
            entries = list(old_install_dir.iterdir())
        except OSError:
            return

        # Issue #908: bootstrap.json må aldrig flyttes — på Windows
        # (ikke-MSIX) og macOS ligger den i SAMME mappe som standard-
        # installationsmappen, og set_install_dir() skriver den altid på
        # sin faste plads bagefter; en flyttet kopi ville blot ligge
        # ubrugt i den nye mappe.
        from opensak.settings_store import _bootstrap_path
        try:
            skip = {p.resolve() for p in keep} | {_bootstrap_path().resolve()}
        except OSError:
            skip = set(keep)

        for entry in entries:
            try:
                if entry.resolve() in skip:
                    continue
            except OSError:
                continue
            target = new_install_dir / entry.name
            if target.exists():
                continue  # kollision — rør det ikke, behold begge som de er
            try:
                shutil.move(str(entry), str(target))
            except OSError:
                logger.warning(
                    "Wizard: failed to move %s from %s to %s",
                    entry.name, old_install_dir, new_install_dir, exc_info=True,
                )

    @staticmethod
    def _move_settings_file(old_install_dir: Path, new_install_dir: Path) -> bool:
        """
        Flyt opensak.json fra den gamle til den nye installationsmappe.

        Issue #562: uden dette starter brugeren forfra med tomme/default
        settings hver gang installationsmappen ændres via wizarden — den
        gamle opensak.json (settings, databases.list, kolonneopsætning,
        filtre, osv.) blev aldrig rørt, kun bootstrap.json's pointer.

        Best-effort: hvis flytningen fejler (fx filen er i brug, eller
        målet allerede har en opensak.json), fortsætter wizarden alligevel
        i stedet for at crashe — brugeren ender i så fald med en frisk
        settings-fil på den nye placering, som var den tidligere (fejlende)
        opførsel, ikke værre.

        Returnerer True hvis filen blev flyttet, False ellers (intet at
        flytte, eller sprunget over pga. kollision/fejl) — så kaldestedet
        kan advare brugeren synligt i stedet for kun at logge stille, hvis
        den valgte mappe allerede indeholder en settings-fil (#562
        follow-up: gentagne test-runder med genbrugte mapper gav ellers
        ingen synlig indikation af hvorfor intet blev flyttet).
        """
        old_settings = old_install_dir / "opensak.json"
        new_settings = new_install_dir / "opensak.json"

        if not old_settings.exists():
            return False  # intet at flytte (fx allerførste opstart)
        if new_settings.exists():
            # Målet har allerede en settings-fil (fx brugeren peger tilbage
            # på en mappe der før har været install-mappe) — rør den ikke,
            # for ikke at overskrive noget der kan være bevidst.
            logger.warning(
                "Wizard: opensak.json already exists at %s — not overwriting "
                "with the one from %s", new_settings, old_settings,
            )
            return False

        try:
            shutil.move(str(old_settings), str(new_settings))
            return True
        except OSError:
            logger.warning(
                "Wizard: failed to move opensak.json from %s to %s",
                old_install_dir, new_install_dir, exc_info=True,
            )
            return False

    def _offer_move_databases(self, old_db_dir: Path, new_db_dir: Path) -> None:
        """
        Tilbyd at flytte eksisterende databaser til den nye databasemappe.

        Issue #562: uden dette peger settings på den nye (tomme) mappe,
        mens de fysiske .db-filer (+ -shm/-wal sidecars) bliver liggende i
        den gamle — databaserne "forsvinder" fra appen selvom de stadig
        findes på disk. Genbruger samme dialog-mønster og oversatte tekster
        som Settings → Advanced's direkte database-mappe-felt (se
        settings_dialog.py), så oplevelsen er konsistent uanset hvilken vej
        brugeren ændrer mappen.
        """
        from opensak.db.manager import get_db_manager
        from opensak.settings_store import get_store

        # Issue #973: on a fresh install databases.list is still empty, so
        # there is nothing to move. Return before get_db_manager(): calling
        # it here would create the DatabaseManager singleton while
        # databases.dir is not saved yet, so its auto-created "Default"
        # entry would point at the installation folder instead of the
        # folder chosen in the wizard — and that entry would be saved to
        # databases.list and reused by the app. Returning here lets the
        # manager be created first after databases.dir has been saved.
        if not get_store().get("databases.list"):
            return

        manager = get_db_manager()
        # Issue #609: tæl kun databaser der rent faktisk har en fysisk fil
        # på disk endnu — ellers vises "You have 1 existing database(s)"
        # for det auto-oprettede "Default"-metadata-objekt ved en helt
        # frisk installation, selvom der intet er at flytte.
        existing_count = sum(1 for db in manager.databases if db.exists)
        if existing_count == 0:
            return  # ingen kendte databaser at flytte

        move_box = QMessageBox(self)
        move_box.setWindowTitle(tr("settings_move_databases_title"))
        move_box.setText(tr("settings_move_databases_msg", count=existing_count))
        move_box.setIcon(QMessageBox.Icon.Question)
        btn_move_keep = move_box.addButton(
            tr("settings_move_keep_originals"), QMessageBox.ButtonRole.AcceptRole
        )
        btn_move_delete = move_box.addButton(
            tr("settings_move_delete_originals"), QMessageBox.ButtonRole.DestructiveRole
        )
        move_box.addButton(
            tr("settings_move_skip"), QMessageBox.ButtonRole.RejectRole
        )
        move_box.exec()
        clicked = move_box.clickedButton()

        if clicked in (btn_move_keep, btn_move_delete):
            delete_originals = clicked == btn_move_delete
            errors = manager.move_databases_to(new_db_dir, delete_originals)
            if errors:
                QMessageBox.warning(
                    self,
                    tr("settings_move_errors_title"),
                    "\n".join(errors),
                )
            elif delete_originals:
                # #562 follow-up: "Flyt og slet" fjernede kun de kendte
                # .db(+ -shm/-wal)-filer — selve mappen (og evt. tomme
                # undermapper, fx et separat "Data"-niveau under
                # installationsmappen) blev efterladt. Ryd op nu den gamle
                # mappe er tom — kun hvis den rent faktisk ER tom (ingen
                # fejl ovenfor, og ingen andre/ukendte filer liggende der).
                self._cleanup_old_dir(old_db_dir)
