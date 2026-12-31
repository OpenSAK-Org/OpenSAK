"""
split_page.py — Builds the HTML pages of the split-screen formats (#674).

The split screen can show the selected cache as one page instead of tabs, as
in GSAK: everything in two columns ("full"), or only the description, the
logs or the waypoints. build_page() returns that page; split_view.py shows it.

A page mixes OpenSAK's own markup with HTML written by others: descriptions,
waypoint comments and personal notes (which an import may have brought in).
So that such HTML can't break the page around it, _foreign_html():

- re-serializes it with lxml, so an unclosed or surplus tag can't move
  content between the columns, and drops tags that load or run something;
- puts it in a shadow root, so its style sheets don't reach the page.

Page JavaScript is off in the view, which is what keeps scripts from running.

Local images in notes (<img src="file:///…">, as GSAK writes them) are not
loaded from file: URLs. Each becomes opensak://split/image/<n>, listed in
SplitPage.images for the scheme handler. Only notes get this, and network
paths are refused: opening one would sign in to a server someone else chose.
"""

from __future__ import annotations

import html
import re
from base64 import b64encode
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

import lxml.html
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QPixmap

from opensak.coords import format_coords
from opensak.db.models import Cache, Log, Waypoint
from opensak.geodesy import bearing, bearing_direction, distance_km
from opensak.gui.cache_detail import (
    _convert_markdown_links, _format_date, attribute_name, log_day,
)
from opensak.gui.date_format import format_date
from opensak.gui.icon_provider import (
    cache_icon_status, get_attribute_image, get_cache_type_pixmap_composite,
    use_attribute_icons,
)
from opensak.gui.settings import (
    SPLIT_DESCRIPTION, SPLIT_FULL, SPLIT_LOGS, SPLIT_LOGS_SHORT, SPLIT_WAYPOINTS,
    get_settings,
)
from opensak.hint_detect import render_hint_breaks, split_hint
from opensak.lang import tr
from opensak.utils.constants import LOG_COLOURS
from opensak.utils.types import TextSize

# Address of the pages and of the images in notes, on the opensak:// scheme.
SPLIT_HOST = "split"
IMAGE_BASE = f"opensak://{SPLIT_HOST}/image/"

# Element that keeps the place of the live map free; split_view.py measures it.
MAP_SLOT_ID = "opensak-map"

IMAGE_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".bmp": "image/bmp", ".webp": "image/webp",
}

_FONT_PX = {TextSize.SMALL: 12, TextSize.MEDIUM: 13, TextSize.LARGE: 17}

# A real tag, not just any '<' ("N < 5 caches").
_TAG_RE = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?=[\s/>])[^<>]*>")
# With one of these the text brings its own line structure.
_BLOCK_TAG_RE = re.compile(r"<(?:p|br|div|table|ul|ol|li|h[1-6]|pre)\b", re.IGNORECASE)

# Dropped with their content: they load or run something, or (template,
# plaintext) would keep the parser from seeing the end of the foreign part.
_DROP_TAGS = (
    "script", "template", "plaintext", "iframe", "frame", "frameset", "object",
    "embed", "applet", "bgsound", "audio", "video", "base", "meta", "title",
)

_CSS = """
html { overflow-y: scroll; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial,
         'Noto Sans CJK SC', 'WenQuanYi Micro Hei', sans-serif;
       font-size: %(px)dpx; margin: 8px; color: #222; background: #fff; }
a { color: #1565c0; }
.cols { display: grid; gap: 12px;
        grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
.cols > div { min-width: 0; overflow-wrap: anywhere; }
/* At least 350px: the column of map buttons has to fit */
#opensak-map { height: clamp(350px, 60vh, 520px); margin-bottom: 8px; }
h1 { font-size: 1.4em; margin: 0 0 4px; }
h1 img { vertical-align: middle; margin-right: 6px; }
h2 { font-size: 1em; margin: 12px 0 6px; padding: 3px 8px;
     color: #fff; background: #3d7ea6; }
.facts span { margin-right: 14px; }
.corrected { margin: 4px 0; padding: 4px 8px; color: #222;
             background: #fff8e1; border: 1px solid #f9a825; }
.muted { color: #666; }
.text { white-space: pre-wrap; }
.lines { white-space: pre-line; }
/* contain: a description can't place anything outside its own box */
.foreign { contain: layout paint; }
.attrs span { display: inline-block; margin: 0 12px 4px 0; }
.attrs img { vertical-align: middle; margin-right: 4px; }
.log { margin: 0 0 10px; padding-bottom: 8px; border-bottom: 1px solid #ddd; }
.short .log { margin: 0; padding: 2px 0; border: 0; }
table.wps { border-collapse: collapse; }
table.wps th, table.wps td { border: 1px solid #bbb; padding: 3px 6px;
                             text-align: left; vertical-align: top; }
summary { cursor: pointer; color: #1565c0; }
details:not([open]) .when-open, details[open] .when-closed,
details[open] + .cipher { display: none; }
"""
_FOREIGN_CSS = "img{max-width:100%;height:auto}a{color:#1565c0}"


@dataclass
class SplitPage:
    """A finished page: its HTML, and the local files its images stand for
    (opensak://split/image/<n> is images[n])."""

    html: str
    images: list[Path] = field(default_factory=list)


def build_page(cache: Cache, fmt: str, *, map_slot: bool = False) -> SplitPage:
    """The page for *cache* in split-screen format *fmt*. *map_slot* leaves
    room for the live map at the top right of the full view."""
    images: list[Path] = []
    if fmt == SPLIT_FULL:
        slot = f'<div id="{MAP_SLOT_ID}"></div>' if map_slot else ""
        body = (
            '<div class="cols"><div>'
            + _header(cache) + _attributes(cache) + _description_section(cache)
            + _hint(cache) + _waypoints(cache, hide_empty=True) + _trackables(cache)
            + "</div><div>" + slot + _note(cache, images) + _logs(cache)
            + "</div></div>"
        )
    elif fmt == SPLIT_DESCRIPTION:
        body = _description(cache)
    elif fmt == SPLIT_LOGS:
        body = _logs(cache)
    elif fmt == SPLIT_LOGS_SHORT:
        body = _logs(cache, short=True)
    elif fmt == SPLIT_WAYPOINTS:
        body = _waypoints(cache)
    else:
        raise ValueError(f"not a page format: {fmt!r}")
    return SplitPage(_document(body), images)


def empty_page() -> SplitPage:
    """The page while no cache is selected."""
    return SplitPage(_document(f'<p class="muted">{_e(tr("detail_select_cache"))}</p>'))


def _document(body: str) -> str:
    css = _CSS % {"px": _FONT_PX.get(get_settings().text_size, 13)}
    return ('<!DOCTYPE html><html><head><meta charset="utf-8">'
            f"<style>{css}</style></head><body>{body}</body></html>")


# ── Building blocks ──────────────────────────────────────────────────────────

def _e(value: object) -> str:
    return html.escape(str(value))


def _section(title: str, body: str) -> str:
    return f"<h2>{_e(title)}</h2>{body}"


def _link(url: str, text: str) -> str:
    return f'<a href="{_e(url)}">{_e(text)}</a>'


def _coords_link(lat: float, lon: float) -> str:
    settings = get_settings()
    return _link(settings.get_maps_url(lat, lon),
                 format_coords(lat, lon, settings.coord_format))


def _data_uri(image: QImage | QPixmap) -> str:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")  # type: ignore[call-overload]
    return "data:image/png;base64," + b64encode(buf.data().data()).decode("ascii")


def _foreign_html(text: str, images: list[Path] | None = None) -> str:
    """*text*, HTML written by someone else, closed off from the page around
    it (see the module docstring). With *images*, local images are kept and
    their files added to that list; otherwise they are dropped."""
    try:
        # Bytes, not str: lxml refuses a str with an XML encoding declaration.
        parser = lxml.html.HTMLParser(encoding="utf-8", huge_tree=True)
        root = lxml.html.fragment_fromstring(
            text.replace("\0", "").encode("utf-8", "replace"),
            create_parent="div", parser=parser)
    except (ValueError, lxml.etree.LxmlError):
        return f'<div class="text">{_e(text)}</div>'
    for el in list(root.iter(*_DROP_TAGS)):
        if el.getparent() is not None:
            el.drop_tree()
    for el in root.iter("a", "area", "form"):
        # A link to a new window would open nothing in this view.
        el.attrib.pop("target", None)
    for el in root.iter("img"):
        src = (el.get("src") or "").strip()
        if not src.lower().startswith("file:"):
            continue
        path = local_image_path(src) if images is not None else None
        if images is None or path is None:
            del el.attrib["src"]
            continue
        el.set("src", f"{IMAGE_BASE}{len(images)}")
        images.append(path)
    inner = lxml.html.tostring(root, encoding="unicode", method="html")
    return ('<div class="foreign"><div><template shadowrootmode="open">'
            f"<style>{_FOREIGN_CSS}</style>{inner}</template></div></div>")


def local_image_path(url: str) -> Path | None:
    """The image file on this computer a file: URL points to, or None for
    anything else — above all network paths (file://server/share,
    file:////server/share, \\\\server\\share)."""
    rest = unquote(url.strip()[len("file:"):]).replace("\\", "/")
    if rest.startswith("//localhost/"):
        rest = rest[len("//localhost"):]
    elif rest.startswith("///"):
        rest = rest[2:]
    if not rest.startswith("/") or rest.startswith("//") or "\0" in rest:
        return None
    if re.match(r"/[a-zA-Z]:/(?!/)", rest):
        rest = rest[1:]
    path = Path(rest)
    return path if path.suffix.lower() in IMAGE_TYPES else None


def _maybe_html(text: str, images: list[Path] | None = None) -> str:
    """Text that may or may not be HTML (notes, waypoint comments)."""
    if not _TAG_RE.search(text):
        return f'<div class="text">{_e(text)}</div>'
    body = _foreign_html(text, images)
    # A few tags in otherwise plain text: its line breaks still count.
    return body if _BLOCK_TAG_RE.search(text) else f'<div class="lines">{body}</div>'


# ── Sections ─────────────────────────────────────────────────────────────────

def _header(cache: Cache) -> str:
    status = cache_icon_status(bool(cache.archived), cache.available is not False)
    icon = get_cache_type_pixmap_composite(
        cache.cache_type, 28, found=bool(cache.found), dnf=bool(cache.dnf), status=status)
    marks = (" ✓" if cache.found else "") + (tr("detail_archived_mark") if cache.archived else "")
    title = f'<h1><img src="{_data_uri(icon)}" alt="">{_e(cache.name + marks)}</h1>'

    cache_type = (cache.cache_type or "—").replace(" Cache", "").replace("Unknown", "Mystery")
    d = f"{cache.difficulty:.1f}" if cache.difficulty else "?"
    t = f"{cache.terrain:.1f}" if cache.terrain else "?"
    region = " / ".join(p for p in (cache.country, cache.state, cache.county) if p)
    facts: list[tuple[str, str]] = [
        (tr("col_gc_code"),
         _link(f"https://www.geocaching.com/geocache/{cache.gc_code}", cache.gc_code)),
        (tr("col_type"), _e(cache_type)),
        (tr("detail_dt"), f"{d} / {t}"),
        (tr("col_container"), _e(cache.container or "—")),
    ]
    if cache.placed_by:
        facts.append((tr("col_placed_by"), _e(cache.placed_by)))
    if cache.hidden_date:
        facts.append((tr("col_hidden_date"), _e(_format_date(cache.hidden_date))))
    if region:
        facts.append((tr("col_country"), _e(region)))
    if cache.favorite_points is not None:
        facts.append((tr("col_favorite_points"), str(cache.favorite_points)))
    if cache.latitude and cache.longitude:
        facts.append((tr("detail_coords"), _coords_link(cache.latitude, cache.longitude)))
    rows = " ".join(f"<span>{_e(name)}: <b>{value}</b></span>" for name, value in facts)

    corrected = ""
    note = cache.user_note
    if (note and note.is_corrected
            and note.corrected_lat is not None and note.corrected_lon is not None):
        corrected = (f'<div class="corrected">{_e(tr("detail_corrected_coords"))}: '
                     f"<b>{_coords_link(note.corrected_lat, note.corrected_lon)}</b></div>")
    return f'{title}<div class="facts">{rows}</div>{corrected}'


def _attributes(cache: Cache) -> str:
    attrs = sorted(cache.attributes,
                   key=lambda a: (not a.is_on, attribute_name(a).casefold()))
    if not attrs:
        return ""
    parts = []
    for attr in attrs:
        name = _e(attribute_name(attr))
        if use_attribute_icons():
            # Drawn at twice the shown size, to stay sharp on scaled screens.
            uri = _data_uri(get_attribute_image(attr.attribute_id, bool(attr.is_on), 48))
            parts.append(f'<span><img src="{uri}" width="24" height="24" alt="">{name}</span>')
        else:
            symbol, colour = ("✓", "#2e7d32") if attr.is_on else ("✗", "#c62828")
            parts.append(f'<span><b style="color:{colour}">{symbol}</b> {name}</span>')
    return _section(tr("filter_tab_attributes"), f'<div class="attrs">{"".join(parts)}</div>')


def _description(cache: Cache) -> str:
    parts = []
    for text, is_html in ((cache.short_description, cache.short_desc_html),
                          (cache.long_description, cache.long_desc_html)):
        if text and text.strip():
            parts.append(_foreign_html(text) if is_html
                         else f'<div class="text">{_e(text)}</div>')
    if not parts:
        return f'<p class="muted">{_e(tr("detail_no_description"))}</p>'
    return "<hr>".join(parts)


def _description_section(cache: Cache) -> str:
    return _section(tr("detail_tab_desc"), _description(cache))


def _hint(cache: Cache) -> str:
    """The hint, hidden behind its ROT13 text until it is clicked — or shown
    at once with "decode hints by default" switched on."""
    plain, cipher = (render_hint_breaks(t) for t in split_hint(cache.encoded_hints or ""))
    if not plain:
        return ""
    opened = " open" if get_settings().default_decode_hints else ""
    return _section(tr("detail_tab_hint"), (
        f"<details{opened}><summary>"
        f'<span class="when-closed">{_e(tr("detail_decode_btn"))}</span>'
        f'<span class="when-open">{_e(tr("detail_encode_btn"))}</span></summary>'
        f'<div class="text">{_e(plain)}</div></details>'
        f'<div class="text cipher">{_e(cipher)}</div>'
    ))


def _waypoint_distance(cache: Cache, wp: Waypoint) -> str:
    if (wp.latitude is None or wp.longitude is None
            or cache.latitude is None or cache.longitude is None):
        return ""
    here = (cache.latitude, cache.longitude, wp.latitude, wp.longitude)
    km = distance_km(*here)
    text = f"{km * 0.621371:.2f} mi" if get_settings().use_miles else f"{km:.2f} km"
    return f"{text} {bearing_direction(bearing(*here))}" if km >= 0.005 else text


def _waypoints(cache: Cache, *, hide_empty: bool = False) -> str:
    wps = sorted(cache.waypoints, key=lambda w: w.prefix or "")
    if not wps:
        if hide_empty:
            return ""
        return _section(tr("detail_tab_waypoints"),
                        f'<p class="muted">{_e(tr("detail_no_waypoints"))}</p>')
    head = "".join(f"<th>{_e(tr(key))}</th>" for key in (
        "wp_child_col_prefix", "col_name", "col_type", "filter_wp_comment",
        "detail_coords", "col_distance"))
    rows = []
    for wp in wps:
        # GPX files often carry the name in the description as well.
        texts = [t for t in (wp.description, wp.comment) if t and t.strip() and t != wp.name]
        coords = (_coords_link(wp.latitude, wp.longitude)
                  if wp.latitude is not None and wp.longitude is not None
                  else _e(tr("detail_wp_no_coords")))
        cells = (_e(wp.prefix or ""), _e(wp.name or ""), _e(wp.wp_type or "?"),
                 "".join(_maybe_html(t) for t in dict.fromkeys(texts)),
                 coords, _e(_waypoint_distance(cache, wp)))
        rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    return _section(tr("detail_tab_waypoints_count", count=len(wps)),
                    f'<table class="wps"><tr>{head}</tr>{"".join(rows)}</table>')


def _trackables(cache: Cache) -> str:
    items = sorted(cache.trackables, key=lambda t: t.name or "")
    if not items:
        return ""
    rows = []
    for t in items:
        ref = f" ({_link(f'https://coord.info/{t.ref}', t.ref)})" if t.ref else ""
        rows.append(f"<div>🐛 {_e(t.name or '?')}{ref}</div>")
    return _section(tr("detail_tab_trackables_count", count=len(items)), "".join(rows))


def _note(cache: Cache, images: list[Path]) -> str:
    text = (cache.user_note.note or "") if cache.user_note else ""
    return _section(tr("detail_tab_notes"), _maybe_html(text, images)) if text.strip() else ""


def _log_counts(logs: Iterable[Log]) -> str:
    counts = Counter(log.log_type or "?" for log in logs)
    return " · ".join(
        f'<b style="color:{LOG_COLOURS.get(name, "#555555")}">{_e(name)}</b> {n}'
        for name, n in counts.most_common())


def _logs(cache: Cache, *, short: bool = False) -> str:
    # Undated logs last, otherwise newest first — as in the Logs tab.
    logs = sorted(cache.logs, reverse=True,
                  key=lambda l: (l.log_date is not None, l.log_date and l.log_date.timestamp()))
    if not logs:
        return _section(tr("detail_tab_logs"), f'<p class="muted">{_e(tr("detail_no_logs"))}</p>')
    settings = get_settings()
    rows = []
    for log in logs:
        day = log_day(log, cache.found_date, cache.dnf_date, settings)
        date = format_date(day, settings.date_format) if day else "?"
        colour = LOG_COLOURS.get(log.log_type, "#555555")
        head = (f'<b style="color:{colour}">{_e(log.log_type or "")}</b> — '
                f'<b>{_e(log.finder or "?")}</b> <span class="muted">({_e(date)})</span>')
        # Escaped first, so only the links made here are markup.
        text = "" if short else (
            f'<div class="text">{_convert_markdown_links(_e((log.text or "").strip()))}</div>')
        rows.append(f'<div class="log">{head}{text}</div>')
    return _section(
        tr("detail_tab_logs_count", count=len(logs)),
        f'<p>{_log_counts(logs)}</p><div class="{"short" if short else "long"}">'
        f'{"".join(rows)}</div>')
