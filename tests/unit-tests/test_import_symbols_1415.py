"""tests/unit-tests/test_import_symbols_1415.py — issue #1415, step 11:
GSAK's "Found symbol" and "Update symbol" for the GPX import.

- found_symbol (default "Geocache Found", the Pocket Query convention): the
  waypoint <sym> that marks a cache as found by me, case and blanks
  ignored. Another symbol replaces it; an empty one means the default.
- update_symbol (default on, what an import always did, #1140): off = a
  cache already in the database keeps its stored symbol; new caches get
  the file's.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache
from opensak.importer import import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    FOUND_SYMBOL, GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, make_zip, write_gpx


def _with_sym(sym: str) -> str:
    """SAMPLE_GPX with GC12345's <sym> set to *sym* (GC99999 keeps "Geocache")."""
    return SAMPLE_GPX.replace("<sym>Geocache</sym>", f"<sym>{sym}</sym>", 1)


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "sym1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str, options=None):
    gpx = write_gpx(tmp_path, "pq.gpx", content)
    with get_session() as s:
        return import_gpx(gpx, s, options=options)


def _cache(gc_code: str = "GC12345") -> tuple[bool, str | None]:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code=gc_code).one()
        return bool(c.found), c.symbol


# ── Settings ────────────────────────────────────────────────────────────────

def test_defaults():
    options = GpxImportOptions()
    assert (options.found_symbol, options.update_symbol) == (FOUND_SYMBOL, True)
    old = GpxImportSettings.from_dict({"files": []}).options
    assert (old.found_symbol, old.update_symbol) == (FOUND_SYMBOL, True)


def test_round_trip(tmp_path):
    settings = GpxImportSettings(options=GpxImportOptions(found_symbol="Found It",
                                                          update_symbol=False))
    GpxImportProfile("S", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "S.json").settings == settings


@pytest.mark.parametrize("value", ["", "   ", None, 3, ["x"]])
def test_invalid_found_symbol_falls_back(value):
    assert GpxImportOptions.from_dict({"found_symbol": value}).found_symbol == FOUND_SYMBOL


def test_found_symbol_is_stripped():
    assert GpxImportOptions.from_dict({"found_symbol": "  Found It "}).found_symbol \
        == "Found It"


@pytest.mark.parametrize("value", ["no", 0, None])
def test_invalid_update_symbol_falls_back(value):
    assert GpxImportOptions.from_dict({"update_symbol": value}).update_symbol is True


# ── Found symbol ────────────────────────────────────────────────────────────

def test_default_symbol_marks_found(db, tmp_path):
    _import(tmp_path, _with_sym("Geocache Found"))
    assert _cache()[0] is True
    assert _cache("GC99999")[0] is False


def test_other_symbol_marks_found_when_chosen(db, tmp_path):
    _import(tmp_path, _with_sym("Found It"),
            options=GpxImportOptions(found_symbol="found it"))
    assert _cache()[0] is True
    assert _cache("GC99999")[0] is False


def test_other_symbol_is_not_found_by_default(db, tmp_path):
    _import(tmp_path, _with_sym("Found It"))
    assert _cache()[0] is False


def test_chosen_symbol_replaces_the_default(db, tmp_path):
    _import(tmp_path, _with_sym("Geocache Found"),
            options=GpxImportOptions(found_symbol="Found It"))
    assert _cache()[0] is False


def test_empty_symbol_means_the_default(db, tmp_path):
    # The dataclass itself takes "" — the importer still uses the default.
    _import(tmp_path, _with_sym("Geocache Found"), options=GpxImportOptions(found_symbol=""))
    assert _cache()[0] is True


def test_type_found_still_counts(db, tmp_path):
    # GSAK's own <type>…|Found</type> doesn't depend on the symbol.
    content = SAMPLE_GPX.replace("<type>Geocache|Traditional Cache</type>",
                                 "<type>Geocache|Traditional Cache|Found</type>", 1)
    _import(tmp_path, content, options=GpxImportOptions(found_symbol="Found It"))
    assert _cache()[0] is True


def test_found_symbol_in_a_zip(db, tmp_path):
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": _with_sym("Found It")})
    with get_session() as s:
        result = import_zip(zip_path, s, options=GpxImportOptions(found_symbol="Found It"))
    assert result.created == 2
    assert _cache()[0] is True


# ── Update symbol ───────────────────────────────────────────────────────────

def test_update_symbol_on_replaces_it(db, tmp_path):
    _import(tmp_path, SAMPLE_GPX)
    _import(tmp_path, _with_sym("Multi-cache"))
    assert _cache()[1] == "Multi-cache"


def test_update_symbol_off_keeps_the_stored_one(db, tmp_path):
    _import(tmp_path, SAMPLE_GPX)
    result = _import(tmp_path, _with_sym("Multi-cache").replace(
        "Test Traditional</groundspeak:name>", "Renamed</groundspeak:name>"),
        options=GpxImportOptions(update_symbol=False))
    assert result.updated == 2
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        assert (c.symbol, c.name) == ("Geocache", "Renamed")


def test_update_symbol_off_new_caches_get_the_files(db, tmp_path):
    _import(tmp_path, _with_sym("Multi-cache"), options=GpxImportOptions(update_symbol=False))
    assert _cache()[1] == "Multi-cache"


def test_update_symbol_off_still_detects_found(db, tmp_path):
    _import(tmp_path, SAMPLE_GPX)
    _import(tmp_path, _with_sym("Geocache Found"), options=GpxImportOptions(update_symbol=False))
    assert _cache() == (True, "Geocache")


def test_update_symbol_off_in_a_zip(db, tmp_path):
    _import(tmp_path, SAMPLE_GPX)
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": _with_sym("Multi-cache")})
    with get_session() as s:
        import_zip(zip_path, s, options=GpxImportOptions(update_symbol=False))
    assert _cache()[1] == "Geocache"


# ── Command line ────────────────────────────────────────────────────────────

def test_cli_symbols(capsys, tmp_path):
    from opensak import cli
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", _with_sym("Found It"))
    code = cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--found-symbol", "Found It", "--keep-symbol",
                     "--location-fields", "none", "--json"])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["created"] == 2
    from opensak.db.database import session_for
    with session_for(nightly.path) as s:
        assert s.query(Cache).filter_by(gc_code="GC12345").one().found


def test_cli_defaults():
    from opensak import cli
    args = cli.parse_args(["import", "gpx", "a.gpx", "--db", "N"])
    assert (args.found_symbol, args.keep_symbol) == (FOUND_SYMBOL, False)


# ── Lua ─────────────────────────────────────────────────────────────────────

class _Host:
    def database_name(self):
        return "Default"

    def clear_filter(self):
        pass

    def cache_count(self):
        return 0

    def database_list_changed(self):
        pass

    def caches_removed(self):
        pass

    def approve_macro_write(self, macro, change=None, editing=False):
        from opensak.macro import WriteApproval
        return WriteApproval.SESSION

    def approve_folder(self, target, folder, write, macro=None):
        from opensak.macro.runtime import FolderApproval
        return FolderApproval.ONCE

    def caches_changed(self, codes, added):
        pass

    def end_macro(self):
        pass


def _lua(source: str, folder: Path) -> list[str]:
    from opensak.macro import FolderPermission, MacroRuntime
    out: list[str] = []
    host: Any = _Host()
    MacroRuntime(host, output=out.append,
                 folder_permissions=[FolderPermission(str(folder), read=True, write=False)],
                 import_settings_dir=folder / "import_settings").run(
        source, chunk_name="m.lua", base_dir=folder)
    return out


@pytest.fixture
def active():
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    return manager.active


def _active_cache() -> tuple[bool, str | None]:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        return bool(c.found), c.symbol


def test_lua_found_symbol(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", _with_sym("Found It"))
    _lua('opensak.import_gpx("a.gpx", { quiet = true, found_symbol = "Found It" })', tmp_path)
    assert _active_cache()[0] is True


def test_lua_takes_update_symbol_of_a_setting_and_the_table_replaces_it(active, tmp_path):
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    _lua('opensak.import_gpx("a.gpx", { quiet = true })', tmp_path)
    gpx = write_gpx(tmp_path, "b.gpx", _with_sym("Multi-cache"))
    GpxImportProfile("KeepSym", GpxImportSettings(
        files=[str(gpx)], options=GpxImportOptions(update_symbol=False))).save(
        tmp_path / "import_settings")
    _lua('opensak.import_gpx("KeepSym", { quiet = true })', tmp_path)
    assert _active_cache()[1] == "Geocache"
    _lua('opensak.import_gpx("KeepSym", { quiet = true, update_symbol = true })', tmp_path)
    assert _active_cache()[1] == "Multi-cache"


@pytest.mark.parametrize("value, message", [
    ('""', "found_symbol must be a symbol name"),
    ("3", "found_symbol must be a symbol name"),
    ('"yes"', "update_symbol must be true or false"),
])
def test_lua_bad_values(active, tmp_path, value, message):
    from opensak.macro import MacroError
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    key = "update_symbol" if "update" in message else "found_symbol"
    with pytest.raises(MacroError, match=message):
        _lua(f'opensak.import_gpx("a.gpx", {{ {key} = {value} }})', tmp_path)


# ── Dialog ──────────────────────────────────────────────────────────────────

@pytest.fixture
def dlg(qtbot, monkeypatch):
    pytest.importorskip("pytestqt")
    from types import SimpleNamespace
    from opensak.gui.dialogs.import_dialog import ImportDialog
    mgr = SimpleNamespace(active_path=Path("/active.db"), databases=[
        SimpleNamespace(name="Active", path=Path("/active.db"))])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    d = ImportDialog()
    qtbot.addWidget(d)
    return d


def test_dialog_defaults(dlg):
    assert dlg._found_symbol_edit.text() == FOUND_SYMBOL
    assert dlg._chk_update_symbol.isChecked()
    options = dlg._collect_options()
    assert (options.found_symbol, options.update_symbol) == (FOUND_SYMBOL, True)


def test_dialog_round_trip(dlg):
    dlg._apply_settings(GpxImportSettings(options=GpxImportOptions(
        found_symbol="Found It", update_symbol=False)))
    assert dlg._found_symbol_edit.text() == "Found It"
    options = dlg._collect_options()
    assert (options.found_symbol, options.update_symbol) == ("Found It", False)


def test_dialog_empty_symbol_is_the_default(dlg):
    dlg._found_symbol_edit.setText("   ")
    assert dlg._collect_options().found_symbol == FOUND_SYMBOL
