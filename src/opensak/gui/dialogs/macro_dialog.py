"""
src/opensak/gui/dialogs/macro_dialog.py — Lua macro editor and runner.

A small editor for writing and maintaining macros: New / Open / Open recent
(last 10) / Save / Save as, Find and Replace, Go to line, toggle comments,
Run and Save & Run, and the Lua API reference (F1). The window title shows
the file name and a "*" for unsaved changes; closing, opening or starting a
new macro asks before discarding them. When a run fails, the line named in
the Lua error is highlighted. Tools → Form designer edits the
opensak.form{} table at the cursor, or inserts a new one.

The open file is watched: a change made outside OpenSAK is reloaded when
the editor has no unsaved changes, and otherwise the user chooses between
the file on disk and the editor text. Questions wait until the window is
active, and the same check runs before saving and running, so an external
change is never overwritten without asking.

Code a macro hands over with opensak.new_macro() (#1424) opens as a new,
unsaved macro, under a note naming the macro it came from; its suggested
file name never names an existing file.

Non-modal, so the cache list behind it can be watched while a macro changes
the filter. The script runs synchronously on the GUI thread; the runtime's
instruction limit guards against endless loops.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import QEvent, QFileSystemWatcher, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QInputDialog, QLabel, QMenu, QMenuBar, QMessageBox,
    QPlainTextEdit, QSplitter, QStatusBar, QStyle, QToolBar, QToolButton,
    QVBoxLayout, QWidget,
)

from opensak.gui.dialogs.macro_editor import CodeEditor, FindReplaceBar
from opensak.gui.dialogs.macro_manager import shift_held
from opensak.gui.dialogs.widgets import clamp_dialog_height_to_screen
from opensak.lang import tr
from opensak.macro import FolderApproval, MacroError, MacroHost, MacroRuntime, WriteApproval
from opensak.macro.db_access import MacroChange, carry_over, forget_unsaved, source_hash
from opensak.macro.net_access import HostPermission
from opensak.macro.permissions import FolderPermission
from opensak.macro.metadata import parse_header
from opensak.macro.runtime import API_VERSION

if TYPE_CHECKING:
    from opensak.gui.dialogs.macro_help import MacroHelpDialog

EXAMPLE_MACRO = """\
-- OpenSAK Macro
-- Name: Easy unfound caches
-- Author: OpenSAK
-- Version: 1.0
-- Requires-API: 1
-- Description: Filter for unfound traditional and multi-caches up to difficulty 2.5
-- Permissions: none
--
-- F1 opens the API reference, F5 runs the macro.

local n = opensak.filter{
    type       = {"Traditional", "Multi-cache"},
    difficulty = {1, 2.5},
    found      = false,
    label      = "Easy unfound",
}

if n == 0 then
    print("No caches match — filter not applied")
else
    print("Selected " .. n .. " caches")
end
"""

# The header is read by the Macro manager; empty values count as not set.
NEW_MACRO = f"""\
-- OpenSAK Macro
-- Name:
-- Author:
-- Version: 1.0
-- Requires-API: {API_VERSION}
-- Description:
-- Permissions:
--
-- F1 opens the API reference, F5 runs the macro.

"""

_LUA_FILTER = "Lua (*.lua);;* (*)"

# The note above code handed over by opensak.new_macro(): fixed colours, so
# it reads the same in light and dark mode.
_ORIGIN_NOTE_STYLE = "background: #fff3cd; color: #664d03; padding: 4px 6px;"


def free_macro_name(folder: Path, name: str) -> Path:
    """*folder*/*name*.lua, or name-2.lua, name-3.lua, ... if that exists:
    the file name suggested for code from opensak.new_macro()."""
    path = folder / f"{name}.lua"
    n = 2
    while path.exists():
        path = folder / f"{name}-{n}.lua"
        n += 1
    return path


class MacroDialog(QDialog):
    """Editor for Lua macros with a menu bar, toolbar, find/replace bar,
    output pane and status bar."""

    def __init__(self, host: MacroHost, parent=None):
        super().__init__(parent)
        self.resize(820, 640)
        clamp_dialog_height_to_screen(self, parent)
        # Non-modal editor window: give it an explicit close (and min/max)
        # button — the inherited dialog flags left Windows without a working ✕.
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self._runtime = MacroRuntime(host, output=self._append_output)
        self._path: Path | None = None
        # The file's text as last read or written; None when there is no
        # file, or after the user kept the text of a file deleted on disk.
        self._disk_text: str | None = None
        # Hashes of the versions of the file this editor loaded, saved or
        # ran: its text is an edit of those, so a write approval of one of
        # them still counts (db_access.py). Reset when the file is (re)read.
        self._edited_from: set[str] = set()
        # Suggested file name (without ".lua") of the unsaved code a macro
        # handed over (opensak.new_macro()); None otherwise.
        self._suggested_name: str | None = None
        self._checking_disk = False
        self._watcher = QFileSystemWatcher(self)
        # Editors often save by writing a temp file and renaming it, which
        # fires several signals in a row: check once they have settled.
        self._disk_timer = QTimer(self)
        self._disk_timer.setSingleShot(True)
        self._disk_timer.setInterval(200)
        self._disk_timer.timeout.connect(lambda: self._check_disk(self.isActiveWindow()))
        self._watcher.fileChanged.connect(lambda _path: self._disk_timer.start())
        self._help: MacroHelpDialog | None = None
        self._setup_ui()
        self._editor.document().modificationChanged.connect(self.setWindowModified)
        self._set_text(EXAMPLE_MACRO, None)
        # Reopen the macro worked on last.
        from opensak.macro.recent import recent_macros
        recent = recent_macros()
        if recent:
            self.open_path(recent[0], ask=False)

    # -- UI --------------------------------------------------------------------

    def _action(self, text: str, slot, shortcut=None, icon=None) -> QAction:
        act = QAction(text, self)
        if shortcut is not None:
            act.setShortcut(QKeySequence(shortcut))
            native = act.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            # Drop mnemonic markers ("&File"), keep a literal "&&" as "&".
            plain = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
            act.setToolTip(f"{plain} ({native})")
        if icon is not None:
            act.setIcon(self.style().standardIcon(icon))
        act.triggered.connect(slot)
        return act

    def _setup_ui(self) -> None:
        sp = QStyle.StandardPixmap
        key = QKeySequence.StandardKey
        self._editor = CodeEditor()
        self._find_bar = FindReplaceBar(self._editor)
        self._find_bar.hide()

        self._act_new = self._action(tr("macro_act_new"), self._new, key.New, sp.SP_FileIcon)
        self._act_open = self._action(tr("macro_btn_open"), self._open_file, key.Open,
                                      sp.SP_DialogOpenButton)
        self._act_save = self._action(tr("save"), self._save, key.Save,
                                      sp.SP_DialogSaveButton)
        self._act_save_as = self._action(tr("macro_act_save_as"), self._save_as, "Ctrl+Shift+S")
        act_open_folder = self._action(tr("macro_act_open_folder"), self._open_macros_folder,
                                       icon=sp.SP_DirOpenIcon)
        act_close = self._action(tr("close"), self.close)

        act_undo = self._action(tr("macro_act_undo"), self._editor.undo, key.Undo)
        act_redo = self._action(tr("macro_act_redo"), self._editor.redo, key.Redo)
        self._editor.undoAvailable.connect(act_undo.setEnabled)
        self._editor.redoAvailable.connect(act_redo.setEnabled)
        act_undo.setEnabled(False)
        act_redo.setEnabled(False)
        self._act_find = self._action(tr("macro_act_find"), lambda: self._find_bar.open_bar(False),
                                      key.Find, sp.SP_FileDialogContentsView)
        self._act_replace = self._action(tr("macro_act_replace"),
                                         lambda: self._find_bar.open_bar(True), "Ctrl+H")
        act_next = self._action(tr("macro_act_find_next"),
                                lambda: self._find_bar.find_next(True), "F3")
        act_prev = self._action(tr("macro_act_find_prev"),
                                lambda: self._find_bar.find_next(False), "Shift+F3")
        act_goto = self._action(tr("macro_act_goto"), self._go_to_line, "Ctrl+G")
        act_comment = self._action(tr("macro_act_comment"), self._editor.toggle_comment, "Ctrl+/")

        self._act_run = self._action(tr("macro_btn_run"), self._run, "F5", sp.SP_MediaPlay)
        self._act_save_run = self._action(tr("macro_act_save_run"), self._save_and_run, "Ctrl+F5")
        # With Shift, opensak.shift_key() is true (#1038).
        self._act_run.setShortcuts([QKeySequence("F5"), QKeySequence("Shift+F5")])
        self._act_save_run.setShortcuts([QKeySequence("Ctrl+F5"), QKeySequence("Ctrl+Shift+F5")])
        self._act_help = self._action(tr("macro_act_help"), self._show_help, "F1",
                                      sp.SP_DialogHelpButton)
        self._act_designer = self._action(tr("macro_act_form_designer"),
                                          self._open_form_designer, "Ctrl+Shift+D")

        self._recent_menu = QMenu(tr("macro_act_recent"), self)
        self._recent_menu.aboutToShow.connect(self._fill_recent_menu)

        menubar = QMenuBar(self)
        file_menu = menubar.addMenu(tr("macro_menu_file"))
        file_menu.addActions([self._act_new, self._act_open])
        file_menu.addMenu(self._recent_menu)
        file_menu.addSeparator()
        file_menu.addActions([self._act_save, self._act_save_as])
        file_menu.addSeparator()
        file_menu.addAction(act_open_folder)
        file_menu.addSeparator()
        file_menu.addAction(act_close)
        edit_menu = menubar.addMenu(tr("macro_menu_edit"))
        edit_menu.addActions([act_undo, act_redo])
        edit_menu.addSeparator()
        edit_menu.addActions([self._act_find, self._act_replace, act_next, act_prev])
        edit_menu.addSeparator()
        edit_menu.addActions([act_goto, act_comment])
        run_menu = menubar.addMenu(tr("macro_menu_run"))
        run_menu.addActions([self._act_run, self._act_save_run])
        tools_menu = menubar.addMenu(tr("macro_menu_tools"))
        tools_menu.addAction(self._act_designer)
        help_menu = menubar.addMenu(tr("macro_menu_help"))
        help_menu.addAction(self._act_help)

        toolbar = QToolBar()
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar.addActions([self._act_new, self._act_open])
        btn_recent = QToolButton()
        btn_recent.setText(tr("macro_act_recent"))
        btn_recent.setMenu(self._recent_menu)
        btn_recent.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        toolbar.addWidget(btn_recent)
        toolbar.addActions([self._act_save, self._act_save_as])
        toolbar.addSeparator()
        toolbar.addActions([self._act_run, self._act_save_run])
        toolbar.addSeparator()
        toolbar.addActions([self._act_find, self._act_replace])
        toolbar.addSeparator()
        toolbar.addAction(self._act_help)
        self._btn_run = toolbar.widgetForAction(self._act_run)

        self._output = QPlainTextEdit()
        self._output.setFont(self._editor.font())
        self._output.setReadOnly(True)

        editor_box = QWidget()
        editor_layout = QVBoxLayout(editor_box)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(0)
        self._origin_note = QLabel()
        self._origin_note.setWordWrap(True)
        self._origin_note.setStyleSheet(_ORIGIN_NOTE_STYLE)
        self._origin_note.hide()
        editor_layout.addWidget(self._origin_note)
        editor_layout.addWidget(self._editor)
        editor_layout.addWidget(self._find_bar)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(editor_box)
        splitter.addWidget(self._output)
        splitter.setSizes([460, 140])

        self._status = QStatusBar()
        self._status.setSizeGripEnabled(False)
        self._path_label = QLabel()
        self._pos_label = QLabel()
        self._status.addWidget(self._path_label, 1)
        self._status.addPermanentWidget(self._pos_label)
        self._editor.cursorPositionChanged.connect(self._update_position)

        layout = QVBoxLayout(self)
        layout.setMenuBar(menubar)
        layout.addWidget(toolbar)
        layout.addWidget(splitter, 1)
        layout.addWidget(self._status)
        self._fit_width_to_toolbar(toolbar, layout)
        self._update_position()

    def _fit_width_to_toolbar(self, toolbar: QToolBar, layout: QVBoxLayout) -> None:
        """Widen the window so the whole toolbar fits, instead of pushing the
        last buttons (Help) into the » overflow menu. Capped to the screen."""
        margins = layout.contentsMargins()
        needed = toolbar.sizeHint().width() + margins.left() + margins.right()
        parent = self.parentWidget()
        screen = parent.screen() if parent is not None else None
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen:
            needed = min(needed, int(screen.availableGeometry().width() * 0.9))
        if needed > self.width():
            self.resize(needed, self.height())

    # -- State -----------------------------------------------------------------

    @property
    def path(self) -> Path | None:
        """The file being edited, None for an unsaved new macro."""
        return self._path

    def refresh_sizes(self) -> None:
        """Re-apply the Text size setting after Settings was saved."""
        self._editor.refresh_sizes()

    def _set_text(self, text: str, path: Path | None, clear_output: bool = True) -> None:
        self._editor.setPlainText(text)
        self._editor.document().setModified(False)
        if clear_output:
            self._output.clear()
        self._disk_text = text if path else None
        self._edited_from = {source_hash(text)} if path else set()
        self._suggested_name = None
        self._origin_note.hide()
        self._set_path(path)

    def _set_path(self, path: Path | None) -> None:
        self._path = path
        self._watch()
        if path is not None:
            self._suggested_name = None
            self._origin_note.hide()
        if path:
            name = path.name
        elif self._suggested_name:
            name = f"{self._suggested_name}.lua"
        else:
            name = tr("macro_untitled")
        self.setWindowTitle(f"{name}[*] — {tr('macro_title')}")
        self.setWindowModified(self._editor.document().isModified())
        self._path_label.setText(str(path) if path else "")

    def _update_position(self) -> None:
        cursor = self._editor.textCursor()
        self._pos_label.setText(tr("macro_status_pos", line=cursor.blockNumber() + 1,
                                   col=cursor.positionInBlock() + 1))

    def _watch(self) -> None:
        """Watch the current file (again: a rename-on-save drops the watch)."""
        files = self._watcher.files()
        wanted = str(self._path) if self._path and self._path.is_file() else None
        stale = [f for f in files if f != wanted]
        if stale:
            self._watcher.removePaths(stale)
        if wanted and wanted not in files:
            self._watcher.addPath(wanted)

    def _start_dir(self) -> Path:
        from opensak.config import get_macros_dir
        return self._path.parent if self._path else get_macros_dir()

    # -- File actions ----------------------------------------------------------

    def _maybe_save(self) -> bool:
        """True if the current text may be replaced: unchanged, saved, or
        the user chose to discard the changes."""
        if not self._editor.document().isModified():
            return True
        if self._path:
            name = self._path.name
        elif self._suggested_name:
            name = f"{self._suggested_name}.lua"
        else:
            name = tr("macro_untitled")
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self, tr("macro_unsaved_title"), tr("macro_unsaved_msg", name=name),
            buttons.Save | buttons.Discard | buttons.Cancel, buttons.Save,
        )
        if answer == buttons.Save:
            return self._save()
        return answer == buttons.Discard

    def _new(self) -> None:
        if self._maybe_save():
            self._set_text(NEW_MACRO, None)
            self._editor.moveCursor(QTextCursor.MoveOperation.End)
            self._editor.setFocus()

    def _open_file(self) -> None:
        if not self._maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("macro_open_title"), str(self._start_dir()), _LUA_FILTER
        )
        if path:
            self.open_path(Path(path), ask=False)

    def open_path(self, path: Path, ask: bool = True) -> bool:
        """Load *path* into the editor (asking first about unsaved changes
        when *ask*); relative paths in the macro then resolve against its
        folder. Returns False if nothing was opened."""
        from opensak.macro.recent import add_recent_macro, remove_recent_macro
        if ask and not self._maybe_save():
            return False
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            remove_recent_macro(path)
            QMessageBox.warning(self, tr("macro_title"),
                                tr("macro_open_error", path=str(path), msg=str(exc)))
            return False
        self._set_text(text, path)
        add_recent_macro(path)
        return True

    def _write(self, path: Path) -> bool:
        from opensak.macro.recent import add_recent_macro
        text = self._editor.toPlainText()
        try:
            path.write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            QMessageBox.warning(self, tr("macro_title"),
                                tr("macro_save_error", path=str(path), msg=str(exc)))
            return False
        self._editor.document().setModified(False)
        self._disk_text = text
        saved = source_hash(text)
        if self._path is not None and self._path.resolve() == path.resolve():
            # An edit made here keeps the macro's write approval.
            carry_over(path, self._edited_from, saved, parse_header(text, path))
            self._edited_from.add(saved)
        else:
            self._edited_from = {saved}     # another file: nothing carries over
        self._set_path(path)
        add_recent_macro(path)
        self._status.showMessage(tr("macro_saved", path=path.name), 3000)
        return True

    def _save(self) -> bool:
        if self._path is None:
            return self._save_as()
        self._check_disk()
        return self._write(self._path)

    def _save_as(self) -> bool:
        if self._path is not None:
            start = self._path
        elif self._suggested_name:
            start = free_macro_name(self._start_dir(), self._suggested_name)
        else:
            start = self._start_dir() / "macro.lua"
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("macro_save_title"), str(start), _LUA_FILTER
        )
        if not chosen:
            return False
        path = Path(chosen)
        if not path.suffix:
            path = path.with_suffix(".lua")
        return self._write(path)

    def _fill_recent_menu(self) -> None:
        from opensak.macro.recent import clear_recent_macros, recent_macros
        menu = self._recent_menu
        menu.clear()
        paths = recent_macros()
        for i, path in enumerate(paths, start=1):
            act = menu.addAction(f"&{i % 10}  {path.name}")
            act.setToolTip(str(path))
            act.setStatusTip(str(path))
            act.triggered.connect(lambda _=False, p=path: self.open_path(p))
        if not paths:
            menu.addAction(tr("macro_recent_empty")).setEnabled(False)
            return
        menu.setToolTipsVisible(True)
        menu.addSeparator()
        menu.addAction(tr("macro_recent_clear"), clear_recent_macros)

    def _open_macros_folder(self) -> None:
        from opensak.config import get_macros_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(get_macros_dir())))

    # -- Code from opensak.new_macro() -----------------------------------------

    def show_new_macro(self, name: str, source: str, origin: Path | None) -> bool:
        """Show *source*, handed over by the macro file *origin* (None: an
        unsaved macro) with opensak.new_macro(), as a new unsaved macro
        whose suggested file name is *name*.lua. Unsaved changes in the
        editor are asked about first; if the user cancels, the code is
        dropped and the output pane says so. False if it was dropped.

        The approval of unsaved macros is dropped too (forget_unsaved):
        it was given to code the user typed, not to this code."""
        caller = origin.name if origin is not None else tr("macro_untitled")
        if not self._maybe_save():
            self._append_output(tr("macro_new_dropped", name=f"{name}.lua", origin=caller))
            return False
        forget_unsaved()
        self._set_text(source, None, clear_output=False)
        self._suggested_name = name
        self._set_path(None)
        # Unsaved: closing the editor or opening another macro asks first.
        self._editor.document().setModified(True)
        self._origin_note.setText(tr("macro_new_origin", origin=caller))
        self._origin_note.show()
        self._append_output(tr("macro_new_shown", name=f"{name}.lua", origin=caller))
        self._editor.moveCursor(QTextCursor.MoveOperation.Start)
        self._editor.setFocus()
        return True

    # -- Changes on disk -------------------------------------------------------

    def _check_disk(self, interactive: bool = True) -> None:
        """Compare the open file with the text it had when loaded or saved.
        Changed on disk: reload it when the editor has no unsaved changes,
        otherwise ask whether to reload or keep the editor text. Deleted or
        renamed: offer to save it again. Questions are only asked when
        *interactive*; otherwise they wait for the window to become active."""
        if self._path is None or self._checking_disk:
            return
        self._checking_disk = True
        try:
            self._sync_with_disk(self._path, interactive)
        finally:
            self._checking_disk = False
            self._watch()

    def _sync_with_disk(self, path: Path, interactive: bool) -> None:
        doc = self._editor.document()
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            if self._disk_text is None or not interactive:
                return
            if self._ask_disk_deleted(path.name):
                self._write(path)
            else:
                self._disk_text = None
                doc.setModified(True)
            return
        except (OSError, UnicodeDecodeError):
            return      # locked or half written: look again on the next signal
        if text == self._disk_text:
            return
        if text == self._editor.toPlainText():
            self._disk_text = text
            doc.setModified(False)
        elif not doc.isModified():
            self._reload(text)
        elif interactive:
            if self._ask_disk_changed(path.name):
                self._reload(text)
            else:
                self._disk_text = text      # keep mine: saving overwrites it

    def _reload(self, text: str) -> None:
        """Replace the editor text with *text* from disk as one undo step,
        keeping the cursor line and scroll position."""
        line = self._editor.textCursor().blockNumber()
        scroll = self._editor.verticalScrollBar().value()
        cursor = QTextCursor(self._editor.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)
        self._editor.document().setModified(False)
        self._disk_text = text
        self._edited_from = {source_hash(text)}     # changed outside the editor
        block = self._editor.document().findBlockByNumber(
            min(line, self._editor.blockCount() - 1))
        self._editor.setTextCursor(QTextCursor(block))
        self._editor.verticalScrollBar().setValue(scroll)
        name = self._path.name if self._path else ""
        self._status.showMessage(tr("macro_disk_reloaded", name=name), 5000)

    def _ask_disk_changed(self, name: str) -> bool:
        """Reload the file changed on disk (True) or keep the editor text."""
        box = QMessageBox(QMessageBox.Icon.Warning, tr("macro_disk_title"),
                          tr("macro_disk_changed_msg", name=name), parent=self)
        reload_ = box.addButton(tr("macro_disk_reload"), QMessageBox.ButtonRole.DestructiveRole)
        keep = box.addButton(tr("macro_disk_keep"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        box.exec()
        return box.clickedButton() is reload_

    def _ask_disk_deleted(self, name: str) -> bool:
        """Save the editor text to the deleted file again (True) or only
        keep it in the editor."""
        box = QMessageBox(QMessageBox.Icon.Warning, tr("macro_disk_title"),
                          tr("macro_disk_deleted_msg", name=name), parent=self)
        save = box.addButton(tr("macro_disk_save_again"), QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton(tr("macro_disk_keep_editor"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(keep)
        box.exec()
        return box.clickedButton() is save

    # -- Edit actions ----------------------------------------------------------

    def _go_to_line(self) -> None:
        count = self._editor.blockCount()
        line, ok = QInputDialog.getInt(
            self, tr("macro_goto_title"), tr("macro_goto_label", n=count),
            self._editor.textCursor().blockNumber() + 1, 1, count,
        )
        if ok:
            self._editor.go_to_line(line)

    # -- Run -------------------------------------------------------------------

    def _append_output(self, text: str) -> None:
        self._output.appendPlainText(text)

    def _chunk_name(self) -> str:
        return self._path.name if self._path else "macro"

    def _run(self) -> None:
        self._run_macro(shift_held())

    def _run_macro(self, shift: bool) -> None:
        """Run the macro in the editor; *shift*: Shift was held when the
        user started it (opensak.shift_key())."""
        self._check_disk()          # run what is on disk unless the user keeps theirs
        self._output.clear()
        self._editor.clear_error_line()
        self._act_run.setEnabled(False)
        self._act_save_run.setEnabled(False)
        text = self._editor.toPlainText()
        if self._path is not None:
            self._edited_from.add(source_hash(text))
        try:
            code = self._runtime.run(
                text,
                chunk_name=self._chunk_name(),
                base_dir=self._path.parent if self._path else None,
                macro_path=self._path,
                edited_from=self._edited_from,
                shift=shift,
            )
            self._append_output(tr("macro_done_code", code=code) if code else tr("macro_done"))
        except MacroError as exc:
            self._append_output(tr("macro_error", msg=str(exc)))
            line = self.error_line(str(exc))
            if line is not None:
                self._editor.mark_error_line(line)
        finally:
            self._act_run.setEnabled(True)
            self._act_save_run.setEnabled(True)

    def error_line(self, message: str) -> int | None:
        """The line of this macro named in a Lua error ("name.lua:12: ...")."""
        m = re.search(rf"(?<![\w.]){re.escape(self._chunk_name())}:(\d+):", message)
        return int(m.group(1)) if m else None

    def show_error(self, message: str) -> None:
        """Show the Lua error *message* of a run elsewhere (the Macro
        manager) in the output pane and mark the line it names."""
        self._output.clear()
        self._editor.clear_error_line()
        self._append_output(tr("macro_error", msg=message))
        line = self.error_line(message)
        if line is not None:
            self._editor.mark_error_line(line)

    def _save_and_run(self) -> None:
        shift = shift_held()        # before a Save As dialog
        if self._save():
            self._run_macro(shift)

    # -- Form designer ---------------------------------------------------------

    def _open_form_designer(self) -> None:
        """Edit the opensak.form{} table around the cursor in the designer,
        or design a new form and insert it at the cursor."""
        from opensak.gui.dialogs.form_designer import FormDesigner
        from opensak.macro.form_code import LuaSyntaxError, find_form_table, parse_table

        text = self._editor.toPlainText()
        cursor = self._editor.textCursor()
        span = find_form_table(text, _text_index(text, cursor.position()))
        model = None
        if span is not None:
            try:
                model = parse_table(text[span[0]:span[1]])
            except LuaSyntaxError as exc:
                QMessageBox.warning(self, tr("designer_title"),
                                    tr("designer_parse_error", msg=str(exc)))
                return
        designer = FormDesigner(model, self, updating=span is not None)
        if designer.exec() != QDialog.DialogCode.Accepted:
            return
        edit = QTextCursor(self._editor.document())
        if span is not None:
            line_start = text.rfind("\n", 0, span[0]) + 1
            line = text[line_start:span[0]]
            indent = line[:len(line) - len(line.lstrip())]
            edit.setPosition(_qt_position(text, span[0]))
            edit.setPosition(_qt_position(text, span[1]), QTextCursor.MoveMode.KeepAnchor)
            edit.insertText(designer.lua(indent))
        else:
            block = cursor.block()
            line = block.text()
            indent = line[:len(line) - len(line.lstrip())]
            code = (f"{indent}local values, button = opensak.form{designer.lua(indent)}\n"
                    f"{indent}if not values then return end  -- cancelled")
            end = block.position() + block.length() - 1
            if line.strip():
                edit.setPosition(end)  # on a new line after the current one
                code = "\n" + code
            else:
                edit.setPosition(block.position())  # replaces the blank line
                edit.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            edit.insertText(code)
        self._editor.setTextCursor(edit)
        self._editor.setFocus()

    # -- Help ------------------------------------------------------------------

    def _show_help(self) -> None:
        from opensak.gui.dialogs.macro_help import MacroHelpDialog
        if self._help is None:
            self._help = MacroHelpDialog(self)
            self._help.open_example.connect(self.open_example)
        self._help.show()
        self._help.raise_()
        self._help.activateWindow()

    def open_example(self, name: str) -> None:
        """Copy shipped example *name* into the macros folder and open the
        copy, asking first about unsaved changes. If the copy there differs
        from the shipped one (edited, or the example was updated in a later
        release), ask whether to open it or restore the original."""
        from opensak.macro.examples import example_differs, install_example
        if not self._maybe_save():
            return
        try:
            restore: Optional[bool] = False
            if example_differs(name):
                restore = self._ask_restore_example(name)
                if restore is None:
                    return
            path = install_example(name, restore=bool(restore))
        except OSError as exc:
            QMessageBox.warning(self, tr("macro_title"),
                                tr("macro_example_error", name=name, msg=str(exc)))
            return
        if self.open_path(path, ask=False):
            self.raise_()
            self.activateWindow()

    def _ask_restore_example(self, name: str) -> Optional[bool]:
        """Open the user's changed copy of an example (False) or restore the
        shipped original (True); None when cancelled."""
        box = QMessageBox(QMessageBox.Icon.Question, tr("macro_title"),
                          tr("macro_example_changed_msg", name=name),
                          QMessageBox.StandardButton.Cancel, self)
        keep = box.addButton(tr("macro_example_keep"), QMessageBox.ButtonRole.AcceptRole)
        restore = box.addButton(tr("macro_example_restore"),
                                QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(keep)
        box.exec()
        clicked = box.clickedButton()
        return True if clicked is restore else False if clicked is keep else None

    # -- Window ----------------------------------------------------------------

    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Esc closes the find bar; it must not close the editor window.
        if event.key() == Qt.Key.Key_Escape:
            if self._find_bar.isVisible():
                self._find_bar.close_bar()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        # Back from an external editor: pick up its changes, and ask the
        # questions that waited while the window was in the background.
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self._check_disk)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._maybe_save():
            event.accept()
        else:
            event.ignore()


def _qt_position(text: str, index: int) -> int:
    """Qt document position (UTF-16 units) of the str index *index*."""
    return len(text[:index].encode("utf-16-le")) // 2


def _text_index(text: str, position: int) -> int:
    """str index of the Qt document position *position*."""
    return len(text.encode("utf-16-le")[:position * 2].decode("utf-16-le", errors="ignore"))


def ask_folder_approval(
    parent, target: Path, folder: Path, write: bool, macro: Path | None = None,
) -> FolderApproval:
    """OpenSAK's question when the macro file *macro* needs *target* outside
    its permitted folders: allow *folder* this time only, always (for this
    macro), or deny (the default, also on Escape). An unsaved macro (None)
    cannot be allowed always. The paths come from the macro, so they are
    shown as plain text."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("macro_access_title"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(tr(
        "macro_access_write" if write else "macro_access_read",
        path=str(target), folder=str(folder),
    ))
    box.setInformativeText(tr("macro_access_hint" if macro else "macro_access_hint_unsaved"))
    btn_once = box.addButton(tr("macro_access_once"), QMessageBox.ButtonRole.AcceptRole)
    btn_always = (
        box.addButton(tr("macro_access_always"), QMessageBox.ButtonRole.AcceptRole)
        if macro is not None else None
    )
    btn_deny = box.addButton(tr("macro_access_deny"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_deny)
    box.setEscapeButton(btn_deny)
    box.exec()
    clicked = box.clickedButton()
    if clicked is btn_once:
        return FolderApproval.ONCE
    if btn_always is not None and clicked is btn_always:
        return FolderApproval.ALWAYS
    return FolderApproval.DENY


def ask_host_approval(
    parent, host: str, macro: Path | None = None, local: bool = False,
    secure: bool = True, declared: bool = False,
) -> FolderApproval:
    """OpenSAK's question when the macro file *macro* first contacts the
    web site *host* (opensak.get_url): allow it this time only, always (for
    this macro), or deny (the default, also on Escape). An unsaved macro
    (None) cannot be allowed always. Says when the host is on the local
    network, the connection is not encrypted, or the macro's Network
    header does not list the host. The host comes from the macro, so it is
    shown as plain text."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("macro_net_title"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    if macro is None:
        box.setText(tr("macro_net_msg_unsaved", host=host))
    else:
        box.setText(tr("macro_net_msg", name=macro.name, path=str(macro), host=host))
    lines = []
    if local:
        lines.append(tr("macro_net_local"))
    if not secure:
        lines.append(tr("macro_net_http"))
    if not declared:
        lines.append(tr("macro_net_undeclared"))
    lines.append(tr("macro_net_hint" if macro else "macro_net_hint_unsaved"))
    box.setInformativeText("\n\n".join(lines))
    btn_once = box.addButton(tr("macro_access_once"), QMessageBox.ButtonRole.AcceptRole)
    btn_always = (
        box.addButton(tr("macro_access_always"), QMessageBox.ButtonRole.AcceptRole)
        if macro is not None else None
    )
    btn_deny = box.addButton(tr("macro_access_deny"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_deny)
    box.setEscapeButton(btn_deny)
    box.exec()
    clicked = box.clickedButton()
    if clicked is btn_once:
        return FolderApproval.ONCE
    if btn_always is not None and clicked is btn_always:
        return FolderApproval.ALWAYS
    return FolderApproval.DENY


def approval_lines(
    write: bool, folders: tuple[FolderPermission, ...] | list,
    hosts: tuple[HostPermission, ...] | list = (),
) -> list[str]:
    """What a macro was allowed always, one line each: changing databases,
    every folder with its rights and every web site."""
    lines = [tr("macro_approval_write")] if write else []
    for perm in folders:
        if perm.read and perm.write:
            key = "macro_approval_read_write"
        elif perm.write:
            key = "macro_approval_write_folder"
        elif perm.read:
            key = "macro_approval_read"
        else:
            continue
        lines.append(tr(key, folder=perm.path))
    for site in hosts:
        key = "macro_approval_host_local" if site.local else "macro_approval_host"
        lines.append(tr(key, host=site.host))
    return lines


def ask_macro_change(
    parent, macro: Path, change: MacroChange, editing: bool = False,
) -> WriteApproval:
    """OpenSAK's question when the macro file *macro*, changed since it was
    allowed what *change* lists, first needs any of it: allow it all again
    (ALWAYS), with *editing* (a run from an external editor) also while I
    edit it, or deny (the default, also on Escape)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("macro_change_title"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    approved = "\n".join(f"• {line}" for line in approval_lines(
        change.write, change.folders, change.hosts))
    box.setText(tr("macro_change_msg", name=macro.name, path=str(macro), approved=approved))
    lines = []
    if change.old_version != change.new_version:
        lines.append(tr("macro_write_changed_version",
                        old=change.old_version or "–", new=change.new_version or "–"))
    if change.added:
        lines.append(tr("macro_write_changed_added", added=", ".join(change.added)))
    lines.append(tr("macro_write_hint_changed"))
    if editing:
        lines.append(tr("macro_change_hint_editing"))
    box.setInformativeText("\n\n".join(lines))
    btn_editing = (
        box.addButton(tr("macro_write_editing"), QMessageBox.ButtonRole.AcceptRole)
        if editing else None
    )
    btn_allow = box.addButton(tr("macro_change_allow"), QMessageBox.ButtonRole.AcceptRole)
    btn_deny = box.addButton(tr("macro_access_deny"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_deny)
    box.setEscapeButton(btn_deny)
    box.exec()
    clicked = box.clickedButton()
    if btn_editing is not None and clicked is btn_editing:
        return WriteApproval.EDITING
    if clicked is btn_allow:
        return WriteApproval.ALWAYS
    return WriteApproval.DENY



def ask_macro_write_approval(
    parent, macro: Path | None, change: MacroChange | None = None, editing: bool = False,
) -> WriteApproval:
    """OpenSAK's question before the macro file *macro* first changes a
    database: deny (the default, also on Escape), allow until OpenSAK
    closes, or always. An unsaved macro (None) cannot be allowed always.
    With *change*, the macro was allowed until OpenSAK closes and its code
    has changed since; with *editing* (a run from an external editor), "while I edit
    it" is offered too."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("macro_write_title"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    if macro is None:
        box.setText(tr("macro_write_msg_unsaved"))
        box.setInformativeText(tr("macro_write_hint_unsaved"))
    elif change is not None:
        box.setText(tr("macro_write_msg_changed", name=macro.name, path=str(macro)))
        lines = []
        if change.old_version != change.new_version:
            lines.append(tr("macro_write_changed_version",
                            old=change.old_version or "–", new=change.new_version or "–"))
        if change.added:
            lines.append(tr("macro_write_changed_added", added=", ".join(change.added)))
        lines.append(tr("macro_write_hint_changed"))
        if editing:
            lines.append(tr("macro_write_hint_editing"))
        box.setInformativeText("\n\n".join(lines))
    else:
        box.setText(tr("macro_write_msg", name=macro.name, path=str(macro)))
        hint = tr("macro_write_hint")
        if editing:
            hint += "\n\n" + tr("macro_write_hint_editing")
        box.setInformativeText(hint)
    btn_editing = (
        box.addButton(tr("macro_write_editing"), QMessageBox.ButtonRole.AcceptRole)
        if editing and macro is not None else None
    )
    btn_session = box.addButton(tr("macro_write_session"), QMessageBox.ButtonRole.AcceptRole)
    btn_always = (
        box.addButton(tr("macro_access_always"), QMessageBox.ButtonRole.AcceptRole)
        if macro is not None else None
    )
    btn_deny = box.addButton(tr("macro_access_deny"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_deny)
    box.setEscapeButton(btn_deny)
    box.exec()
    clicked = box.clickedButton()
    if btn_editing is not None and clicked is btn_editing:
        return WriteApproval.EDITING
    if clicked is btn_session:
        return WriteApproval.SESSION
    if btn_always is not None and clicked is btn_always:
        return WriteApproval.ALWAYS
    return WriteApproval.DENY


def choose_file_for_macro(
    parent, title: str, file_filter: str, save: bool, start_dir: Path
) -> Path | None:
    """OpenSAK's file dialog for opensak.choose_file(). The caption always
    says that a macro asks, whatever *title* the macro passes."""
    caption = tr("macro_choose_save" if save else "macro_choose_open")
    if title.strip():
        caption = tr("macro_choose_caption", caption=caption, title=title.strip())
    pick = QFileDialog.getSaveFileName if save else QFileDialog.getOpenFileName
    path, _ = pick(parent, caption, str(start_dir), file_filter or tr("macro_choose_all_files"))
    return Path(path) if path else None
