"""
src/opensak/stats/html.py — small HTML building blocks for reports (Qt-free).

Every value is escaped; only the strings a macro passes as page body or as
the parts of html.columns() are put in as they are (they are HTML the macro
built, e.g. with these functions or opensak.chart.*). page() brings a
stylesheet with a light and a dark theme, so a report needs no CSS of its
own.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Context, Decimal
from html import escape as _escape
from typing import Any, Mapping, Optional, Sequence

from opensak.stats import colors as color_scale

# The accent colour (light, dark): links and the bars of html.table{ bars = }.
ACCENT_COLORS = ("#2a78d6", "#3987e5")
# Stacked series 2-8 of opensak.chart.* in the dark theme (the light steps
# are charts.SERIES_COLORS; series 1 is the accent colour).
DARK_SERIES = ("#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767")
# html.table{ bars = }: inline styles only, so the HTML also works where no
# stylesheet is kept.
BAR_WIDTH = 120
# html.tabs(): the stylesheet shows the panel of the checked tab for this
# many tabs (CSS cannot count, so there is one rule per position).
MAX_TABS = 12

PAGE_CSS = """\
:root { --bg: #fcfcfb; --fg: #0b0b0b; --muted: #52514e; --line: #e4e3df;
        --accent: %(light)s; --chart-color: %(light)s; color-scheme: light; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #1a1a19; --fg: #f0efec; --muted: #c3c2b7; --line: #3a3a37;
          --accent: %(dark)s; --chart-color: %(dark)s; color-scheme: dark;
          %(series)s }
}
body { background: var(--bg); color: var(--fg); margin: 0 auto; max-width: 960px;
       padding: 24px 16px; font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
h1 { margin: 0 0 4px; font-size: 26px; }
h2 { margin: 36px 0 8px; font-size: 18px; }
p.sub { color: var(--muted); margin: 0 0 20px; }
a { color: var(--accent); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; }
.tile { border: 1px solid var(--line); border-radius: 8px; padding: 12px; }
.tile .value { font-size: 24px; font-weight: 600; font-variant-numeric: tabular-nums; }
.tile .label { color: var(--muted); font-size: 13px; }
.columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 24px; }
.table { overflow-x: auto; }
table { border-collapse: collapse; font-variant-numeric: tabular-nums; margin-top: 8px; }
th, td { padding: 3px 10px; border-bottom: 1px solid var(--line); text-align: left; }
th { color: var(--muted); font-weight: 600; }
td.num, th.num { text-align: right; }
svg { display: block; margin: 8px 0; }
footer { margin-top: 40px; color: var(--muted); font-size: 13px; }
.tabs { margin-top: 8px; }
.tabs > input { position: absolute; opacity: 0; pointer-events: none; }
.tabs > .tab { display: inline-block; padding: 6px 14px; margin: 0 2px 0 0; cursor: pointer;
                border: 1px solid var(--line); border-bottom: none; border-radius: 6px 6px 0 0;
                color: var(--muted); }
.tabs > input:checked + .tab { color: var(--fg); font-weight: 600; background: var(--line); }
.tabs > input:focus-visible + .tab { outline: 2px solid var(--accent); }
.tabs > .tab-panel { display: none; border-top: 1px solid var(--line); padding-top: 8px; }
%(tab_rules)s { display: block; }
@media print {
  .tabs > input, .tabs > .tab { display: none; }
  .tabs > .tab-panel { display: block; border-top: none; }
}
""" % {"light": ACCENT_COLORS[0], "dark": ACCENT_COLORS[1],
       "series": " ".join(f"--chart-color-{i + 2}: {c};" for i, c in enumerate(DARK_SERIES)),
       "tab_rules": ",\n".join(f".tabs > input:nth-of-type({i}):checked ~ .tab-panel:nth-of-type({i})"
                               for i in range(1, MAX_TABS + 1))}


class HtmlError(ValueError):
    """Arguments the HTML functions cannot use."""


def text(value: Any) -> str:
    """A cell value as text: nil → "", 3.0 → "3", 0.33333 → "0.33"."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value)
        if value.is_integer():
            return str(int(value))
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


def escape(value: Any) -> str:
    """*value* as text, with & < > " ' escaped."""
    return _escape(text(value), quote=True)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# format_number(): most digits after the decimal point, longest separator.
MAX_DECIMALS = 10
MAX_SEPARATOR = 3
# Enough digits for the largest float (about 1.8e308) with MAX_DECIMALS.
_DECIMAL_CONTEXT = Context(prec=400)


def _shown(value: Any) -> str:
    """*value* for an error message (a Lua table has no useful repr())."""
    return repr(value) if value is None or isinstance(value, (str, int, float)) else "a table"


def check_decimals(decimals: Any, what: str = "decimals") -> Optional[int]:
    """*decimals* as an int from 0 to MAX_DECIMALS (None stays None)."""
    if decimals is None:
        return None
    if isinstance(decimals, float) and decimals.is_integer():
        decimals = int(decimals)
    if not isinstance(decimals, int) or isinstance(decimals, bool) \
            or not 0 <= decimals <= MAX_DECIMALS:
        raise HtmlError(f"{what} must be a whole number from 0 to {MAX_DECIMALS}, "
                        f"got {_shown(decimals)}")
    return decimals


def check_separator(value: Any, what: str, empty: bool) -> str:
    """A thousands separator or decimal mark: a short string without digits."""
    if not isinstance(value, str) or len(value) > MAX_SEPARATOR \
            or (not value and not empty) or any(ch.isdigit() for ch in value):
        need = "a string" if empty else "a non-empty string"
        raise HtmlError(f"{what} must be {need} of at most {MAX_SEPARATOR} characters "
                        f"without digits, got {_shown(value)}")
    return value


def format_number(
    value: Any,
    decimals: Optional[int] = None,
    thousands: str = "",
    decimal: str = ".",
) -> str:
    """*value* (a number) as text with *decimals* digits after the decimal
    point, rounded half up (2.5 → "3"); without *decimals* as text() shows
    it (up to 2 decimals, trailing zeros dropped). *thousands* is put
    between groups of three digits, *decimal* is the decimal mark."""
    if not _is_number(value):
        raise HtmlError(f"format_number expects a number, got {_shown(value)}")
    decimals = check_decimals(decimals)
    thousands = check_separator(thousands, "thousands", empty=True)
    decimal = check_separator(decimal, "decimal", empty=False)
    if thousands and thousands == decimal:
        raise HtmlError("thousands and decimal must differ")
    if isinstance(value, float) and not math.isfinite(value):
        return text(value)
    if decimals is None:
        shown = text(value)
    else:
        # repr() is the shortest text that gives the float back, so 2.675
        # rounds to 2.68 as written, not to 2.67 as stored in binary.
        exact = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        shown = format(exact.quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP,
                                      context=_DECIMAL_CONTEXT), "f")
    sign, digits = ("-", shown[1:]) if shown.startswith("-") else ("", shown)
    whole, _, frac = digits.partition(".")
    if not whole.strip("0") and not frac.strip("0"):
        sign = ""                       # -0.4 with 0 decimals is "0", not "-0"
    if thousands:
        head = len(whole) % 3 or 3
        whole = thousands.join([whole[:head]] + [whole[i:i + 3]
                                                 for i in range(head, len(whole), 3)])
    return sign + whole + (decimal + frac if frac else "")


def _safe_url(value: Any) -> Optional[str]:
    url = text(value).strip()
    return url if url.lower().startswith(("https://", "http://")) else None


def _check_hex(color: Optional[str]) -> str:
    if color is None:
        return ACCENT_COLORS[0]
    if not isinstance(color, str) or len(color) not in (4, 7) or not color.startswith("#"):
        raise HtmlError(f'color must be "#rrggbb", got {color!r}')
    # Hex digits only: int(x, 16) would also take "+1f" or "1_f".
    if not all(ch in "0123456789abcdefABCDEF" for ch in color[1:]):
        raise HtmlError(f'color must be "#rrggbb", got {color!r}')
    return color


def _columns(columns: Any, rows: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    if columns is None:
        # Lua tables have no field order, so the fields are sorted.
        names = sorted({str(k) for row in rows for k in row})
        return [(n, n) for n in names]
    if not isinstance(columns, (list, tuple)) or not columns:
        raise HtmlError('columns must be a list, e.g. { "code", {"name", "Name"} }')
    result = []
    for col in columns:
        if isinstance(col, str):
            result.append((col, col))
        elif isinstance(col, (list, tuple)) and len(col) == 2 \
                and all(isinstance(c, str) for c in col):
            result.append((col[0], col[1]))
        else:
            raise HtmlError(f'a column is a field name or {{field, heading}}, got {col!r}')
    return result


def table(
    rows: Sequence[Mapping[str, Any]],
    columns: Any = None,
    link: Optional[Mapping[str, str]] = None,
    caption: Optional[str] = None,
    bars: Optional[Sequence[str]] = None,
    color: Optional[str] = None,
    decimals: Optional[Mapping[str, int]] = None,
    thousands: Optional[str] = None,
    decimal: Optional[str] = None,
) -> str:
    """*rows* as an HTML table. *columns* lists the fields to show, each a
    field name or {field, heading} (default: all fields, sorted). Number
    columns are right-aligned. *link* = {code = "url"} makes the code cell a
    link to the row's url field (http/https only). *bars* lists number
    fields that get a bar next to their value, scaled to the column's
    largest value (in *color*). *decimals* = {field = n} shows the numbers
    of a field with n decimals (format_number()); *thousands* and *decimal*
    are the separators of all numbers in the table. They change only the
    text of a cell: the value stays a number for alignment and bars."""
    if not isinstance(rows, (list, tuple)) or not all(isinstance(r, Mapping) for r in rows):
        raise HtmlError("rows must be a list of tables")
    cols = _columns(columns, rows)
    if decimals is None:
        decimals = {}
    if not isinstance(decimals, Mapping) or not all(isinstance(k, str) for k in decimals):
        raise HtmlError("decimals must be a table of field = digits, e.g. { sum = 0 }")
    shown_fields = {field for field, _ in cols}
    for field, digits in decimals.items():
        if field not in shown_fields:
            raise HtmlError(f"decimals: {field!r} is not a column of the table")
        check_decimals(digits, f"decimals.{field}")
    formatted = bool(decimals) or thousands is not None or decimal is not None
    sep = "" if thousands is None else thousands
    mark = "." if decimal is None else decimal
    if formatted:
        format_number(0, None, sep, mark)  # checks the separators before any row
    link = dict(link or {})
    bar_fields = list(bars or [])
    if not all(isinstance(b, str) for b in bar_fields):
        raise HtmlError('bars must be a list of field names, e.g. { "count" }')
    bar_color = _check_hex(color)
    bar_max = {
        f: max((r.get(f) for r in rows if _is_number(r.get(f))), default=0) for f in bar_fields
    }
    numeric = {
        field for field, _ in cols
        if any(r.get(field) is not None for r in rows)
        and all(_is_number(r.get(field)) for r in rows if r.get(field) is not None)
    }
    out = ['<div class="table"><table>']
    if caption:
        out.append(f"<caption>{escape(caption)}</caption>")
    out.append("<thead><tr>")
    for field, heading in cols:
        cls = ' class="num"' if field in numeric else ""
        out.append(f"<th{cls}>{escape(heading)}</th>")
        if field in bar_max:
            out.append("<th></th>")
    out.append("</tr></thead><tbody>")
    for row in rows:
        out.append("<tr>")
        for field, _ in cols:
            value = row.get(field)
            if formatted and _is_number(value):
                cell = _escape(format_number(value, decimals.get(field), sep, mark),
                               quote=True)
            else:
                cell = escape(value)
            if field in link:
                url = _safe_url(row.get(link[field]))
                if url:
                    cell = f'<a href="{_escape(url, quote=True)}">{cell}</a>'
            cls = ' class="num"' if field in numeric else ""
            out.append(f"<td{cls}>{cell}</td>")
            if field in bar_max:
                value = row.get(field)
                top = bar_max[field]
                share = max(value, 0) / top if _is_number(value) and top > 0 else 0
                out.append(
                    f'<td style="width:{BAR_WIDTH}px;padding-left:0">'
                    f'<span style="display:block;height:10px;width:{share * 100:.1f}%;'
                    f'background:{bar_color};border-radius:0 3px 3px 0"></span></td>'
                )
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def tiles(items: Sequence[Mapping[str, Any]]) -> str:
    """Key figures as tiles: a list of {label =, value =}."""
    if not isinstance(items, (list, tuple)):
        raise HtmlError('tiles expects a list, e.g. { {label = "finds", value = 42} }')
    out = ['<div class="tiles">']
    for item in items:
        if not isinstance(item, Mapping):
            raise HtmlError("each tile is a table {label =, value =}")
        out.append(f'<div class="tile"><div class="value">{escape(item.get("value"))}</div>'
                   f'<div class="label">{escape(item.get("label"))}</div></div>')
    out.append("</div>")
    return "".join(out)


def _html_parts(parts: Any, what: str) -> list[str]:
    if isinstance(parts, str):
        return [parts]
    if isinstance(parts, (list, tuple)) and all(isinstance(p, str) for p in parts):
        return list(parts)
    raise HtmlError(f"{what} must be a string or a list of strings")


def columns(parts: Sequence[str]) -> str:
    """Put the HTML *parts* side by side (one below the other on a narrow
    window)."""
    return '<div class="columns">' + "".join(
        f"<div>{p}</div>" for p in _html_parts(parts, "columns")
    ) + "</div>"


def tabs(items: Any, group: int = 1, open: Any = 1) -> str:
    """*items* (a list of {label, body}) as tabs: one panel shown at a time,
    tab number *open* (1 = the first) at the start. CSS only (radio buttons
    and labels, no script); the rules are in the stylesheet of page().
    *label* is escaped, *body* (a string or a list of strings) is put in as
    it is. *group* numbers the ids (tabs<group>-<i>): give each call on one
    page its own, so they never clash."""
    if not isinstance(items, (list, tuple)) or not items:
        raise HtmlError('tabs expects a list of { label = "...", body = "..." }')
    if len(items) > MAX_TABS:
        raise HtmlError(f"at most {MAX_TABS} tabs, got {len(items)}")
    if isinstance(open, float) and open.is_integer():
        open = int(open)
    if isinstance(open, bool) or not isinstance(open, int) or not 1 <= open <= len(items):
        raise HtmlError(f"open must be a tab number from 1 to {len(items)}, got {open!r}")
    group_id = f"tabs{group}"
    heads, panels = [], []
    for i, item in enumerate(items, 1):
        if not isinstance(item, Mapping):
            raise HtmlError(f"tab {i} must be a table {{ label =, body = }}")
        unknown = set(item) - {"label", "body"}
        if unknown:
            raise HtmlError(f"tab {i}: unknown key(s) {sorted(map(str, unknown))}; "
                            "valid: body, label")
        label = item.get("label")
        if label is None or label == "":
            raise HtmlError(f"tab {i} needs a label")
        body = item.get("body")
        parts = [] if body is None else _html_parts(body, f"the body of tab {i}")
        checked = " checked" if i == open else ""
        heads.append(f'<input type="radio" name="{group_id}" id="{group_id}-{i}"{checked}>'
                     f'<label class="tab" for="{group_id}-{i}">{escape(label)}</label>')
        panels.append(f'<div class="tab-panel">{"".join(parts)}</div>')
    return '<div class="tabs">' + "".join(heads) + "".join(panels) + "</div>"


def page(
    body: Any,
    title: str = "Report",
    subtitle: Optional[str] = None,
    css: Optional[str] = None,
    lang: str = "en",
    footer: Optional[str] = None,
) -> str:
    """A complete HTML page: *title* as <title> and heading, *subtitle*
    below it, then *body* (HTML, a string or a list of strings), then
    *footer*. *css* is added after the built-in stylesheet."""
    if not isinstance(lang, str) or not lang.replace("-", "").isalnum():
        raise HtmlError(f"lang must be a language code like \"en\", got {lang!r}")
    if css is not None and (not isinstance(css, str) or "</" in css):
        raise HtmlError("css must be a string without </")
    parts = [
        "<!doctype html>",
        f'<html lang="{lang}"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(title)}</title>",
        f"<style>\n{PAGE_CSS}{css or ''}\n</style></head><body>",
        f"<h1>{escape(title)}</h1>",
    ]
    if subtitle:
        parts.append(f'<p class="sub">{escape(subtitle)}</p>')
    parts.extend(_html_parts(body, "body"))
    if footer:
        parts.append(f"<footer>{escape(footer)}</footer>")
    parts.append("</body></html>")
    return "\n".join(parts)


def _rgba(color: str, alpha: float) -> str:
    """#rrggbb (or #rgb) + opacity → rgba(), for inline styles."""
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.2f})"


def matrix(
    data: Mapping[str, Any],
    shade: bool = True,
    percent: bool = False,
    totals: bool = False,
    row_title: Optional[str] = None,
    col_title: Optional[str] = None,
    color: Optional[str] = None,
    colors: Optional[Sequence[str]] = None,
) -> str:
    """A matrix (from stats.pivot) as an HTML table: the row and column
    values as headings, each cell shaded by its value (*shade*), shown as a
    share of all cells with *percent*, with a total row and column with
    *totals*. Cells that are 0 stay empty. *colors* (2 or 3 "#rrggbb")
    shades from a colour scale instead of one colour: the smallest value
    gets the first colour, the largest the last. Inline styles only."""
    if not isinstance(data, Mapping):
        raise HtmlError("matrix expects a table {rows =, cols =, cells =}, e.g. from stats.pivot")
    rows_, cols, cells = (data.get(k) for k in ("rows", "cols", "cells"))
    rows_ = [] if rows_ in (None, {}) else rows_
    cols = [] if cols in (None, {}) else cols
    cells = [] if cells in (None, {}) else cells
    if not isinstance(rows_, list) or not isinstance(cols, list) or not isinstance(cells, list) \
            or len(cells) != len(rows_) \
            or not all(isinstance(line, list) and len(line) == len(cols) for line in cells):
        raise HtmlError("matrix needs rows, cols and one line of cells per row")
    values = [[v if _is_number(v) else 0 for v in line] for line in cells]
    total = sum(sum(line) for line in values)
    top = max((v for line in values for v in line), default=0)
    scale = None
    if colors is not None:
        if color is not None:
            raise HtmlError("use either color or colors, not both")
        try:
            scale = color_scale.ColorScale(colors)
        except color_scale.ColorScaleError as exc:
            raise HtmlError(str(exc)) from None
    hex_color = _check_hex(color)
    low, high = color_scale.scale_values(values)

    def show(v: float) -> str:
        if not v:
            return ""
        if percent:
            share = 100 * v / total if total else 0
            # Half up: 12.5 % is shown as 13 %, not 12 %.
            return f"{share:.1f} %" if share < 10 else f"{math.floor(share + 0.5)} %"
        return text(v)

    cell_style = "text-align:center;min-width:34px;border:1px solid rgba(128,128,128,0.25)"
    corner = " \\ ".join(t for t in (row_title, col_title) if t)
    out = ['<div class="table"><table style="border-collapse:collapse">', "<thead><tr>",
           f'<th style="{cell_style}">{escape(corner)}</th>']
    out += [f'<th style="{cell_style}">{escape(c)}</th>' for c in cols]
    if totals:
        out.append(f'<th style="{cell_style}">Total</th>')
    out.append("</tr></thead><tbody>")
    for r, line in zip(rows_, values):
        out.append(f'<tr><th style="{cell_style}">{escape(r)}</th>')
        for v in line:
            style = cell_style
            if shade and v > 0 and scale is not None:
                fill = scale.at(color_scale.position(v, low, high))
                style += f";background:{fill};color:{color_scale.ink(fill)}"
            elif shade and v > 0 and top > 0:
                alpha = 0.12 + 0.88 * v / top
                style += f";background:{_rgba(hex_color, alpha)}"
                if alpha > 0.55:
                    style += ";color:#fff"
            out.append(f'<td style="{style}">{show(v)}</td>')
        if totals:
            out.append(f'<td style="{cell_style};font-weight:600">{show(sum(line))}</td>')
        out.append("</tr>")
    if totals:
        out.append(f'<tr><th style="{cell_style}">Total</th>')
        for j in range(len(cols)):
            out.append(f'<td style="{cell_style};font-weight:600">'
                       f'{show(sum(line[j] for line in values))}</td>')
        out.append(f'<td style="{cell_style};font-weight:600">{show(total)}</td></tr>')
    out.append("</tbody></table></div>")
    return "".join(out)
