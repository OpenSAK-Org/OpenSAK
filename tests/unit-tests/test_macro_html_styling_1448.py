"""tests/unit-tests/test_macro_html_styling_1448.py — #1448: a colour scale
for opensak.chart.heatmap() and opensak.html.matrix(), opensak.html.tabs()
and the styling hooks of opensak.html.page()."""

import re

import pytest

from opensak.macro import MacroError, MacroRuntime
from opensak.macro.runtime import API, API_VERSION
from opensak.stats import charts, colors
from opensak.stats import html as report_html

GREEN, YELLOW, RED = "#2e7d32", "#f9a825", "#c62828"
# 1 is the smallest value shown, 10 the largest, 0 is not drawn.
MATRIX = {"rows": ["1", "2"], "cols": ["1", "2", "3"], "cells": [[1, 0, 5.5], [10, 3, 0]]}


class FakeHost:
    def end_macro(self):
        pass

    def __getattr__(self, name):
        return lambda *args: None


def _run(source):
    out: list[str] = []
    MacroRuntime(FakeHost(), output=out.append).run(source)
    return out


# ── The colour scale ─────────────────────────────────────────────────────────

def test_two_colour_scale():
    scale = colors.ColorScale(["#000000", "#ffffff"])
    assert scale.at(0) == "#000000" and scale.at(1) == "#ffffff"
    assert scale.at(0.5) == "#808080"
    assert scale.at(-1) == "#000000" and scale.at(2) == "#ffffff"     # clamped
    assert colors.ColorScale(["#000", "#fff"]).at(1) == "#ffffff"     # short form


def test_three_colour_scale_has_its_middle_halfway():
    scale = colors.ColorScale([GREEN, YELLOW, RED])
    assert (scale.at(0), scale.at(0.5), scale.at(1)) == (GREEN, YELLOW, RED)
    # A quarter: halfway between green and yellow.
    assert scale.at(0.25) == "#94922c"
    assert colors.ColorScale(["#000000", "#ffffff", "#000000"]).at(0.75) == "#808080"


def test_position_and_ink():
    assert colors.position(5.5, 1, 10) == 0.5
    assert colors.position(3, 3, 3) == 1.0          # one value only: the top colour
    assert colors.scale_values([[0, 2], [7, -1]]) == (2, 7)
    assert colors.scale_values([[0]]) == (0.0, 0.0)
    assert colors.ink(GREEN) == colors.ink(RED) == colors.ink("#000000") == "#ffffff"
    assert colors.ink(YELLOW) == colors.ink("#ffffff") == "#111111"


@pytest.mark.parametrize("value", [
    ["#2e7d32"],                                    # one colour is no scale
    ["#000000", "#111111", "#222222", "#333333"],
    "#2e7d32",
    ["#2e7d32", "red"],
    ["#2e7d32", "#12345g"],
    ["#2e7d32", "#+1f+1f"],
])
def test_bad_scales_are_refused(value):
    with pytest.raises(colors.ColorScaleError, match="colors must be"):
        colors.ColorScale(value)


# ── chart.heatmap / html.matrix ──────────────────────────────────────────────

def _cell_fills(svg):
    return re.findall(r'style="fill:(#[0-9a-f]{6})"', svg)


def test_heatmap_colors_from_smallest_to_largest():
    svg = charts.heatmap(MATRIX, colors=[GREEN, YELLOW, RED])
    # Row by row; the cells with 0 are not filled.
    assert _cell_fills(svg) == [GREEN, YELLOW, RED, "#88902c"]
    filled = re.findall(r'<rect [^>]*style="fill:#[^>]*>', svg)
    assert filled and not any("fill-opacity" in r for r in filled)
    # Light text on green and red, dark text on yellow.
    inks = re.findall(r'font-size="12" fill="(#[0-9a-f]{6})">([\d.]+)<', svg)
    assert inks == [("#ffffff", "1"), ("#111111", "5.5"), ("#ffffff", "10"), ("#111111", "3")]


def test_heatmap_equal_values_get_the_last_colour():
    same = {"rows": ["1"], "cols": ["1", "2", "3"], "cells": [[4, 0, 4]]}
    assert _cell_fills(charts.heatmap(same, colors=[GREEN, YELLOW, RED])) == [RED, RED]


def test_colour_blind_scale_from_the_docs_is_readable():
    viridis = ["#440154", "#21918c", "#fde725"]
    svg = charts.heatmap(MATRIX, colors=viridis)
    assert _cell_fills(svg)[:3] == viridis
    # White on dark purple, dark on yellow, each with at least 4.5:1 contrast.
    assert colors.ink(viridis[0]) == "#ffffff" and colors.ink(viridis[2]) == "#111111"
    for fill in _cell_fills(svg):
        assert colors.contrast(fill, colors.ink(fill)) >= 4.5, fill


def test_heatmap_without_colors_is_unchanged():
    svg = charts.heatmap(MATRIX)
    assert "var(--chart-color" in svg and 'fill-opacity="1.00"' in svg
    assert not _cell_fills(svg)


def test_heatmap_color_and_colors_exclude_each_other():
    with pytest.raises(charts.ChartError, match="either color or colors"):
        charts.heatmap(MATRIX, color="#ff0000", colors=[GREEN, RED])
    with pytest.raises(charts.ChartError, match="colors must be"):
        charts.heatmap(MATRIX, colors=[GREEN])


def test_matrix_colors():
    out = report_html.matrix(MATRIX, colors=[GREEN, RED], totals=True)
    shaded = re.findall(r"background:(#[0-9a-f]{6});color:(#[0-9a-f]{6})\">([\d.]+)<", out)
    assert [(b, v) for b, _, v in shaded] == [(GREEN, "1"), ("#7a522d", "5.5"),
                                              (RED, "10"), ("#506a30", "3")]
    assert {c for _, c, _ in shaded} == {"#ffffff"}
    assert "rgba(" not in out.replace("rgba(128,128,128,0.25)", "")    # no opacity shading
    assert "background" not in report_html.matrix(MATRIX, colors=[GREEN, RED], shade=False)
    with pytest.raises(report_html.HtmlError, match="either color or colors"):
        report_html.matrix(MATRIX, color="#ff0000", colors=[GREEN, RED])
    with pytest.raises(report_html.HtmlError, match="colors must be"):
        report_html.matrix(MATRIX, colors=[GREEN, "#zzzzzz"])


# ── html.tabs ────────────────────────────────────────────────────────────────

def test_tabs():
    out = report_html.tabs([{"label": "Finds <1>", "body": "<p>a</p>"},
                            {"label": "Placed", "body": ["<i>1</i>", "<i>2</i>"]},
                            {"label": 3}])
    assert out.startswith('<div class="tabs">')
    assert '<input type="radio" name="tabs1" id="tabs1-1" checked>' in out
    assert 'id="tabs1-2">' in out and out.count(" checked") == 1
    assert '<label class="tab" for="tabs1-1">Finds &lt;1&gt;</label>' in out
    assert '<div class="tab-panel"><p>a</p></div>' in out
    assert '<div class="tab-panel"><i>1</i><i>2</i></div>' in out
    assert '<div class="tab-panel"></div>' in out
    # The inputs and labels come before the panels: the CSS needs that order.
    assert out.rindex("<label") < out.index('class="tab-panel"')


def test_tab_group_numbers_the_ids():
    first = report_html.tabs([{"label": "a", "body": ""}], group=1)
    second = report_html.tabs([{"label": "a", "body": ""}], group=2)
    assert 'id="tabs1-1"' in first and 'id="tabs2-1"' in second
    # Same input, same output: no random ids.
    assert report_html.tabs([{"label": "a"}], group=1) == report_html.tabs([{"label": "a"}])


@pytest.mark.parametrize("open_", [2, 2.0])
def test_tabs_open(open_):
    out = report_html.tabs([{"label": "a"}, {"label": "b"}, {"label": "c"}], open=open_)
    assert out.count(" checked") == 1 and 'id="tabs1-2" checked>' in out


@pytest.mark.parametrize("open_", [0, 3, 1.5, "2", True, None])
def test_tabs_open_must_be_a_tab_number(open_):
    with pytest.raises(report_html.HtmlError, match="open must be a tab number from 1 to 2"):
        report_html.tabs([{"label": "a"}, {"label": "b"}], open=open_)


@pytest.mark.parametrize("items, message", [
    ([], "tabs expects a list"),
    ("x", "tabs expects a list"),
    ([{"label": str(i), "body": ""} for i in range(report_html.MAX_TABS + 1)],
     f"at most {report_html.MAX_TABS} tabs"),
    (["<p>"], "tab 1 must be a table"),
    ([{"body": "x"}], "tab 1 needs a label"),
    ([{"label": "a"}, {"label": "", "body": "x"}], "tab 2 needs a label"),
    ([{"label": "a", "title": "x"}], "unknown key"),
    ([{"label": "a", "body": 3}], "the body of tab 1 must be a string"),
])
def test_tab_errors(items, message):
    with pytest.raises(report_html.HtmlError, match=message):
        report_html.tabs(items)


def test_page_stylesheet_shows_the_checked_tab():
    page = report_html.page([report_html.tabs([{"label": "a", "body": "x"}])])
    for i in (1, report_html.MAX_TABS):
        assert (f".tabs > input:nth-of-type({i}):checked ~ .tab-panel:nth-of-type({i})"
                in page)
    assert ".tabs > .tab-panel { display: none;" in page
    assert ".tabs > input:checked + .tab {" in page
    assert "@media print" in page


# ── From Lua ─────────────────────────────────────────────────────────────────

def test_from_lua():
    out = _run(f"""
        local m = {{ rows = {{"1", "2"}}, cols = {{"1", "2"}}, cells = {{ {{1, 0}}, {{3, 2}} }} }}
        local svg = opensak.chart.heatmap(m, {{ colors = {{ "{GREEN}", "{RED}" }} }})
        print(svg:find("fill:{GREEN}", 1, true) ~= nil, svg:find("fill:{RED}", 1, true) ~= nil)
        local html = opensak.html.matrix(m, {{ colors = {{ "{GREEN}", "{YELLOW}", "{RED}" }} }})
        print(html:find("background:{YELLOW}", 1, true) ~= nil)
        local tabs = opensak.html.tabs{{
            {{ label = "Finds", body = svg }},
            {{ label = "Table", body = {{ html, "<p>x</p>" }} }},
        }}
        print(select(2, tabs:gsub('type="radio"', "")), tabs:find("<p>x</p>", 1, true) ~= nil)
        print(opensak.html.tabs{{ {{ label = "a" }} }} ~= opensak.html.tabs{{ {{ label = "a" }} }})
    """)
    assert out == ["true\ttrue", "true", "2\ttrue", "true"]


TABS_MACRO = """
    print(opensak.html.tabs{ { label = "a" } })
    print(opensak.html.tabs{ open = 2, { label = "b" }, { label = "c" } })
"""


def test_tab_ids_are_numbered_per_run():
    first = _run(TABS_MACRO)
    assert 'id="tabs1-1" checked>' in first[0]
    assert 'id="tabs2-1">' in first[1] and 'id="tabs2-2" checked>' in first[1]
    # Run twice by the same runtime: the numbers start again at 1.
    out: list[str] = []
    rt = MacroRuntime(FakeHost(), output=out.append)
    rt.run(TABS_MACRO)
    rt.run(TABS_MACRO)
    assert out == first + first


@pytest.mark.parametrize("call, message", [
    ('opensak.chart.heatmap({rows = {1}, cols = {1}, cells = {{1}}}, '
     '{ color = "#ff0000", colors = {"#000000", "#ffffff"} })',
     "opensak.chart.heatmap: use either color or colors"),
    ('opensak.chart.heatmap({rows = {1}, cols = {1}, cells = {{1}}}, { colors = {"#000000"} })',
     "opensak.chart.heatmap: colors must be a list of 2 or 3"),
    ('opensak.html.matrix({rows = {1}, cols = {1}, cells = {{1}}}, { colors = "#000000" })',
     "opensak.html.matrix: colors must be a list of 2 or 3"),
    ("opensak.html.tabs{}", "opensak.html.tabs: tabs expects a list"),
    ('opensak.html.tabs{ { body = "x" } }', "opensak.html.tabs: tab 1 needs a label"),
    ('opensak.html.tabs{ open = 3, { label = "a" }, { label = "b" } }',
     "opensak.html.tabs: open must be a tab number from 1 to 2, got 3"),
    ('opensak.html.tabs{ first = 1, { label = "a" } }',
     "opensak.html.tabs: unknown key(s) ['first']; valid: open"),
    ('opensak.html.tabs("x")', "opensak.html.tabs: tabs expects a list"),
])
def test_errors_from_lua(call, message):
    with pytest.raises(MacroError, match=re.escape(message)):
        _run(call)


def test_api_registry():
    funcs = {f.name: f for f in API}
    assert funcs["html.tabs"].since == 6 <= API_VERSION
    for name in ("chart.heatmap", "html.matrix"):
        assert (6, "added `colors`") in funcs[name].changed
        assert "colors?: string[]" in funcs[name].params[1].type
    page = funcs["html.page"].description
    for hook in ("--bg", "--fg", "--muted", "--line", "--accent", "--chart-color",
                 "--chart-color-2", ".tiles", ".tile", ".columns", ".table", "td.num",
                 ".tabs", ".tab", ".tab-panel", "p.sub", "footer"):
        assert f"`{hook}" in page, hook
    assert "`@media (prefers-color-scheme: dark)`" in page
    assert "stable from API 6" in page
    heatmap = funcs["chart.heatmap"].description
    assert "not from 0" in heatmap and "colour-blind" in heatmap
    assert "`open`" in funcs["html.tabs"].description
