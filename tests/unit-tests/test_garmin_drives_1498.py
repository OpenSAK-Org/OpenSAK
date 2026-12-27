# tests/unit-tests/test_garmin_drives_1498.py — issue #1498.
#
# Scanning for Garmin devices on Windows crashed the GPS dialog when a drive
# letter could not be queried: on Python 3.11, Path.exists() raises OSError
# for a BitLocker-locked volume instead of returning False. Such a drive must
# simply be skipped.

from pathlib import Path

from opensak.gps import garmin


_real_exists = Path.exists


def _fake_exists(present: set[str], broken: set[str]):
    """Fake only the drive roots ("D:\\"). Every other path is really checked:
    OpenSAK's own files may be on such a drive (GitHub's Windows runner has
    the repository on D:)."""
    def exists(self: Path, **kwargs) -> bool:
        path = str(self)
        if len(path) != 3 or not path.endswith(":\\"):
            return _real_exists(self, **kwargs)
        name = path[0]
        if name in broken:
            raise OSError(-2144272384, "Volume is locked by BitLocker", path)
        return name in present

    return exists


class TestWindowsDrives:
    def test_locked_drive_is_skipped(self, monkeypatch):
        monkeypatch.setattr(Path, "exists", _fake_exists({"C", "E"}, {"D"}))
        drives = garmin._windows_drives()
        assert [str(d)[:1] for d in drives] == ["C", "E"]

    def test_every_drive_failing_gives_empty_list(self, monkeypatch):
        monkeypatch.setattr(
            Path, "exists", _fake_exists(set(), set("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        )
        assert garmin._windows_drives() == []

    def test_find_garmin_devices_survives_locked_drive(self, monkeypatch):
        monkeypatch.setattr(Path, "exists", _fake_exists({"C"}, {"D"}))
        monkeypatch.setattr(garmin.platform, "system", lambda: "Windows")
        monkeypatch.setattr(garmin, "_is_writable_directory", lambda p: False)
        monkeypatch.setattr(garmin, "_linux_mtp_mounts", lambda: [])
        assert garmin.find_garmin_devices() == []
