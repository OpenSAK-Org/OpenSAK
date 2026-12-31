"""
split_view.py — Shows the selected cache as one page in the split screen (#674).

The pages come from split_page.py. In the full view the live map sits at the
top right and scrolls with the page: the page keeps an empty box free, and
the main window's map widget is laid over it and moved on every scroll. It is
the same widget as everywhere else (attach_map() borrows it), so all its
functions work here too.

The page is served through opensak://split/<n> rather than setHtml(), which
can't show more than 2 MB — a few thousand logs are more than that.
"""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QBuffer, QIODevice, QRect, QUrl
from PySide6.QtGui import QResizeEvent
from PySide6.QtWebEngineCore import (
    QWebEngineProfile, QWebEngineScript, QWebEngineSettings,
    QWebEngineUrlRequestJob, QWebEngineUrlSchemeHandler,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QTextBrowser, QVBoxLayout, QWidget

from opensak.db.models import Cache
from opensak.gui._headless import webengine_disabled
from opensak.gui.cache_detail import _DescWebPage
from opensak.gui.settings import SPLIT_FULL
from opensak.gui.split_page import (
    IMAGE_TYPES, MAP_SLOT_ID, SPLIT_HOST, SplitPage, build_page, empty_page,
)
from opensak.gui.web_assets import SCHEME

# Where the map goes, in page coordinates. As JSON: Qt returns no arrays here.
_MEASURE_JS = f"""
(() => {{
  const el = document.getElementById("{MAP_SLOT_ID}");
  if (!el) return "";
  const r = el.getBoundingClientRect();
  return JSON.stringify([r.left + scrollX, r.top + scrollY, r.width, r.height]);
}})()
"""
# Page JavaScript is off; OpenSAK's own scripts run in a world of their own.
_WORLD = QWebEngineScript.ScriptWorldId.ApplicationWorld.value


class _PageHandler(QWebEngineUrlSchemeHandler):
    """Answers opensak://split/ with the current page and its images."""

    def __init__(self) -> None:
        super().__init__()
        self.page = SplitPage("")

    def answer(self, url: QUrl) -> tuple[bytes, bytes] | None:
        """MIME type and content for *url*, or None."""
        if url.host() != SPLIT_HOST:
            return None
        parts = url.path().strip("/").split("/")
        if len(parts) == 1:
            return b"text/html;charset=utf-8", self.page.html.encode("utf-8", "replace")
        if len(parts) != 2 or parts[0] != "image" or not parts[1].isdecimal():
            return None
        index = int(parts[1])
        if index >= len(self.page.images):
            return None
        path = self.page.images[index]
        try:
            return IMAGE_TYPES[path.suffix.lower()].encode(), path.read_bytes()
        except OSError:
            return None  # moved or deleted since the note was written

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        found = self.answer(job.requestUrl()) if job.requestMethod().data() == b"GET" else None
        if found is None:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        buf = QBuffer(job)  # the job owns the buffer
        buf.setData(found[1])
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(found[0], buf)


class SplitView(QWidget):
    """The split screen's page view. Does nothing until set_format() gives it
    a format; then it follows show_cache() and clear()."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._cache: Cache | None = None
        self._format: str | None = None
        self._map: QWidget | None = None
        self._slot: list[float] | None = None
        self._serial = 0
        self._shown_key: tuple[str, str] | None = None
        self._scroll_to = 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._view: QWebEngineView | QTextBrowser
        self._page: _DescWebPage | None = None
        self._profile: QWebEngineProfile | None = None
        self._handler = _PageHandler()
        if webengine_disabled():
            self._view = QTextBrowser()
        else:
            # A profile of its own: the map's sends other headers, and only
            # this one may answer opensak://split/.
            self._profile = QWebEngineProfile()
            self._profile.installUrlSchemeHandler(SCHEME, self._handler)
            self._page = _DescWebPage(self._profile)
            self._page.settings().setAttribute(
                QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
            self._page.loadFinished.connect(self._on_loaded)
            self._page.scrollPositionChanged.connect(lambda _pos: self._place_map())
            # Also after a zoom, or when a column's width changed
            self._page.contentsSizeChanged.connect(lambda _size: self._measure())
            self._view = QWebEngineView()
            self._view.setPage(self._page)
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self.cleanup_webengine)
        layout.addWidget(self._view)

    # ── What to show ─────────────────────────────────────────────────────────

    def set_format(self, fmt: str | None) -> None:
        """Show pages in *fmt*, or stop following the selection (None)."""
        if fmt != self._format:
            self._format = fmt
            self._render()

    def show_cache(self, cache: Cache) -> None:
        self._cache = cache
        self._render()

    def clear(self) -> None:
        self._cache = None
        self._render()

    def _render(self) -> None:
        if self._format is None:
            return
        key = None
        if self._cache is None:
            page = empty_page()
        else:
            page = build_page(self._cache, self._format, map_slot=self._map is not None)
            key = (self._cache.gc_code, self._format)
        # The same cache again (found status changed, say): keep the place.
        same = key is not None and key == self._shown_key and self._page is not None
        self._scroll_to = self._page.scrollPosition().y() if same and self._page else 0.0
        self._shown_key = key
        if self._map is not None and self._cache is None:
            self._slot = None
            self._map.hide()
        self._handler.page = page
        if self._page is None:
            self._view.setHtml(page.html)
            return
        self._serial += 1  # a new address, so this is never a reload
        self._page.load(QUrl(f"opensak://{SPLIT_HOST}/{self._serial}"))

    # ── The map over the page ────────────────────────────────────────────────

    def attach_map(self, widget: QWidget) -> None:
        """Borrow the map *widget* for the full view."""
        if self._map is widget:
            return
        self._map = widget
        self._slot = None
        widget.setParent(self)
        widget.hide()  # until its place is known
        self._refresh_slot()

    def detach_map(self) -> None:
        """Give the map back; the caller puts it somewhere else."""
        if self._map is None:
            return
        self._map = None
        self._slot = None
        self._refresh_slot()

    @property
    def has_map(self) -> bool:
        return self._map is not None

    def _refresh_slot(self) -> None:
        """The page needs (or no longer needs) the box for the map."""
        if self._format == SPLIT_FULL:
            self._render()

    def _on_loaded(self, ok: bool) -> None:
        # False: another cache was selected before this one had loaded.
        if not ok or self._page is None:
            return
        self._page.history().clear()
        if self._scroll_to:
            self._page.runJavaScript(f"window.scrollTo(0, {self._scroll_to})", _WORLD)
            self._scroll_to = 0.0
        self._measure()

    def _measure(self) -> None:
        if self._map is not None and self._page is not None:
            self._page.runJavaScript(_MEASURE_JS, _WORLD, self._on_measured)

    def _on_measured(self, result: Any) -> None:
        if self._map is None or not result:
            return
        self._slot = json.loads(result)
        self._place_map()

    def _place_map(self) -> None:
        if self._map is None or self._slot is None or self._page is None:
            return
        zoom = self._page.zoomFactor()
        x, y, w, h = (v * zoom for v in self._slot)
        top = y - self._page.scrollPosition().y()
        self._map.setGeometry(QRect(round(x), round(top), round(w), round(h)))
        if self._map.isHidden():
            self._map.show()
            self._map.raise_()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._measure()

    # ── Teardown ─────────────────────────────────────────────────────────────

    def cleanup_webengine(self) -> None:
        """Delete the page before its profile (see MapWidget). Safe to call
        twice: on closing the window and at quit."""
        if self._page is None or not isinstance(self._view, QWebEngineView):
            return
        page, profile = self._page, self._profile
        self._page = self._profile = None
        try:
            self._view.setPage(None)  # type: ignore[arg-type]
            page.deleteLater()
            if profile is not None:
                profile.deleteLater()
        except RuntimeError:
            pass  # already deleted by Qt
