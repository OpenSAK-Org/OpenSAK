"""tests/unit-tests/test_detail_theme_lookup_1522.py — issue #1522.

With the "auto" theme, looking up the hint colour asks the OS whether dark
mode is on, which starts a subprocess on macOS and Linux. The detail panel
did that for every log and waypoint, so a cache with 400 logs took seconds
to show. These tests count the lookups rather than the time taken.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest

pytest.importorskip("pytestqt")

from opensak.gui import theme
from opensak.gui.cache_detail import CacheDetailPanel
from opensak.gui.settings import get_settings


@pytest.fixture
def lookups(monkeypatch):
    calls = []

    def is_dark():
        calls.append(1)
        return True

    monkeypatch.setattr(theme, "_system_is_dark", is_dark)
    get_settings().theme = "auto"
    return calls


@pytest.fixture
def panel(qtbot):
    widget = CacheDetailPanel()
    qtbot.addWidget(widget)
    return widget


def test_theme_is_looked_up_once_for_all_logs(panel, lookups):
    logs = [
        SimpleNamespace(
            log_type="Found it", log_date=datetime(2026, 1, 1, 12), finder="someone",
            finder_id="1", text=f"log {i}",
        )
        for i in range(20)
    ]
    lookups.clear()
    panel._render_log_html(logs)
    assert len(lookups) == 1
    shown = panel._log_browser.toHtml()
    assert "log 19" in shown
    assert theme.HINT_COLOR_DARK in shown


def test_theme_is_looked_up_once_for_all_waypoints(panel, lookups):
    waypoints = [
        SimpleNamespace(
            prefix=f"{i:02d}", name=f"wp {i}", wp_type="Parking Area",
            latitude=51.0, longitude=5.0, description="", comment="",
        )
        for i in range(20)
    ]
    lookups.clear()
    panel._render_waypoints(SimpleNamespace(waypoints=waypoints))
    assert len(lookups) == 1
    shown = panel._wp_browser.toHtml()
    assert "wp 19" in shown
    assert theme.HINT_COLOR_DARK in shown
