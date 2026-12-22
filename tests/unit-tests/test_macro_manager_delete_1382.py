"""tests/unit-tests/test_macro_manager_delete_1382.py — Delete for every macro
in the Macro manager (#1382, #1481).

Covers repository.remove() for a macro without an install record, what is
forgotten with a deleted macro (shortcut, toolbar button, recent entry,
approvals, declaration notice), the Delete button, Del key and menu entry,
the question, and a deleted macro that is open in the macro editor.
"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QMenu

import opensak.gui.dialogs.macro_manager as mm
import opensak.gui.dialogs.macro_repository as mr
from opensak.macro import db_access, declarations
from opensak.macro import repository as repo
from opensak.macro.metadata import read_metadata
from opensak.macro.recent import add_recent_macro, recent_macros
from opensak.macro.shortcuts import macro_shortcut, set_macro_shortcut
from opensak.macro.toolbar import on_toolbar, set_on_toolbar

SOURCE = "-- Name: Mine\n-- Permissions: write\nprint(1)\n"


def _put(path: Path, text: str = SOURCE) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


@pytest.fixture(autouse=True)
def _clean():
    from opensak.lang import load_language
    load_language("en")
    repo.forget_index()
    db_access._session.clear()
    db_access._editing.clear()
    yield
    db_access._session.clear()
    db_access._editing.clear()


@pytest.fixture
def macros_dir(tmp_path, monkeypatch):
    d = tmp_path / "macros"
    d.mkdir()
    monkeypatch.setattr("opensak.config.get_macros_dir", lambda: d)
    return d.resolve()


@pytest.fixture
def asked(monkeypatch):
    """The answer of the question (None: Cancel), and how it was asked."""
    state = {"answer": False, "asked": []}

    def confirm(parent, name, lua, withdrawn=False, unsaved=False):
        state["asked"].append((name, lua, withdrawn, unsaved))
        return state["answer"]

    monkeypatch.setattr(mr, "confirm_remove", confirm)
    monkeypatch.setattr(mm.QMessageBox, "warning", MagicMock())
    return state


@pytest.fixture
def make_manager(qtbot, macros_dir):
    def make(**kw):
        d = mm.MacroManagerDialog(host=MagicMock(), **kw)
        qtbot.addWidget(d)
        return d
    return make


def _names(d) -> list[str]:
    return [m.path.name for m in d.macros]


def _remember_everything(lua: Path) -> str:
    """Store all OpenSAK keeps for a macro's path; its source hash."""
    sha = db_access.source_hash(SOURCE)
    info = read_metadata(lua)
    set_macro_shortcut(lua, "Ctrl+Alt+1")
    set_on_toolbar(lua, True)
    add_recent_macro(lua)
    db_access.approve(lua, db_access.WriteApproval.ALWAYS, sha, info)
    db_access.approve(lua, db_access.WriteApproval.EDITING, sha, info)
    db_access.grant_folder(lua, lua.parent, True, sha, info)
    db_access.grant_host(lua, "example.com", False, sha, info)
    declarations.mark_seen(lua, info)
    return sha


# ── repository.remove() ──────────────────────────────────────────────────────

def test_new_macro_at_the_path_inherits_nothing(macros_dir):
    lua, other = _put(macros_dir / "mine.lua"), _put(macros_dir / "other.lua")
    sha = _remember_everything(lua)
    _remember_everything(other)
    repo.remove(lua)
    _put(lua)                                       # the very same code again
    assert macro_shortcut(lua) == "" and not on_toolbar(lua)
    assert recent_macros() == [other]
    assert not db_access.is_approved(lua, sha)
    assert not db_access.is_approved(lua, sha, editing=True)
    assert db_access.approved_folders(lua, sha) == []
    assert db_access.approved_hosts(lua, sha) == []
    assert declarations.seen(lua) is None
    # The other macro keeps all of it.
    assert macro_shortcut(other) == "Ctrl+Alt+1" and on_toolbar(other)
    assert db_access.is_approved(other, sha) and declarations.seen(other)
    assert db_access.approved_hosts(other, sha)


def test_session_only_approval_is_forgotten(macros_dir):
    lua = _put(macros_dir / "mine.lua")
    sha = db_access.source_hash(SOURCE)
    db_access.approve(lua, db_access.WriteApproval.SESSION, sha)
    repo.remove(lua)
    assert not db_access.is_approved(lua, sha)


def test_nothing_is_forgotten_when_the_file_cannot_be_deleted(macros_dir, monkeypatch):
    lua = _put(macros_dir / "mine.lua")
    sha = _remember_everything(lua)

    def locked(self, missing_ok=False):
        raise PermissionError("locked")

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", locked)
        with pytest.raises(PermissionError):
            repo.remove(lua)
    assert lua.exists() and macro_shortcut(lua) == "Ctrl+Alt+1" and on_toolbar(lua)
    assert db_access.is_approved(lua, sha)


def test_local_macro_leaves_the_rest_of_its_folder(macros_dir):
    lua = _put(macros_dir / "tools" / "mine.lua")
    note = _put(macros_dir / "tools" / "notes.txt", "x")
    (macros_dir / "tools" / "output").mkdir()
    assert repo.remove(lua).removed == (lua,)
    assert note.exists() and (macros_dir / "tools" / "output").is_dir()


def test_folder_left_empty_goes(macros_dir):
    lua = _put(macros_dir / "tools" / "mine.lua")
    repo.remove(lua)
    assert not lua.parent.exists() and macros_dir.exists()


# ── Macro manager ────────────────────────────────────────────────────────────

def test_delete_button_deletes_a_local_macro_but_not_its_data(make_manager, macros_dir, asked):
    lua = _put(macros_dir / "mine.lua")
    _put(macros_dir / "other.lua")
    data = _put(macros_dir / "mine.db3", "data")
    settings = _put(macros_dir / "settings" / "mine.json", "{}")
    d = make_manager()
    assert not d._btn_delete.isEnabled()            # nothing selected
    d.select_path(lua)
    assert d._btn_delete.isEnabled()
    d._btn_delete.click()
    assert asked["asked"] == [("Mine", lua, False, False)]
    assert not lua.exists() and data.exists() and settings.exists()
    assert _names(d) == ["other.lua"]
    assert "Deleted Mine." in d._output.toPlainText()


def test_delete_with_data(make_manager, macros_dir, asked):
    lua = _put(macros_dir / "mine.lua")
    data = _put(macros_dir / "mine.db3", "data")
    settings = _put(macros_dir / "settings" / "mine.json", "{}")
    asked["answer"] = True
    d = make_manager()
    d.select_path(lua)
    d._btn_delete.click()
    assert not (lua.exists() or data.exists() or settings.exists())


def test_cancel_deletes_nothing(make_manager, macros_dir, asked):
    lua = _put(macros_dir / "mine.lua")
    asked["answer"] = None
    deleted = MagicMock()
    d = make_manager(macro_deleted=deleted)
    d.select_path(lua)
    d._btn_delete.click()
    assert lua.exists() and _names(d) == ["mine.lua"]
    deleted.assert_not_called()


def test_del_key_only_in_the_list(make_manager, macros_dir, asked):
    """The key belongs to the list alone: Del in the search box edits text.
    Triggered here directly; a key press needs an active window."""
    lua = _put(macros_dir / "mine.lua")
    d = make_manager()
    act = d._act_delete
    assert QKeySequence(Qt.Key.Key_Delete) in act.shortcuts()
    assert act.shortcutContext() == Qt.ShortcutContext.WidgetShortcut
    assert act in d._tree.actions() and act not in d.actions()
    act.trigger()                                   # nothing selected
    assert asked["asked"] == []
    d.select_path(lua)
    act.trigger()
    assert len(asked["asked"]) == 1 and not lua.exists()


def test_context_menu_has_delete_for_a_local_macro(make_manager, macros_dir, asked, monkeypatch):
    lua = _put(macros_dir / "mine.lua")
    d = make_manager()

    class Menu(QMenu):              # QMenu.exec can't be patched on the class
        def exec(self, *_args):
            next(a for a in self.actions() if a.text() == "Delete").trigger()

    monkeypatch.setattr(mm, "QMenu", Menu)
    item = d._tree.topLevelItem(0)
    assert item is not None
    d._context_menu(d._tree.visualItemRect(item).center())
    assert not lua.exists()


def test_not_while_a_download_runs(make_manager, macros_dir, asked):
    lua = _put(macros_dir / "mine.lua")
    d = make_manager()
    d.select_path(lua)
    d._set_busy(True)
    assert not d._btn_delete.isEnabled() and not d.remove_macro(lua)
    assert asked["asked"] == [] and lua.exists()
    d._set_busy(False)
    assert d._btn_delete.isEnabled()


def test_main_window_and_editor_are_told(make_manager, macros_dir, asked):
    lua = _put(macros_dir / "mine.lua")
    shortcuts, toolbar, deleted = MagicMock(), MagicMock(), MagicMock()
    d = make_manager(shortcuts_changed=shortcuts, toolbar_changed=toolbar,
                     macro_deleted=deleted, unsaved_in_editor=lambda p: p == lua)
    assert d.remove_macro(lua)
    assert asked["asked"] == [("Mine", lua, False, True)]
    shortcuts.assert_called_once_with()
    toolbar.assert_called_once_with()
    deleted.assert_called_once_with(lua)


def test_locked_data_is_reported_and_the_list_is_right(make_manager, macros_dir, asked,
                                                       monkeypatch):
    lua = _put(macros_dir / "mine.lua")
    data = _put(macros_dir / "mine.db3", "data")
    asked["answer"] = True
    unlink = Path.unlink

    def locked(self, missing_ok=False):
        if self == data:
            raise PermissionError("locked")
        unlink(self, missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    d = make_manager()
    assert not d.remove_macro(lua)
    assert "Could not delete Mine: locked" in d._output.toPlainText()
    assert _names(d) == [] and data.exists()


# ── The question ─────────────────────────────────────────────────────────────

def _question(monkeypatch, lua, **kw) -> str:
    seen: list[str] = []

    def fake_exec(box) -> int:
        seen.append(box.informativeText())
        return 0

    monkeypatch.setattr(mr.QMessageBox, "exec", fake_exec)
    assert mr.confirm_remove(None, "Mine", lua, **kw) is None
    return seen[0]


def test_question_for_a_local_and_an_installed_macro(macros_dir, monkeypatch):
    lua = _put(macros_dir / "mine.lua")
    text = _question(monkeypatch, lua)
    assert "cannot be undone" in text and "installed" not in text
    assert "unsaved changes" not in text
    assert "unsaved changes" in _question(monkeypatch, lua, unsaved=True)
    repo.save_record(repo.InstallRecord("mine", "1.0", "mine.lua", {}, ""))
    assert "files installed with it" in _question(monkeypatch, lua)


# ── Macro editor ─────────────────────────────────────────────────────────────

@pytest.fixture
def editor(qtbot, macros_dir):
    from opensak.gui.dialogs.macro_dialog import MacroDialog
    d = MacroDialog(host=MagicMock())
    qtbot.addWidget(d)
    return d


def test_editor_lets_go_of_a_deleted_macro(editor, macros_dir, monkeypatch):
    lua, other = _put(macros_dir / "mine.lua"), _put(macros_dir / "other.lua")
    ask = MagicMock()
    monkeypatch.setattr(editor, "_ask_disk_deleted", ask)
    editor.open_path(lua)
    assert not editor.has_unsaved_changes(lua)
    editor._editor.insertPlainText("-- edit\n")
    assert editor.has_unsaved_changes(lua) and not editor.has_unsaved_changes(other)
    editor.macro_deleted(other)
    assert editor.path == lua
    repo.remove(lua)
    editor.macro_deleted(lua)
    assert editor.path is None and not editor.isWindowModified()
    editor._check_disk()
    ask.assert_not_called()                         # no "save it again?"
    assert not lua.exists()
