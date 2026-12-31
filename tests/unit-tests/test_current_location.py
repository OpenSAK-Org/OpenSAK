"""
tests/unit-tests/test_current_location.py — "Use current location" button for
the home coordinates (setup wizard and Settings, #1520).

Qt's location service is replaced by a fake source, so no test ever asks for
the real position of the computer.
"""

import plistlib
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QCoreApplication, QDateTime, QObject, Qt, Signal
from PySide6.QtPositioning import QGeoCoordinate, QGeoPositionInfo, QGeoPositionInfoSource
from PySide6.QtWidgets import QLineEdit

from opensak.coords import parse_coords
from opensak.gui.settings import get_settings
from opensak.gui.widgets import current_location
from opensak.gui.widgets.current_location import (
    REQUEST_TIMEOUT_MS, CurrentLocationButton, _format_accuracy,
)
from opensak.lang import load_language, tr

ROOT = Path(__file__).resolve().parents[2]
LAT, LON = 55.7875, 12.41667


@pytest.fixture(autouse=True)
def _language():
    load_language("en")


class FakeSource(QObject):
    positionUpdated = Signal(QGeoPositionInfo)
    errorOccurred = Signal(QGeoPositionInfoSource.Error)

    def __init__(self):
        super().__init__()
        self.requests: list[int] = []
        self.stopped = False

    def requestUpdate(self, timeout):
        self.requests.append(timeout)

    def stopUpdates(self):
        self.stopped = True


@pytest.fixture
def source(monkeypatch):
    fake = FakeSource()
    monkeypatch.setattr(CurrentLocationButton, "_create_source", lambda self: fake)
    _set_permission(monkeypatch, Qt.PermissionStatus.Granted)
    return fake


def _set_permission(monkeypatch, status):
    monkeypatch.setattr(
        QCoreApplication, "requestPermission",
        lambda self, permission, context, callback:
            callback(SimpleNamespace(status=lambda: status)),
    )


@pytest.fixture
def field(qtbot):
    edit = QLineEdit()
    qtbot.addWidget(edit)
    return edit


@pytest.fixture
def button(qtbot, field):
    widget = CurrentLocationButton(field)
    qtbot.addWidget(widget)
    return widget


def _position(accuracy=None):
    info = QGeoPositionInfo(QGeoCoordinate(LAT, LON), QDateTime.currentDateTime())
    if accuracy is not None:
        info.setAttribute(QGeoPositionInfo.Attribute.HorizontalAccuracy, accuracy)
    return info


def test_nothing_is_requested_before_the_click(button, source):
    assert source.requests == []
    assert button._status.isHidden()
    assert button._button.autoDefault() is False


def test_click_requests_one_position(button, source):
    button._button.click()
    assert source.requests == [REQUEST_TIMEOUT_MS]
    assert button._button.isEnabled() is False
    assert button._status.text() == tr("current_location_searching")


def test_position_fills_field_and_shows_accuracy(button, source, field):
    button._button.click()
    source.positionUpdated.emit(_position(accuracy=2500))
    assert parse_coords(field.text()) == pytest.approx((LAT, LON), abs=1e-4)
    assert "2.5 km" in button._status.text()
    assert button._button.isEnabled() is True
    assert source.stopped is True


def test_position_without_accuracy(button, source, field):
    button._button.click()
    source.positionUpdated.emit(_position())
    assert field.text()
    assert button._status.text() == tr("current_location_found")


@pytest.mark.parametrize("error, key", [
    (QGeoPositionInfoSource.Error.AccessError, "current_location_denied"),
    (QGeoPositionInfoSource.Error.UpdateTimeoutError, "current_location_timeout"),
    (QGeoPositionInfoSource.Error.ClosedError, "current_location_unavailable"),
    (QGeoPositionInfoSource.Error.UnknownSourceError, "current_location_unavailable"),
])
def test_error_keeps_field_and_allows_retry(button, source, field, error, key):
    field.setText("N55 00.000 E012 00.000")
    button._button.click()
    source.errorOccurred.emit(error)
    assert field.text() == "N55 00.000 E012 00.000"
    assert button._status.text() == tr(key)
    assert button._button.isEnabled() is True


def test_permission_denied_requests_no_position(button, source, field, monkeypatch):
    _set_permission(monkeypatch, Qt.PermissionStatus.Denied)
    button._button.click()
    assert source.requests == []
    assert field.text() == ""
    assert button._status.text() == tr("current_location_denied")
    assert button._button.isEnabled() is True


def test_no_location_service(button, source, monkeypatch):
    monkeypatch.setattr(CurrentLocationButton, "_create_source", lambda self: None)
    button._button.click()
    assert button._status.text() == tr("current_location_unavailable")
    assert button._button.isEnabled() is True


def test_positioning_is_loaded_before_asking_permission(button, source, monkeypatch):
    # On macOS the permission handler is in the QtPositioning module: asked
    # before it is loaded, Qt denies the request without a prompt.
    calls = []
    monkeypatch.setattr(current_location, "_load_positioning",
                        lambda: calls.append("load") or True)
    monkeypatch.setattr(QCoreApplication, "requestPermission",
                        lambda *args: calls.append("permission"))
    button._button.click()
    assert calls == ["load", "permission"]


def test_missing_library_is_reported(button, source, monkeypatch):
    monkeypatch.setattr(current_location, "_load_positioning", lambda: False)
    button._button.click()
    assert source.requests == []
    assert button._status.text() == tr("current_location_unavailable")
    assert button._button.isEnabled() is True


@pytest.mark.parametrize("miles, metres, expected", [
    (False, 100, "100 m"), (False, 2500, "2.5 km"),
    (True, 100, "328 ft"), (True, 2500, "1.6 mi"),
])
def test_accuracy_units(miles, metres, expected):
    get_settings().use_miles = miles
    assert _format_accuracy(metres) == expected


def test_wizard_fills_home_field(qtbot, source):
    from opensak.gui.dialogs.welcome_wizard import WelcomeWizard
    wizard = WelcomeWizard()
    qtbot.addWidget(wizard)
    wizard.findChild(CurrentLocationButton)._button.click()
    source.positionUpdated.emit(_position())
    assert parse_coords(wizard._home_edit.text()) is not None


def test_settings_fills_home_field_without_saving(qtbot, source):
    from opensak.gui.dialogs.settings_dialog import SettingsDialog
    dialog = SettingsDialog()
    qtbot.addWidget(dialog)
    dialog.findChild(CurrentLocationButton)._button.click()
    source.positionUpdated.emit(_position())
    assert parse_coords(dialog._gc_home_location.text()) is not None
    assert get_settings().gc_home_location == ""
    dialog._save_home_location()
    assert get_settings().gc_home_location == dialog._gc_home_location.text()


# ── Packages: without these the system refuses the request ────────────────────

def test_msix_declares_location():
    root = ET.parse(ROOT / "packaging/msix/AppxManifest.xml.template").getroot()
    ns = "{http://schemas.microsoft.com/appx/manifest/foundation/windows10}"
    names = [e.get("Name") for e in root.iter(f"{ns}DeviceCapability")]
    assert names == ["location"]


def test_macos_declares_location():
    with open(ROOT / "packaging/macos/entitlements.plist", "rb") as f:
        assert plistlib.load(f)["com.apple.security.personal-information.location"] is True
    assert "NSLocationUsageDescription" in (ROOT / "opensak.spec").read_text(encoding="utf-8")
