"""tests/unit-tests/test_macro_zip_files_1404.py — opensak.zip_files()
(#1404): a ZIP of files the macro may read and of texts, e.g. a GSAK
backup of the macro's own database for CacheDB (#1401). The target is
written like every other macro file (folder permission, temporary file),
archive names can never point outside the folder the ZIP is unpacked
into, and no file goes in that the macro could not read itself."""

import os
import sqlite3
import zipfile
from pathlib import Path
from typing import cast

import pytest

from opensak.importer.gsak_importer import list_gsak_backup
from opensak.macro import FolderApproval, FolderPermission, MacroError, MacroRuntime
from opensak.macro.headless import HeadlessHost
from opensak.macro.permissions import resolve_path
from opensak.macro.runtime import API, API_VERSION, MacroHost


class FakeHost:
    def __init__(self, approval=FolderApproval.DENY):
        self.approval = approval
        self.asked: list[tuple[Path, bool]] = []
        self.kept_alive = 0
        self.on_keep_alive = None

    def end_macro(self):
        pass

    def approve_folder(self, target, folder, write, macro=None):
        self.asked.append((folder, write))
        return self.approval

    def keep_alive(self):
        self.kept_alive += 1
        if self.on_keep_alive is not None:
            self.on_keep_alive()

    def __getattr__(self, name):
        # Bound into the opensak table at every run, never called here.
        return lambda *args: None


@pytest.fixture(autouse=True)
def own_temp_dir(tmp_path, monkeypatch):
    import tempfile

    folder = tmp_path / "systemp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture(autouse=True)
def macros_dir(tmp_path, monkeypatch):
    d = tmp_path / "install" / "macros"
    d.mkdir(parents=True)
    monkeypatch.setattr("opensak.config.get_macros_dir", lambda: d)
    return d


@pytest.fixture
def src(tmp_path):
    """A folder macros may only read, with a GPX file in it."""
    folder = tmp_path / "src"
    folder.mkdir()
    (folder / "pq.gpx").write_bytes(b"<gpx>caches</gpx>")
    return folder


@pytest.fixture
def out(tmp_path):
    """A folder macros may write."""
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def _p(path: Path) -> str:
    return str(path).replace("\\", "/")


def _perms(src: Path, out: Path):
    return [FolderPermission(str(src), read=True, write=False),
            FolderPermission(str(out), read=True, write=True)]


def _run(source, permissions, host=None, **kwargs):
    lines: list[str] = []
    MacroRuntime(host or FakeHost(), output=lines.append,
                 folder_permissions=permissions).run(source, **kwargs)
    return lines


def _names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        return zf.namelist()


# ── What goes into the ZIP ───────────────────────────────────────────────────

def test_files_and_texts_under_nested_names(src, out):
    lines = _run(f"""
        print(opensak.zip_files("{_p(out / "backup.zip")}", {{
            {{ path = "{_p(src / "pq.gpx")}", name = "Found/pq.gpx" }},
            {{ text = "Valid GSAK Backup", name = "GSAKValid.txt" }},
            {{ text = "Zürich\\n", name = "Ordner/GsakData.txt" }},
        }}))
    """, _perms(src, out))
    zip_file = out / "backup.zip"
    assert lines == [str(resolve_path(zip_file))]
    with zipfile.ZipFile(zip_file) as zf:
        assert zf.testzip() is None
        assert zf.namelist() == ["Found/pq.gpx", "GSAKValid.txt", "Ordner/GsakData.txt"]
        assert zf.read("Found/pq.gpx") == b"<gpx>caches</gpx>"
        assert zf.read("GSAKValid.txt") == b"Valid GSAK Backup"
        assert zf.read("Ordner/GsakData.txt") == "Zürich\n".encode("utf-8")
        assert {i.compress_type for i in zf.infolist()} == {zipfile.ZIP_DEFLATED}
    # Nothing but the ZIP: the temporary file is gone.
    assert list(out.iterdir()) == [zip_file]


def test_backslashes_and_non_ascii_names(src, out):
    _run(f"""
        opensak.zip_files("{_p(out / "a.zip")}", {{
            {{ path = "{_p(src / "pq.gpx")}", name = "Zürich\\\\pq.gpx" }},
        }})
    """, _perms(src, out))
    with zipfile.ZipFile(out / "a.zip") as zf:
        [info] = zf.infolist()
        assert info.filename == "Zürich/pq.gpx"
        assert info.flag_bits & 0x800      # the name is marked as UTF-8


def test_relative_paths_are_resolved_against_the_macro_folder(src, out):
    (out / "notes.txt").write_text("hello", encoding="utf-8")
    _run('opensak.zip_files("notes.zip", { { path = "notes.txt", name = "notes.txt" } })',
         _perms(src, out), base_dir=out)
    with zipfile.ZipFile(out / "notes.zip") as zf:
        assert zf.read("notes.txt") == b"hello"


def test_an_existing_target_is_kept_unless_overwrite(src, out):
    target = out / "a.zip"
    target.write_bytes(b"old")
    entries = '{ { text = "new", name = "new.txt" } }'
    with pytest.raises(MacroError, match="exists — pass { overwrite = true }"):
        _run(f'opensak.zip_files("{_p(target)}", {entries})', _perms(src, out))
    with pytest.raises(MacroError, match="exists"):
        _run(f'opensak.zip_files("{_p(target)}", {entries}, {{ overwrite = false }})',
             _perms(src, out))
    assert target.read_bytes() == b"old"
    _run(f'opensak.zip_files("{_p(target)}", {entries}, {{ overwrite = true }})',
         _perms(src, out))
    assert _names(target) == ["new.txt"]


def test_a_large_file_is_copied_piece_by_piece(src, out, monkeypatch):
    monkeypatch.setattr("opensak.macro.runtime.ZIP_CHUNK_BYTES", 4096)
    monkeypatch.setattr("opensak.macro.runtime.KEEP_ALIVE_INTERVAL_S", 0)
    data = os.urandom(200 * 1024)
    (src / "big.gpx").write_bytes(data)
    host = FakeHost()
    _run(f'opensak.zip_files("{_p(out / "big.zip")}", '
         f'{{ {{ path = "{_p(src / "big.gpx")}", name = "big.gpx" }} }})',
         _perms(src, out), host)
    with zipfile.ZipFile(out / "big.zip") as zf:
        assert zf.read("big.gpx") == data
    # The windows were kept painting between the pieces (#1398).
    assert host.kept_alive >= 200 * 1024 // 4096


def test_cancelled_while_zipping_leaves_the_old_target(src, out, monkeypatch):
    monkeypatch.setattr("opensak.macro.runtime.ZIP_CHUNK_BYTES", 1024)
    monkeypatch.setattr("opensak.macro.runtime.KEEP_ALIVE_INTERVAL_S", 0)
    (src / "big.gpx").write_bytes(os.urandom(64 * 1024))
    target = out / "a.zip"
    target.write_bytes(b"old")
    host = FakeHost()
    runtime = MacroRuntime(host, output=lambda line: None,
                           folder_permissions=_perms(src, out))
    host.on_keep_alive = runtime.cancel
    with pytest.raises(MacroError, match="cancelled"):
        runtime.run(f'opensak.zip_files("{_p(target)}", '
                    f'{{ {{ path = "{_p(src / "big.gpx")}", name = "big.gpx" }} }}, '
                    '{ overwrite = true })')
    assert target.read_bytes() == b"old"
    assert list(out.iterdir()) == [target]      # no half-written temporary file


# ── Names in the archive ─────────────────────────────────────────────────────

@pytest.mark.parametrize("name", [
    "../x.txt", "a/../../x.txt", "..", "/x.txt", "\\\\x.txt", "C:\\\\x.txt", "C:x.txt",
    "a//b.txt", "a/", "./x.txt", "", "a\\0b.txt", "a\\nb.txt",
])
def test_unsafe_names_are_refused_before_anything_is_asked(src, out, name):
    host = FakeHost(FolderApproval.ONCE)
    with pytest.raises(MacroError, match="name"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
             f'{{ {{ text = "x", name = "{name}" }} }})', [], host)
    assert host.asked == [] and list(out.iterdir()) == []


def test_a_name_used_twice_is_refused(src, out):
    with pytest.raises(MacroError, match="used twice"):
        _run(f"""
            opensak.zip_files("{_p(out / "a.zip")}", {{
                {{ text = "1", name = "Found/a.txt" }},
                {{ text = "2", name = "found\\\\A.TXT" }},
            }})
        """, _perms(src, out))
    assert list(out.iterdir()) == []


# ── Permissions ──────────────────────────────────────────────────────────────

def test_the_source_needs_read_permission(src, out):
    host = FakeHost(FolderApproval.DENY)
    with pytest.raises(MacroError, match="denied by the user"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
             f'{{ {{ path = "{_p(src / "pq.gpx")}", name = "pq.gpx" }} }})',
             [FolderPermission(str(out), read=True, write=True)], host)
    # Asked about the source only, before the target's folder.
    assert host.asked == [(resolve_path(src), False)]
    assert list(out.iterdir()) == []


def test_the_target_needs_write_permission(src, out):
    host = FakeHost(FolderApproval.DENY)
    with pytest.raises(MacroError, match="denied by the user"):
        _run(f'opensak.zip_files("{_p(src / "a.zip")}", '
             f'{{ {{ path = "{_p(src / "pq.gpx")}", name = "pq.gpx" }} }})',
             _perms(src, out), host)
    assert host.asked == [(resolve_path(src), True)]
    assert not (src / "a.zip").exists()


def test_an_approved_folder_is_asked_about_once(src, out):
    host = FakeHost(FolderApproval.ONCE)
    _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
         f'{{ {{ path = "{_p(src / "pq.gpx")}", name = "pq.gpx" }} }})', [], host)
    assert host.asked == [(resolve_path(src), False), (resolve_path(out), True)]
    assert _names(out / "a.zip") == ["pq.gpx"]


@pytest.mark.parametrize("name", ["a.txt", "a.zip.bat", "a"])
def test_only_a_zip_file_is_written(src, out, name):
    host = FakeHost(FolderApproval.ONCE)
    with pytest.raises(MacroError, match="only these file types can be written: .zip"):
        _run(f'opensak.zip_files("{_p(out / name)}", {{ {{ text = "x", name = "x.txt" }} }})',
             _perms(src, out), host)
    assert host.asked == [] and list(out.iterdir()) == []


def test_another_database_is_refused(src, out):
    db = src / "sqlite.db3"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    conn.close()
    with pytest.raises(MacroError, match="database file.*only the macro's own database"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
             f'{{ {{ path = "{_p(db)}", name = "Found/sqlite.db3" }} }})', _perms(src, out))
    assert list(out.iterdir()) == []


def test_opensak_settings_are_refused(src, out, tmp_path):
    (src / "opensak.json").write_text("{}", encoding="utf-8")
    with pytest.raises(MacroError, match="settings file"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
             f'{{ {{ path = "{_p(src / "opensak.json")}", name = "x.json" }} }})',
             _perms(src, out))


# ── The macro's own database: a GSAK backup (#1401) ──────────────────────────

GSAK_BACKUP = """
    local db = opensak.macro_db()
    opensak.sql("CREATE TABLE IF NOT EXISTS macro.Caches (Code TEXT PRIMARY KEY)")
    opensak.sql("INSERT OR REPLACE INTO macro.Caches VALUES ('GCZIP1')")
    print(opensak.zip_files("Found.zip", {
        { path = db, name = "Found/sqlite.db3" },
        { text = "Valid GSAK Backup", name = "GSAKValid.txt" },
        { text = "Found\\n", name = "GsakData.txt" },
    }, { overwrite = true }))
"""


def test_the_macros_own_database_goes_into_a_gsak_backup(tmp_db, out, tmp_path):
    lines = _run(GSAK_BACKUP, [FolderPermission(str(out), read=True, write=True)],
                 chunk_name="cachedb.lua", base_dir=out)
    zip_file = out / "Found.zip"
    assert lines[-1] == str(resolve_path(zip_file))
    with zipfile.ZipFile(zip_file) as zf:
        assert zf.namelist() == ["Found/sqlite.db3", "GSAKValid.txt", "GsakData.txt"]
        assert zf.read("GSAKValid.txt") == b"Valid GSAK Backup"
        assert zf.read("GsakData.txt") == b"Found\n"
        unpacked = tmp_path / "unpacked"
        zf.extractall(unpacked)
    conn = sqlite3.connect(unpacked / "Found" / "sqlite.db3")
    try:
        assert conn.execute("SELECT Code FROM Caches").fetchall() == [("GCZIP1",)]
    finally:
        conn.close()
    # OpenSAK's own GSAK import reads it as a GSAK backup, like CacheDB.
    backup = list_gsak_backup(zip_file)
    assert [(d.name, d.size) for d in backup.databases] == [
        ("Found", (unpacked / "Found" / "sqlite.db3").stat().st_size)]


def test_the_macros_database_is_not_zipped_inside_a_transaction(tmp_db, out):
    with pytest.raises(MacroError, match="inside opensak.transaction"):
        _run("""
            local db = opensak.macro_db()
            opensak.transaction(function()
                opensak.zip_files("a.zip", { { path = db, name = "sqlite.db3" } })
            end)
        """, [FolderPermission(str(out), read=True, write=True)],
             chunk_name="cachedb.lua", base_dir=out)
    assert not (out / "a.zip").exists()


def test_works_without_a_window(tmp_db, out):
    lines: list[str] = []
    host = HeadlessHost(output=lines.append, status=lines.append)
    runtime = MacroRuntime(cast(MacroHost, host), output=lines.append,
                           folder_permissions=[FolderPermission(str(out), read=True,
                                                                write=True)])
    host.set_stop(runtime.stop_run)
    assert runtime.run(GSAK_BACKUP, chunk_name="cachedb.lua", base_dir=out) == 0
    assert _names(out / "Found.zip") == ["Found/sqlite.db3", "GSAKValid.txt", "GsakData.txt"]


# ── Bad arguments ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("call, message", [
    ('opensak.zip_files()', "expects a target ZIP file path"),
    ('opensak.zip_files(T)', "entries must be a list of tables"),
    ('opensak.zip_files(T, {})', "entries must be a list of tables"),
    ('opensak.zip_files(T, "x")', "entries must be a list of tables"),
    ('opensak.zip_files(T, { name = "x.txt", text = "x" })', "entries must be a list"),
    ('opensak.zip_files(T, { "x" })', "entry 1 must be a table"),
    ('opensak.zip_files(T, { { name = "x.txt", text = "x", mode = 1 } })', "entry 1 must be"),
    ('opensak.zip_files(T, { { name = "x.txt" } })', "needs either path or text, not neither"),
    ('opensak.zip_files(T, { { name = "x.txt", text = "x", path = "y" } })', "not both"),
    ('opensak.zip_files(T, { { text = "x" } })', "entry 1 needs a name"),
    ('opensak.zip_files(T, { { name = "x.txt", text = 5 } })', "text must be a string"),
    ('opensak.zip_files(T, { { name = "x.txt", path = "" } })', "path must be a file path"),
    ('opensak.zip_files(T, { { name = "x.txt", text = "x" } }, { overwrite = 1 })',
     "overwrite must be true or false"),
    ('opensak.zip_files(T, { { name = "x.txt", text = "x" } }, { replace = true })',
     "unknown option"),
])
def test_bad_arguments(src, out, call, message):
    with pytest.raises(MacroError, match=message):
        _run(f'local T = "{_p(out / "a.zip")}"\n{call}', _perms(src, out))
    assert list(out.iterdir()) == []


def test_a_missing_file_or_a_folder(src, out):
    with pytest.raises(MacroError, match="entry 2: file not found"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", {{ {{ text = "x", name = "x.txt" }}, '
             f'{{ path = "{_p(src / "nope.gpx")}", name = "nope.gpx" }} }})', _perms(src, out))
    with pytest.raises(MacroError, match="is a folder"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
             f'{{ {{ path = "{_p(src)}", name = "src" }} }})', _perms(src, out))
    assert list(out.iterdir()) == []


def test_limits(src, out, monkeypatch):
    monkeypatch.setattr("opensak.macro.runtime.MAX_ZIP_BYTES", 10)
    with pytest.raises(MacroError, match="larger than"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", '
             f'{{ {{ path = "{_p(src / "pq.gpx")}", name = "pq.gpx" }} }})', _perms(src, out))
    monkeypatch.setattr("opensak.macro.runtime.MAX_ZIP_ENTRIES", 1)
    with pytest.raises(MacroError, match="at most 1 entries"):
        _run(f'opensak.zip_files("{_p(out / "a.zip")}", {{ {{ text = "1", name = "1.txt" }}, '
             '{ text = "2", name = "2.txt" } })', _perms(src, out))
    assert list(out.iterdir()) == []


def test_is_api_6():
    func = next(f for f in API if f.name == "zip_files")
    assert func.since == 6 == API_VERSION
