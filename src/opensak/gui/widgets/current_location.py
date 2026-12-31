"""
src/opensak/gui/widgets/current_location.py — "Use current location" button (#1520).

Fills a coordinate field with the computer's position, as reported by the
operating system's location service (Qt Positioning: Windows location
services, macOS Core Location, GeoClue on Linux). Used for the home location
in the setup wizard and in Settings.

The position is requested only when the button is clicked. It is only written
to the field, so the user can check it before saving: without a GPS receiver
the service estimates it from Wi-Fi or the IP address, which can be
kilometres off. The reported accuracy is shown for that reason.

The coordinates must not be logged.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QLocationPermission, QPermission, Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from opensak.coords import format_coords
from opensak.gui.settings import get_settings
from opensak.gui.theme import hint_style
from opensak.lang import tr

if TYPE_CHECKING:
    from PySide6.QtPositioning import QGeoPositionInfo, QGeoPositionInfoSource

logger = logging.getLogger(__name__)

# Long enough for the user to answer the system's permission prompt and for a
# first Wi-Fi based position.
REQUEST_TIMEOUT_MS = 30_000


def _load_positioning() -> bool:
    """Load Qt Positioning; False when this system can't.

    Not imported at the top: a Linux system without the library's
    dependencies should lose this button, not the whole dialog.
    """
    try:
        import PySide6.QtPositioning  # noqa: F401
    except ImportError:
        logger.warning("Qt Positioning is not available", exc_info=True)
        return False
    return True


def _format_accuracy(metres: float) -> str:
    """The accuracy radius as a short distance in the user's units."""
    if get_settings().use_miles:
        feet = metres / 0.3048
        return f"{feet:.0f} ft" if feet < 1000 else f"{metres / 1609.344:.1f} mi"
    return f"{metres:.0f} m" if metres < 1000 else f"{metres / 1000:.1f} km"


class CurrentLocationButton(QWidget):
    """A button that writes the current position to *target*, with a status
    line below it for progress, accuracy and errors."""

    def __init__(self, target: QLineEdit, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._target = target
        self._source: QGeoPositionInfoSource | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._button = QPushButton(tr("current_location_button"))
        self._button.setToolTip(tr("current_location_tooltip"))
        # Enter in the dialog's fields must never ask for the position.
        self._button.setAutoDefault(False)
        self._button.clicked.connect(self._start)
        layout.addWidget(self._button, 0, Qt.AlignmentFlag.AlignLeft)

        self._status = QLabel()
        self._status.setWordWrap(True)
        self._status.setStyleSheet(hint_style())
        self._status.hide()
        layout.addWidget(self._status)

    def _show_status(self, text: str) -> None:
        self._status.setText(text)
        self._status.show()

    def _start(self) -> None:
        self._button.setEnabled(False)
        self._show_status(tr("current_location_searching"))
        # Must come before the permission request: on macOS PySide6 keeps the
        # handler for the location permission in the QtPositioning module, and
        # without it Qt denies the request without asking the user.
        if not _load_positioning():
            self._finish(tr("current_location_unavailable"))
            return
        # macOS returns no position before the app has asked for permission.
        # On Windows and Linux Qt reports it as granted straight away, and the
        # system's own check gives an AccessError later.
        app = QCoreApplication.instance()
        assert app is not None
        permission = QLocationPermission()
        permission.setAccuracy(QLocationPermission.Accuracy.Precise)
        app.requestPermission(permission, self, self._on_permission)

    def _on_permission(self, permission: QPermission) -> None:
        if permission.status() == Qt.PermissionStatus.Granted:
            self._request_position()
        else:
            self._finish(tr("current_location_denied"))

    def _create_source(self) -> QGeoPositionInfoSource | None:
        from PySide6.QtPositioning import QGeoPositionInfoSource
        return QGeoPositionInfoSource.createDefaultSource(self)

    def _request_position(self) -> None:
        source = self._create_source()
        if source is None:
            self._finish(tr("current_location_unavailable"))
            return
        self._source = source
        source.positionUpdated.connect(self._on_position)
        source.errorOccurred.connect(self._on_error)
        source.requestUpdate(REQUEST_TIMEOUT_MS)

    def _on_position(self, info: QGeoPositionInfo) -> None:
        if self._source is None or not info.isValid():
            return
        coordinate = info.coordinate()
        self._target.setText(format_coords(
            coordinate.latitude(), coordinate.longitude(), get_settings().coord_format
        ))
        attribute = type(info).Attribute.HorizontalAccuracy
        if info.hasAttribute(attribute):
            accuracy = _format_accuracy(info.attribute(attribute))
            self._finish(tr("current_location_found_accuracy", accuracy=accuracy))
        else:
            self._finish(tr("current_location_found"))

    def _on_error(self, error: QGeoPositionInfoSource.Error) -> None:
        if self._source is None or error.name == "NoError":
            return
        logger.warning("Current location not available: %s", error.name)
        if error.name == "AccessError":
            self._finish(tr("current_location_denied"))
        elif error.name == "UpdateTimeoutError":
            self._finish(tr("current_location_timeout"))
        else:
            self._finish(tr("current_location_unavailable"))

    def _finish(self, status: str) -> None:
        """Show *status* and make the button ready for another try."""
        source, self._source = self._source, None
        if source is not None:
            source.stopUpdates()
            source.deleteLater()
        self._show_status(status)
        self._button.setEnabled(True)
