"""tests/unit-tests/test_macro_html.py — opensak.html.*: escaped tables
(GSAK's SqlToHtml), tiles, columns and a complete page for write_text()."""

import pytest

from opensak.macro import MacroError, MacroRuntime
from opensak.stats import html as report_html


class FakeHost:
    def end_macro(self):
        pass

    def __getattr__(self, name):
        # Bound into the opensak table at every run, never called here.
        return lambda *args: None


def _run(source):
    out: list[str] = []
    MacroRuntime(FakeHost(), output=out.append).run(source)
    return out


def test_table_escapes_links_and_aligns_numbers():
    out = report_html.table(
        [{"code": "GC1", "n": 3.0, "url": "https://coord.info/GC1", "x": "<b>"},
         {"code": "GC2", "n": None, "url": "javascript:alert(1)", "x": None}],
        columns=["code", ["n", "Count"], "x"], link={"code": "url"})
    assert '<th class="num">Count</th>' in out and '<td class="num">3</td>' in out
    assert '<a href="https://coord.info/GC1">GC1</a>' in out
    assert "javascript" not in out and "<td>GC2</td>" in out
    assert "&lt;b&gt;" in out and "<b>" not in out
    default = report_html.table([{"b": 1, "a": 2}])
    assert default.index(">a<") < default.index(">b<")       # sorted field names


def test_table_bars():
    out = report_html.table([{"k": "x", "n": 2}, {"k": "y", "n": 8}],
                            columns=["k", "n"], bars=["n"], color="#ff0000")
    assert "width:25.0%;background:#ff0000" in out and "width:100.0%" in out
    with pytest.raises(report_html.HtmlError, match="color must be"):
        report_html.table([{"n": 1}], bars=["n"], color="#zzzzzz")


def test_tiles_columns_and_page():
    tiles = report_html.tiles([{"label": "finds", "value": 12}])
    assert '<div class="value">12</div><div class="label">finds</div>' in tiles
    assert report_html.columns(["<i>1</i>", "<i>2</i>"]) == \
        '<div class="columns"><div><i>1</i></div><div><i>2</i></div></div>'
    page = report_html.page(["<p>x</p>"], title="A & B", subtitle="<s>", footer="f")
    assert page.startswith("<!doctype html>") and "<title>A &amp; B</title>" in page
    assert "&lt;s&gt;" in page and "<p>x</p>" in page and "<footer>f</footer>" in page
    assert "prefers-color-scheme: dark" in page
    with pytest.raises(report_html.HtmlError, match="css"):
        report_html.page([], css="</style><script>")
    with pytest.raises(report_html.HtmlError, match="lang"):
        report_html.page([], lang='en"><script>')


@pytest.mark.parametrize("value, expected", [
    (None, ""), (True, "true"), (3.0, "3"), (1 / 3, "0.33"), (2.5, "2.5"), ("<&>", "&lt;&amp;&gt;"),
])
def test_escape(value, expected):
    assert report_html.escape(value) == expected


def test_html_functions_from_lua():
    out = _run("""
        local rows = {
            { code = "GC1", name = "A <1>", n = 2 },
            { code = "GC2", name = "B", n = 8, extra = { 1, 2 } },
        }
        print(opensak.html.escape("<a>"), opensak.html.escape(nil) == "", opensak.html.escape(2.0))
        local t = opensak.html.table(rows, { columns = { "code", {"n", "Finds"} }, bars = { "n" } })
        print(t:find("<td>GC1</td>", 1, true) ~= nil, t:find(">Finds</th>", 1, true) ~= nil,
              t:find("width:25.0%", 1, true) ~= nil, t:find("A &lt;1&gt;", 1, true) == nil)
        local all = opensak.html.table(rows)
        print(all:find("A &lt;1&gt;", 1, true) ~= nil)
        local page = opensak.html.page{ title = "R", body = "<p>b</p>",
            opensak.html.tiles{ { label = "x", value = 1 } },
            opensak.html.columns(t, "<i>2</i>") }
        print(page:find('<div class="tiles">', 1, true) < page:find("<p>b</p>", 1, true),
              page:find("<td>GC2</td>", 1, true) ~= nil, page:find("<i>2</i>", 1, true) ~= nil)
        print(opensak.html.columns({ "<a>", "<b>" }) == opensak.html.columns("<a>", "<b>"))
    """)
    assert out == [
        "&lt;a&gt;\ttrue\t2",
        "true\ttrue\ttrue\ttrue",
        "true",
        "true\ttrue\ttrue",
        "true",
    ]


@pytest.mark.parametrize("args, expected", [
    ((12345.678, 1, "'"), "12'345.7"),
    ((1234.5, 2, ".", ","), "1.234,50"),
    ((2.5, 0), "3"),                        # half up, not to even
    ((999.5, 0, ","), "1,000"),
    ((2.675, 2), "2.68"),                   # as written, not as stored in binary
    ((-0.4, 0), "0"),                       # no "-0"
    ((-1234.5, None, "'"), "-1'234.5"),
    ((1234567, None, " "), "1 234 567"),
    ((0.333, None), "0.33"),                # without decimals as text()
    ((3, 2), "3.00"),
    ((123, 0, "'"), "123"),
    ((1e20, 1, ","), "100,000,000,000,000,000,000.0"),
    ((float("inf"), 2, "'"), "inf"),
])
def test_format_number(args, expected):
    # #1432: fixed decimals, half up, thousands separator and decimal mark.
    assert report_html.format_number(*args) == expected


@pytest.mark.parametrize("kwargs, message", [
    ({"decimals": -1}, "decimals must be a whole number"),
    ({"decimals": 11}, "decimals must be a whole number"),
    ({"decimals": 1.5}, "decimals must be a whole number"),
    ({"thousands": "1"}, "thousands must be a string"),
    ({"thousands": "''''"}, "thousands must be a string"),
    ({"decimal": ""}, "decimal must be a non-empty string"),
    ({"thousands": ",", "decimal": ","}, "must differ"),
])
def test_format_number_errors(kwargs, message):
    with pytest.raises(report_html.HtmlError, match=message):
        report_html.format_number(1.5, **kwargs)


def test_table_number_format():
    # #1432: one consistent format per column; the column stays a number
    # column (right-aligned) and the bars use the exact value.
    rows = [{"y": "2024", "km": 12345.678, "n": 3, "s": "x"},
            {"y": "2025", "km": 56.5, "n": 1234.25, "s": "1.5"}]
    plain = report_html.table(rows, columns=["y", "km", "n", "s"], bars=["km"])
    assert ">12345.68<" in plain and ">56.5<" in plain        # unchanged without options
    out = report_html.table(rows, columns=["y", ["km", "Distance"], "n", "s"], bars=["km"],
                            decimals={"km": 0}, thousands="'", decimal=",")
    assert '<th class="num">Distance</th>' in out
    assert '<td class="num">12&#x27;346</td>' in out and '<td class="num">57</td>' in out
    assert '<td class="num">1&#x27;234,25</td>' in out    # not in decimals: up to 2
    assert "<td>2024</td>" in out and "<td>1.5</td>" in out  # text stays as it is
    assert "width:0.5%" in out                               # 56.5 / 12345.678
    with pytest.raises(report_html.HtmlError, match="'kms' is not a column"):
        report_html.table(rows, columns=["km"], decimals={"kms": 0})
    with pytest.raises(report_html.HtmlError, match="decimals.km must be"):
        report_html.table(rows, columns=["km"], decimals={"km": 20})
    with pytest.raises(report_html.HtmlError, match="decimal must be"):
        report_html.table([], columns=["km"], decimal="")


def test_number_format_from_lua():
    out = _run("""
        print(opensak.text.format_number(12345.678, 1, "'"), opensak.text.format_number(2.5, 0),
              opensak.text.format_number(1234.5, 2, ".", ","), opensak.text.format_number(7))
        local rows = { { year = "2024", km = 1234.56, n = 3 }, { year = "2025", km = 7.2, n = 9 } }
        local t = opensak.html.table(rows, { columns = { "year", {"km", "Distance, km"}, "n" },
                                             decimals = { km = 0 }, thousands = "'", bars = { "n" } })
        print(t:find('<td class="num">1&#x27;235</td>', 1, true) ~= nil,
              t:find('<td class="num">7</td>', 1, true) ~= nil,
              t:find('<th class="num">Distance, km</th>', 1, true) ~= nil)
    """)
    assert out == ["12'345.7\t3\t1.234,50\t7", "true\ttrue\ttrue"]


@pytest.mark.parametrize("call, message", [
    ('opensak.text.format_number("1")', "expects a number, got string"),
    ('opensak.text.format_number(nil)', "expects a number, got nil"),
    ('opensak.text.format_number(1, 11)', "decimals must be a whole number"),
    ('opensak.text.format_number(1, 0, {})', "thousands must be a string .* got a table"),
    ('opensak.html.table({ {n = 1} }, { columns = { "n" }, decimals = { 1 } })',
     "decimals must be a table of field = digits"),
    ('opensak.html.table({ {n = 1} }, { columns = { "n" }, decimals = { x = 1 } })',
     "'x' is not a column"),
    ('opensak.html.table({ {n = 1} }, { columns = { "n" }, thousands = 1 })',
     "thousands must be a string"),
    ('opensak.html.escape({})', "expects a string"),
    ('opensak.html.table("x")', "expects a list of rows"),
    ('opensak.html.table({ 1 })', "row 1 is not a table"),
    ('opensak.html.table({}, { nope = 1 })', r"unknown option\(s\) \['nope'\]"),
    ('opensak.html.table({}, { link = { code = 1 } })', "link must be a table"),
    ('opensak.html.table({ {n = 1} }, { columns = { "n" }, bars = "n" })', "bars must be a list"),
    ('opensak.html.table({ {n = 1} }, { columns = { "n" }, bars = { "n" }, color = "red" })',
     "color must be"),
    ('opensak.html.table({ {n = 1} }, { columns = { 1 } })', "a column is a field name"),
    ('opensak.html.tiles("x")', "tiles expects a list"),
    ('opensak.html.columns({ 1 })', "columns must be a string or a list of strings"),
    ('opensak.html.page("x")', "expects a table"),
    ('opensak.html.page{ titel = "x" }', r"unknown key\(s\) \['titel'\]"),
    ('opensak.html.page{ css = "</style>" }', "css must be"),
])
def test_html_errors_from_lua(call, message):
    with pytest.raises(MacroError, match=message):
        _run(call)
