"""tests/unit-tests/test_macro_new_macro_1424.py — opensak.new_macro() (#1424).

A macro may hand Lua code to OpenSAK's macro editor, e.g. code an AI wrote.
Nothing is written: once the run has ended the editor shows the code as a
new, unsaved macro under a note naming the macro it came from, and the user
decides whether to save it. The code gets no approval it did not ask for:
the approval of unsaved macros (until OpenSAK closes) was given to code the
user typed, so it is dropped, and saving over an approved macro does not
take over that macro's approval.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from opensak.db.database import get_session
from opensak.db.models import Cache
from opensak.macro import FolderPermission, MacroError, MacroRuntime, WriteApproval
from opensak.macro import db_access
from opensak.macro.db_access import source_hash
from opensak.macro.runtime import API, MAX_NEW_MACRO_SOURCE

CODE = 'print("written by an AI")\n'


@pytest.fixture(autouse=True)
def _fresh_session():
    db_access.reset_session()
    yield
    db_access.reset_session()


def _run(host, source: str, macro_path: Path | None = None) -> list[str]:
    out: list[str] = []
    MacroRuntime(host, output=out.append).run(source, macro_path=macro_path)
    return out


# ── The runtime ──────────────────────────────────────────────────────────────


def test_needs_api_6():
    func = next(f for f in API if f.name == "new_macro")
    assert func.since == 6
    assert func.flag is None        # writes nothing: no lua-macro-write needed


def test_code_goes_to_the_editor_after_the_run(tmp_path):
    host = MagicMock()
    caller = tmp_path / "build-new-macro.lua"
    _run(host, f'opensak.new_macro("from-ai", {CODE!r})\nprint("still running")',
         macro_path=caller)
    host.new_macro.assert_called_once_with("from-ai", CODE, caller)
    names = [c[0] for c in host.mock_calls]
    # Handed over once the run has ended, never while the macro runs.
    assert names.index("end_macro") < names.index("new_macro")


def test_unsaved_caller_is_named_as_none():
    host = MagicMock()
    _run(host, 'opensak.new_macro("x", "print(1)")')
    host.new_macro.assert_called_once_with("x", "print(1)", None)


@pytest.mark.parametrize("name, stem", [
    ("from-ai.lua", "from-ai"), ("From AI.LUA", "From AI"), ("  padded  ", "padded"),
    ("v1.2 test", "v1.2 test"),
])
def test_lua_suffix_is_dropped(name, stem):
    host = MagicMock()
    _run(host, f'opensak.new_macro({name!r}, "")')
    assert host.new_macro.call_args.args[0] == stem


@pytest.mark.parametrize("name", [
    "../evil", "sub/evil", "sub\\evil", "..", ".", "", "   ", ".lua", "CON", "nul.lua",
    "com1.txt", "a:b", "a*b", 'a"b', "trailing.", ".hidden", "x" * 101,
])
def test_name_must_be_a_plain_file_name(name):
    host = MagicMock()
    with pytest.raises(MacroError, match="opensak.new_macro"):
        _run(host, f'opensak.new_macro([[{name}]], "print(1)")')
    host.new_macro.assert_not_called()


@pytest.mark.parametrize("args", ['nil, "x"', '5, "x"', '"x", nil', '"x", {}', '"x", 5'])
def test_arguments_must_be_strings(args):
    host = MagicMock()
    with pytest.raises(MacroError, match="must be a string"):
        _run(host, f"opensak.new_macro({args})")
    host.new_macro.assert_not_called()


def test_source_size_is_limited():
    host = MagicMock()
    _run(host, f'opensak.new_macro("big", string.rep("-", {MAX_NEW_MACRO_SOURCE}))')
    assert len(host.new_macro.call_args.args[1]) == MAX_NEW_MACRO_SOURCE
    host.reset_mock()
    with pytest.raises(MacroError, match="longer than"):
        _run(host, f'opensak.new_macro("big", string.rep("-", {MAX_NEW_MACRO_SOURCE + 1}))')
    host.new_macro.assert_not_called()


def _readable(folder: Path) -> list[FolderPermission]:
    return [FolderPermission(str(folder), read=True, write=False)]


def test_one_call_per_run_also_across_run_macro(tmp_path):
    (tmp_path / "inner.lua").write_text('opensak.new_macro("inner", "print(2)")\n',
                                        encoding="utf-8")
    host = MagicMock()
    with pytest.raises(MacroError, match="at most 1"):
        MacroRuntime(host, output=lambda _t: None, folder_permissions=_readable(tmp_path)).run(
            'opensak.new_macro("outer", "print(1)")\nopensak.run_macro("inner")',
            base_dir=tmp_path, macro_path=tmp_path / "outer.lua")
    # The first call stands: the code the user was meant to see is shown.
    host.new_macro.assert_called_once_with("outer", "print(1)", tmp_path / "outer.lua")


def test_each_run_may_call_it_again():
    host = MagicMock()
    runtime = MacroRuntime(host, output=lambda _t: None)
    runtime.run('opensak.new_macro("a", "print(1)")')
    runtime.run('opensak.new_macro("b", "print(2)")')
    assert [c.args[0] for c in host.new_macro.call_args_list] == ["a", "b"]


def test_nothing_is_written_so_the_run_cannot_start_it(tmp_path):
    folder = tmp_path / "macros"
    folder.mkdir()
    host = MagicMock()
    with pytest.raises(MacroError, match="from-ai"):
        MacroRuntime(host, output=lambda _t: None, folder_permissions=_readable(folder)).run(
            'opensak.new_macro("from-ai", "print(1)")\nopensak.run_macro("from-ai")',
            base_dir=folder, macro_path=folder / "caller.lua")
    assert list(folder.iterdir()) == []
    host.new_macro.assert_called_once()     # still shown once the run has ended


def test_cancelled_run_hands_nothing_over():
    host = MagicMock()
    runtime = MacroRuntime(host, output=lambda _t: None)
    host.message.side_effect = lambda *_a: runtime.cancel()
    with pytest.raises(MacroError, match="cancelled"):
        runtime.run('opensak.new_macro("x", "print(1)")\nopensak.message("stop")\n'
                    'opensak.message("never")')
    host.new_macro.assert_not_called()


def test_headless_run_fails_clearly():
    from opensak.macro.headless import HeadlessHost
    host = MagicMock(spec=HeadlessHost)     # opensak run: no editor
    with pytest.raises(MacroError, match="no user interface"):
        _run(host, 'opensak.new_macro("x", "print(1)")')


# ── Approvals ────────────────────────────────────────────────────────────────


def test_forget_unsaved_drops_only_the_unsaved_approval(tmp_path):
    macro = tmp_path / "m.lua"
    macro.write_text("print(1)", encoding="utf-8")
    db_access.approve(None, WriteApproval.SESSION, source_hash("typed"))
    db_access.approve(macro, WriteApproval.SESSION, source_hash("print(1)"))
    # Shared by every unsaved macro, whatever its code ...
    assert db_access.is_approved(None, source_hash("other code"))
    db_access.forget_unsaved()
    # ... so dropped once the editor holds code a macro handed over.
    assert not db_access.is_approved(None, source_hash("other code"))
    assert db_access.is_approved(macro, source_hash("print(1)"))


pytest.importorskip("pytestqt")


@pytest.fixture
def macros_dir(tmp_path, monkeypatch):
    d = tmp_path / "macros"
    d.mkdir()
    monkeypatch.setattr("opensak.config.get_macros_dir", lambda: d)
    return d


@pytest.fixture
def md(monkeypatch):
    from opensak.gui.dialogs import macro_dialog
    # The tests run without translations: show the values put into the texts.
    monkeypatch.setattr(macro_dialog, "tr",
                        lambda key, **kw: " ".join([key, *map(str, kw.values())]))
    # qtbot closes the dialogs after each test; an edited one would then
    # block on its modal "save changes?" question.
    monkeypatch.setattr(macro_dialog.QMessageBox, "question",
                        lambda *a, **k: macro_dialog.QMessageBox.StandardButton.Discard)
    return macro_dialog


@pytest.fixture
def make_dialog(qtbot, macros_dir, md):
    def make(host=None):
        d = md.MacroDialog(host=host or MagicMock())
        qtbot.addWidget(d)
        return d
    return make


def _answer(monkeypatch, md, name):
    ask = MagicMock(return_value=getattr(md.QMessageBox.StandardButton, name))
    monkeypatch.setattr(md.QMessageBox, "question", ask)
    return ask


def _save_to(monkeypatch, md, path) -> MagicMock:
    ask = MagicMock(return_value=(str(path), ""))
    monkeypatch.setattr(md.QFileDialog, "getSaveFileName", ask)
    return ask


class WriteHost:
    """A MacroHost that answers write questions with *answer* and counts them."""

    def __init__(self):
        self.asked = 0

    def database_name(self):
        return "TestDB"

    def clear_filter(self):
        pass

    def cache_count(self):
        return 0

    def approve_macro_write(self, macro, change=None, editing=False):
        self.asked += 1
        return WriteApproval.SESSION

    def caches_changed(self, codes, added):
        pass

    def end_macro(self):
        pass


@pytest.fixture
def database(tmp_db):
    with get_session() as s:
        if s.get(Cache, "GCN1") is None:
            s.add(Cache(gc_code="GCN1", name="New macro test", cache_type="Traditional Cache",
                        latitude=47.0, longitude=8.0))


def test_handed_over_code_is_asked_about_before_it_writes(make_dialog, database):
    """#1424 review point 1: an unsaved macro the user allowed to write
    until OpenSAK closes must not pass that on to code a macro handed to
    the editor."""
    host = WriteHost()
    d = make_dialog(host)
    d._set_text('opensak.update("GCN1", { user_sort = 1 })\n', None)
    d._run_macro(False)
    d._run_macro(False)
    assert host.asked == 1          # typed code: asked once until OpenSAK closes

    assert d.show_new_macro("from-ai", 'opensak.update("GCN1", { user_sort = 2 })\n', None)
    d._run_macro(False)
    assert host.asked == 2


def test_code_is_shown_unsaved_under_a_note(make_dialog, macros_dir):
    d = make_dialog()
    d._append_output("output of the caller")
    caller = macros_dir / "build-new-macro.lua"
    assert d.show_new_macro("from-ai", CODE, caller)
    assert d._editor.toPlainText() == CODE
    assert d.path is None
    assert d.isWindowModified()     # closing asks before it is lost
    assert "from-ai.lua" in d.windowTitle()
    assert d._origin_note.isVisibleTo(d)
    assert "build-new-macro.lua" in d._origin_note.text()
    output = d._output.toPlainText()
    assert "output of the caller" in output and "from-ai.lua" in output
    assert not list(macros_dir.iterdir())       # nothing written


def test_unsaved_changes_are_asked_about_and_cancel_drops_the_code(make_dialog, md,
                                                                   monkeypatch, macros_dir):
    d = make_dialog()
    d._set_text("-- mine\n", None)
    d._editor.insertPlainText("edited ")
    ask = _answer(monkeypatch, md, "Cancel")
    assert not d.show_new_macro("from-ai", CODE, macros_dir / "caller.lua")
    ask.assert_called_once()
    assert d._editor.toPlainText() == "edited -- mine\n"
    assert not d._origin_note.isVisibleTo(d)
    output = d._output.toPlainText()
    assert "caller.lua" in output and "from-ai.lua" in output


def test_cancel_keeps_the_unsaved_approval(make_dialog, md, monkeypatch):
    db_access.approve(None, WriteApproval.SESSION, source_hash("typed"))
    d = make_dialog()
    d._editor.insertPlainText("edited")
    _answer(monkeypatch, md, "Cancel")
    d.show_new_macro("from-ai", CODE, None)
    assert db_access.is_approved(None, source_hash("typed"))


def test_save_as_suggests_a_free_name(make_dialog, md, monkeypatch, macros_dir):
    (macros_dir / "from-ai.lua").write_text("-- older\n", encoding="utf-8")
    (macros_dir / "from-ai-2.lua").write_text("-- older\n", encoding="utf-8")
    d = make_dialog()
    d.show_new_macro("from-ai", CODE, None)
    ask = _save_to(monkeypatch, md, macros_dir / "from-ai-3.lua")
    assert d._save()
    assert Path(ask.call_args.args[2]) == macros_dir / "from-ai-3.lua"
    assert (macros_dir / "from-ai-3.lua").read_text(encoding="utf-8") == CODE
    assert (macros_dir / "from-ai.lua").read_text(encoding="utf-8") == "-- older\n"
    assert not d._origin_note.isVisibleTo(d)
    assert "from-ai-3.lua" in d.windowTitle()


def test_saving_over_an_approved_macro_does_not_take_its_approval(make_dialog, md,
                                                                  monkeypatch, macros_dir):
    """#1424 review point 3: the user may still pick an existing file in
    Save As; the new code must not inherit what that macro was allowed."""
    target = macros_dir / "approved.lua"
    target.write_text("print('old')\n", encoding="utf-8")
    old = source_hash("print('old')\n")
    db_access.approve(target, WriteApproval.ALWAYS, old)
    assert db_access.is_approved(target, old)

    d = make_dialog()
    d.show_new_macro("from-ai", CODE, None)
    _save_to(monkeypatch, md, target)
    assert d._save()
    new = source_hash(CODE)
    assert not db_access.is_approved(target, new, d._edited_from)
    assert db_access.current_approval(target, new, d._edited_from) is None


def test_free_macro_name(tmp_path, md):
    assert md.free_macro_name(tmp_path, "x") == tmp_path / "x.lua"
    (tmp_path / "x.lua").touch()
    assert md.free_macro_name(tmp_path, "x") == tmp_path / "x-2.lua"


def test_main_window_shows_the_code_once_back_in_the_event_loop(qtbot):
    from opensak.gui.mainwindow import MainWindow
    window = MagicMock()
    MainWindow.new_macro(window, "from-ai", CODE, None)
    window._show_new_macro.assert_not_called()
    qtbot.waitUntil(lambda: window._show_new_macro.called, timeout=1000)
    window._show_new_macro.assert_called_once_with("from-ai", CODE, None)
