"""tests/unit-tests/test_import_decode_html_1415.py — issue #1415, step 12:
GSAK's "Decode HTML entities" for the GPX import.

Some sources encode the name, placed by and owner twice, so the XML parser
leaves one level of HTML entities (``Fish &amp; Chips``). With the option
on, they are decoded (``Fish & Chips``). Off by default: an import never
did it. Descriptions are HTML anyway and stay as they are.
"""

from pathlib import Path
from typing import Any

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache
from opensak.importer import import_gpx, import_zip
from opensak.importer.gpx_import_settings import (
    GpxImportOptions, GpxImportProfile, GpxImportSettings,
)
from tests.data import SAMPLE_GPX, make_zip, write_gpx

# As written in the file; the XML parser makes one level of it go away.
ENCODED_NAME = "Fish &amp;amp; Chips &amp;#39;n&amp;#39; Caf&amp;eacute;"
ENCODED_OWNER = "Tom &amp;amp; Jerry"


def _encoded(name: str = ENCODED_NAME) -> str:
    return (SAMPLE_GPX
            .replace("<groundspeak:name>Test Traditional</groundspeak:name>",
                     f"<groundspeak:name>{name}</groundspeak:name>")
            .replace("<groundspeak:placed_by>TestOwner</groundspeak:placed_by>",
                     f"<groundspeak:placed_by>{ENCODED_OWNER}</groundspeak:placed_by>")
            .replace('<groundspeak:owner id="12345">TestOwner</groundspeak:owner>',
                     f'<groundspeak:owner id="12345">{ENCODED_OWNER}</groundspeak:owner>'))


@pytest.fixture(autouse=True)
def _no_geocoding(monkeypatch, tmp_path):
    import tempfile
    from opensak.utils import flags
    monkeypatch.setattr(flags, "reverse_geocoding", False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


@pytest.fixture
def db(tmp_path) -> Path:
    path = tmp_path / "html1415.db"
    init_db(db_path=path)
    return path


def _import(tmp_path, content: str, options=None):
    gpx = write_gpx(tmp_path, "pq.gpx", content)
    with get_session() as s:
        return import_gpx(gpx, s, options=options)


def _names(gc_code: str = "GC12345") -> tuple[str, str | None, str | None]:
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code=gc_code).one()
        return c.name, c.placed_by, c.owner_name


# ── Settings ────────────────────────────────────────────────────────────────

def test_default_off():
    assert GpxImportOptions().decode_html is False
    assert GpxImportSettings.from_dict({"files": []}).options.decode_html is False


def test_round_trip(tmp_path):
    settings = GpxImportSettings(options=GpxImportOptions(decode_html=True))
    GpxImportProfile("H", settings).save(tmp_path)
    assert GpxImportProfile.load(tmp_path / "H.json").settings == settings


# ── Import ──────────────────────────────────────────────────────────────────

def test_off_keeps_the_entities(db, tmp_path):
    _import(tmp_path, _encoded())
    assert _names() == ("Fish &amp; Chips &#39;n&#39; Caf&eacute;",
                        "Tom &amp; Jerry", "Tom &amp; Jerry")


def test_on_decodes_name_placed_by_and_owner(db, tmp_path):
    _import(tmp_path, _encoded(), options=GpxImportOptions(decode_html=True))
    assert _names() == ("Fish & Chips 'n' Café", "Tom & Jerry", "Tom & Jerry")


def test_on_leaves_plain_names_alone(db, tmp_path):
    _import(tmp_path, SAMPLE_GPX, options=GpxImportOptions(decode_html=True))
    assert _names() == ("Test Traditional", "TestOwner", "TestOwner")
    assert _names("GC99999") == ("Mystery Cache", "Puzzler", "Puzzler")


def test_on_decodes_on_update_too(db, tmp_path):
    _import(tmp_path, _encoded())
    result = _import(tmp_path, _encoded(), options=GpxImportOptions(decode_html=True))
    assert result.updated == 2
    assert _names()[0] == "Fish & Chips 'n' Café"


def test_on_keeps_the_html_description(db, tmp_path):
    _import(tmp_path, _encoded(), options=GpxImportOptions(decode_html=True))
    with get_session() as s:
        c = s.query(Cache).filter_by(gc_code="GC12345").one()
        assert c.long_description == "<p>A longer description.</p>"


def test_a_name_of_only_blanks_falls_back_to_the_code(db, tmp_path):
    _import(tmp_path, _encoded("&amp;#32;"), options=GpxImportOptions(decode_html=True))
    assert _names()[0] == "GC12345"


def test_locked_name_is_not_changed(db, tmp_path):
    _import(tmp_path, _encoded())
    _import(tmp_path, _encoded(), options=GpxImportOptions(decode_html=True,
                                                           locked_fields=("name",)))
    assert _names() == ("Fish &amp; Chips &#39;n&#39; Caf&eacute;",
                        "Tom & Jerry", "Tom & Jerry")


def test_on_in_a_zip(db, tmp_path):
    zip_path = make_zip(tmp_path, "pq.zip", {"pq.gpx": _encoded()})
    with get_session() as s:
        import_zip(zip_path, s, options=GpxImportOptions(decode_html=True))
    assert _names()[0] == "Fish & Chips 'n' Café"


# ── Command line, Lua ───────────────────────────────────────────────────────

def test_cli_decode_html(tmp_path):
    from opensak import cli
    from opensak.db.database import session_for
    from opensak.db.manager import get_db_manager
    manager = get_db_manager()
    manager.ensure_active_initialised()
    nightly = manager.new_database("Nightly")
    gpx = write_gpx(tmp_path, "a.gpx", _encoded())
    assert cli.main(["import", "gpx", str(gpx), "--db", str(nightly.path),
                     "--decode-html", "--location-fields", "none", "--quiet"]) == 0
    with session_for(nightly.path) as s:
        assert s.query(Cache).filter_by(gc_code="GC12345").one().name \
            == "Fish & Chips 'n' Café"
    assert cli.parse_args(["import", "gpx", "a.gpx", "--db", "N"]).decode_html is False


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


def _lua(source: str, folder: Path) -> None:
    from opensak.macro import FolderPermission, MacroRuntime
    host: Any = _Host()
    MacroRuntime(host, output=lambda _line: None,
                 folder_permissions=[FolderPermission(str(folder), read=True, write=False)],
                 import_settings_dir=folder / "import_settings").run(
        source, chunk_name="m.lua", base_dir=folder)


def test_lua_decode_html(tmp_path):
    from opensak.db.manager import get_db_manager
    get_db_manager().ensure_active_initialised()
    write_gpx(tmp_path, "a.gpx", _encoded())
    _lua('opensak.import_gpx("a.gpx", { quiet = true, decode_html = true })', tmp_path)
    assert _names()[0] == "Fish & Chips 'n' Café"


def test_lua_bad_decode_html(tmp_path):
    from opensak.db.manager import get_db_manager
    from opensak.macro import MacroError
    get_db_manager().ensure_active_initialised()
    write_gpx(tmp_path, "a.gpx", SAMPLE_GPX)
    with pytest.raises(MacroError, match="decode_html must be true or false"):
        _lua('opensak.import_gpx("a.gpx", { decode_html = 1 })', tmp_path)


# ── Dialog ──────────────────────────────────────────────────────────────────

def test_dialog_check_box(qtbot, monkeypatch):
    pytest.importorskip("pytestqt")
    from types import SimpleNamespace
    from opensak.gui.dialogs.import_dialog import ImportDialog
    mgr = SimpleNamespace(active_path=Path("/active.db"), databases=[
        SimpleNamespace(name="Active", path=Path("/active.db"))])
    monkeypatch.setattr("opensak.db.manager.get_db_manager", lambda: mgr)
    monkeypatch.setattr(GpxImportProfile, "load_last_used",
                        classmethod(lambda cls, profiles_dir=None: GpxImportSettings()))
    dlg = ImportDialog()
    qtbot.addWidget(dlg)
    assert dlg._collect_options().decode_html is False
    dlg._apply_settings(GpxImportSettings(options=GpxImportOptions(decode_html=True)))
    assert dlg._chk_decode_html.isChecked()
    assert dlg._collect_options().decode_html is True
