"""
src/opensak/stats/colors.py — colour scales for the cells of
opensak.chart.heatmap() and opensak.html.matrix() (Qt-free).

A scale has 2 colours (low → high) or 3 (low → middle → high, a diverging
scale). Colours are interpolated in sRGB. The text on a cell is white or
near-black, whichever has more contrast to the cell's fill (WCAG 2 relative
luminance), since a fixed fill does not follow the page's light/dark theme.
"""

from __future__ import annotations

from typing import Any, Sequence

# Text colours on a filled cell: the one with more contrast wins.
LIGHT_INK = "#ffffff"
DARK_INK = "#111111"
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")


class ColorScaleError(ValueError):
    """A list of colours that is not a scale."""


def _rgb(color: Any) -> tuple[int, int, int]:
    if not isinstance(color, str) or len(color) not in (4, 7) or not color.startswith("#") \
            or not all(ch in _HEX_DIGITS for ch in color[1:]):
        raise ColorScaleError(f'colors must be "#rrggbb" colours, got {color!r}')
    c = color[1:]
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


class ColorScale:
    """2 or 3 colours; at(t) is the colour at 0 ≤ t ≤ 1."""

    def __init__(self, colors: Any) -> None:
        if not isinstance(colors, (list, tuple)) or len(colors) not in (2, 3):
            raise ColorScaleError(
                'colors must be a list of 2 or 3 "#rrggbb" colours, e.g. '
                f'{{"#2e7d32", "#c62828"}}, got {colors!r}')
        self.stops = [_rgb(c) for c in colors]

    def at(self, t: float) -> str:
        """The colour at *t* (clamped to 0..1) as "#rrggbb"."""
        t = min(max(t, 0.0), 1.0)
        segments = len(self.stops) - 1
        i = min(int(t * segments), segments - 1)
        local = t * segments - i
        a, b = self.stops[i], self.stops[i + 1]
        return "#" + "".join(f"{round(x + (y - x) * local):02x}" for x, y in zip(a, b))


def position(value: float, low: float, high: float) -> float:
    """Where *value* lies between *low* (0) and *high* (1); 1 if they are
    equal, so a single value gets the colour of the largest."""
    return 1.0 if high <= low else (value - low) / (high - low)


def _luminance(color: str) -> float:
    def channel(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(v) for v in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG 2 contrast ratio of two "#rrggbb" colours (1 to 21)."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def ink(fill: str) -> str:
    """The text colour for a cell filled with *fill*: white or near-black."""
    return LIGHT_INK if contrast(fill, LIGHT_INK) >= contrast(fill, DARK_INK) else DARK_INK


def scale_values(values: Sequence[Sequence[float]]) -> tuple[float, float]:
    """(smallest, largest) of the values > 0 — empty cells are not drawn
    and do not count; (0, 0) if there are none."""
    shown = [v for line in values for v in line if v > 0]
    return (min(shown), max(shown)) if shown else (0.0, 0.0)
