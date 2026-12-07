"""tests/unit-tests/test_macro_install_blocked_1457.py — installing macros when
security software refuses a file (#1457).

Norton's Ransomware Protection refused OpenSAK renaming the downloaded
temporary file into a ``.png`` (WinError 5). The macro file and README were
written, but the install was never recorded, so the macro did not show as
installed. Covers:

- _write_atomic(): retries the rename, then writes the file directly, and
  raises the rename's error only if that is refused too — never leaving a
  temporary file behind;
- install(): writes the macro file first, records the macro even when an
  extra file (image, README) cannot be written, and reports that file;
  fails as before when the macro file itself cannot be written;
- the Macro manager: says the macro was installed without those files, and
  points at security software when the error is a PermissionError.

No network: downloads go through a fake fetcher. The refusals are simulated
by patching os.replace() and Path.write_bytes().
"""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from opensak.macro import repository as repo
from tests.macro_index_data import PNG, README, V2, FakeFetch, _index_data


@pytest.fixture(autouse=True)
def _english():
    from opensak.lang import load_language
    load_language("en")


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(repo.time, "sleep", lambda s: None)


@pytest.fixture
def index() -> repo.MacroIndex:
    return repo.parse_index(_index_data())


@pytest.fixture
def macros_dir(tmp_path, monkeypatch):
    d = tmp_path / "macros"
    d.mkdir()
    monkeypatch.setattr("opensak.config.get_macros_dir", lambda: d)
    return d.resolve()


def _refuse_replace(monkeypatch, suffix=".png", times=None):
    """os.replace() refuses targets ending in *suffix* (all the time, or the
    first *times* attempts); returns the list of refused attempts."""
    real = os.replace
    refused: list[str] = []

    def fake(src, dst, *a, **kw):
        if str(dst).endswith(suffix) and (times is None or len(refused) < times):
            refused.append(str(dst))
            raise PermissionError(13, "Access is denied", str(src), None, str(dst))
        return real(src, dst, *a, **kw)

    monkeypatch.setattr(repo.os, "replace", fake)
    return refused


def _refuse_direct_write(monkeypatch, suffix=".png"):
    real = Path.write_bytes

    def fake(self, data):
        if self.name.endswith(suffix):
            raise PermissionError(13, "Access is denied", str(self))
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", fake)


def _leftovers(folder: Path) -> list[Path]:
    return [p for p in folder.rglob(".opensak-*.tmp")]


# ── _write_atomic() ───────────────────────────────────────────────────────────

def test_write_atomic_normal(tmp_path):
    target = tmp_path / "sub" / "a.png"
    repo._write_atomic(target, PNG)
    assert target.read_bytes() == PNG and _leftovers(tmp_path) == []


def test_write_atomic_retries_a_brief_lock(tmp_path, monkeypatch):
    refused = _refuse_replace(monkeypatch, times=2)
    target = tmp_path / "a.png"
    repo._write_atomic(target, PNG)
    assert len(refused) == 2 and target.read_bytes() == PNG
    assert _leftovers(tmp_path) == []


def test_write_atomic_writes_directly_when_rename_is_refused(tmp_path, monkeypatch):
    refused = _refuse_replace(monkeypatch)
    target = tmp_path / "a.png"
    repo._write_atomic(target, PNG)
    assert len(refused) == 1 + len(repo._REPLACE_DELAYS)
    assert target.read_bytes() == PNG and _leftovers(tmp_path) == []


def test_write_atomic_raises_when_everything_is_refused(tmp_path, monkeypatch):
    _refuse_replace(monkeypatch)
    _refuse_direct_write(monkeypatch)
    target = tmp_path / "a.png"
    with pytest.raises(PermissionError) as info:
        repo._write_atomic(target, PNG)
    assert info.value.filename2 == str(target)          # the rename's error
    assert not target.exists() and _leftovers(tmp_path) == []


# ── install() ─────────────────────────────────────────────────────────────────

def test_install_records_macro_when_an_image_is_refused(macros_dir, index, monkeypatch):
    _refuse_replace(monkeypatch)
    _refuse_direct_write(monkeypatch)
    macro = index.macros["roadsheet"]
    skipped: list[Path] = []
    record = repo.install(macro, repo.download_files(macro, fetch=FakeFetch(_index_data())),
                          skipped=skipped)
    folder = macros_dir / "roadsheet"
    assert skipped == [folder / "img" / "shot.png"]
    assert (folder / "roadsheet.lua").read_bytes() == V2
    assert (folder / "README.md").read_bytes() == README
    assert set(record.files) == {"roadsheet/README.md", "roadsheet/roadsheet.lua"}
    assert repo.install_records()["roadsheet"].version == "1.1"
    assert repo.match_macro(folder / "roadsheet.lua", index, 4).state == repo.UP_TO_DATE
    assert _leftovers(macros_dir) == []


def test_install_without_skipped_list_still_records(macros_dir, index, monkeypatch):
    _refuse_replace(monkeypatch)
    _refuse_direct_write(monkeypatch)
    macro = index.macros["roadsheet"]
    repo.install(macro, repo.download_files(macro, fetch=FakeFetch(_index_data())))
    assert "roadsheet" in repo.install_records()


def test_install_fails_when_the_macro_file_is_refused(macros_dir, index, monkeypatch):
    _refuse_replace(monkeypatch, suffix=".lua")
    _refuse_direct_write(monkeypatch, suffix=".lua")
    macro = index.macros["roadsheet"]
    contents = repo.download_files(macro, fetch=FakeFetch(_index_data()))
    with pytest.raises(PermissionError):
        repo.install(macro, contents)
    assert repo.install_records() == {}
    folder = macros_dir / "roadsheet"
    assert not (folder / "README.md").exists()          # macro file goes first
    assert _leftovers(macros_dir) == []


def test_install_with_direct_write_fallback_is_complete(macros_dir, index, monkeypatch):
    _refuse_replace(monkeypatch)                         # rename refused, write allowed
    macro = index.macros["roadsheet"]
    skipped: list[Path] = []
    record = repo.install(macro, repo.download_files(macro, fetch=FakeFetch(_index_data())),
                          skipped=skipped)
    assert skipped == []
    assert (macros_dir / "roadsheet" / "img" / "shot.png").read_bytes() == PNG
    assert "roadsheet/img/shot.png" in record.files


# ── Macro manager ─────────────────────────────────────────────────────────────

@pytest.fixture
def manager(qtbot, macros_dir, monkeypatch):
    import opensak.gui.dialogs.macro_manager as mm
    import opensak.gui.dialogs.macro_repository as mr

    monkeypatch.setattr(repo, "_download", FakeFetch(_index_data()))

    def run_now(parent, fn, on_done, on_error):
        try:
            result = fn()
        except repo.RepositoryError as exc:
            on_error(str(exc))
        else:
            on_done(result)

    monkeypatch.setattr(mr, "start_task", run_now)
    monkeypatch.setattr(mr, "confirm_install", lambda *a, **kw: True)
    warning = MagicMock()
    monkeypatch.setattr(mm.QMessageBox, "warning", warning)
    repo.forget_index()
    d = mm.MacroManagerDialog(host=MagicMock())
    qtbot.addWidget(d)
    d.check_updates()
    yield d, warning
    repo.forget_index()


def test_manager_reports_skipped_files(manager, monkeypatch):
    d, warning = manager
    _refuse_replace(monkeypatch)
    _refuse_direct_write(monkeypatch)
    assert d.install_macro("roadsheet")
    out = d._output.toPlainText()
    assert "Installed Roadsheet 1.1" in out
    assert "Roadsheet was installed, but these files could not be written: shot.png" in out
    assert "Security software" in out
    assert warning.called
    assert "roadsheet" in repo.install_records()


def test_manager_failure_points_at_security_software(manager, monkeypatch):
    d, warning = manager
    _refuse_replace(monkeypatch, suffix=".lua")
    _refuse_direct_write(monkeypatch, suffix=".lua")
    d.install_macro("roadsheet")
    out = d._output.toPlainText()
    assert "Could not install Roadsheet" in out and "Security software" in out
    assert "roadsheet" not in repo.install_records()


def test_manager_other_failure_has_no_hint(manager):
    d, warning = manager
    d._install_failed("Roadsheet", "does not match the index")
    out = d._output.toPlainText()
    assert "Could not install Roadsheet: does not match the index" in out
    assert "Security software" not in out
