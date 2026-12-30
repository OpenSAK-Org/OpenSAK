"""tests/unit-tests/test_macro_inspect_1275.py — opensak.inspect() and
opensak.log() with tables (#1275).

print() and opensak.log() used to show a table only as its address. These
tests pin down the text inspect() writes (inspect_text.py) and that log()
writes tables out the same way.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from opensak.macro import FolderPermission, MacroError, MacroRuntime
from opensak.macro.inspect_text import MAX_INSPECT_TEXT, TRUNCATED, inspect
from opensak.macro.runtime import _lua_describe


def _run(source: str) -> list[str]:
    out: list[str] = []
    MacroRuntime(MagicMock(), output=out.append).run(source)
    return out


def _show(expr: str, options: str = "") -> str:
    args = f"{expr}, {options}" if options else expr
    return "\n".join(_run(f"print(opensak.inspect({args}))"))


# ── scalars ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("expr, shown", [
    ("nil", "nil"), ("true", "true"), ("false", "false"),
    ("3", "3"), ("-7", "-7"), ("1.5", "1.5"), ("2.0", "2.0"), ("1e100", "1e+100"),
    ("math.huge", "inf"), ("-math.huge", "-inf"),
    ('"Zürich"', '"Zürich"'), ('""', '""'), ('"1"', '"1"'),
    (r'"a\"b\\c"', r'"a\"b\\c"'), (r'"x\ny\tz\r"', r'"x\ny\tz\r"'),
    (r'"\0\1\127"', r'"\0\1\127"'),
])
def test_scalars(expr, shown):
    assert _show(expr) == shown


def test_bytes_that_are_not_utf8_are_escaped():
    assert inspect(b"a\xff", lambda v: None) == r'"a\255"'


# ── strings that are not UTF-8 (#1517) ───────────────────────────────────────


@pytest.mark.parametrize("expr, shown", [
    (r'"a\xff"', r'"a\255"'),
    (r'"ü\xfc"', r'"ü\252"'),
    (r'"\xed\xa0\x80"', r'"\237\160\128"'),
    (r'{ "ok", "a\xff" }', r'{ "ok", "a\255" }'),
    (r'{ ["k\xff"] = 1, name = "ü" }', r'{ ["k\255"] = 1, name = "ü" }'),
    (r'{ a = { b = { "\xff" } }, [true] = "\xfe", f = print }',
     r'{ a = { b = { "\255" } }, f = <function>, [true] = "\254" }'),
])
def test_binary_strings(expr, shown):
    assert _show(expr) == shown


def test_table_with_binary_strings_inside_itself():
    out = _run('local t = { "\\xff" } t.me = t print(opensak.inspect(t))')
    assert out == [r'{ "\255", me = <cycle> }']


def test_inspect_of_binary_strings_ignores_replaced_library_functions():
    out = _run('type, next, string.gsub, utf8.len = nil\n'
               'print(opensak.inspect({ "\\xff" }))')
    assert out == [r'{ "\255" }']


def test_print_replaces_invalid_bytes():
    assert _run(r'print("a\xff", 1, "ü", nil, "\xfe")') == ["a\ufffd\t1\tü\tnil\t\ufffd"]
    assert _run(r'print(opensak.text.base64_decode("/wA="))') == ["\ufffd\0"]


def test_log_with_binary_strings():
    log: list[str] = []
    MacroRuntime(MagicMock(), output=lambda s: None, log=log.append).run(
        r'opensak.log("a\xff", 1, { "b\xff" })')
    assert log == ["a\ufffd\t1\t{ \"b\\255\" }"]


def test_error_with_a_binary_message_keeps_message_and_line():
    with pytest.raises(MacroError, match="^macro:2: a\ufffd") as info:
        _run('\nerror("a\\xff")')
    assert "UnicodeDecodeError" not in str(info.value)


def test_binary_error_message_caught_by_pcall_is_unchanged():
    assert _run(r'local ok, m = pcall(error, "a\xff", 0) print(ok, m == "a\xff")') \
        == ["false\ttrue"]


def test_binary_error_in_a_called_macro(tmp_path):
    (tmp_path / "sub.lua").write_text('error("a\\xff")', encoding="utf-8")
    out: list[str] = []
    runtime = MacroRuntime(MagicMock(), output=out.append, folder_permissions=[
        FolderPermission(str(tmp_path), read=True, write=False)])
    with pytest.raises(MacroError, match="sub.lua:1: a\ufffd"):
        runtime.run('opensak.run_macro("sub")', base_dir=tmp_path)
    runtime.run('print(select(2, pcall(opensak.run_macro, "sub")))', base_dir=tmp_path)
    assert "sub.lua:1: a\ufffd" in out[0]


@pytest.mark.parametrize("source", [
    r'opensak.text.trim("macro:1: \xff")',     # an argument, not an error message
    r'return "\xff"',
])
def test_other_binary_strings_are_not_taken_for_an_error_message(source):
    with pytest.raises(MacroError, match="UnicodeDecodeError"):
        _run(source)


def test_text_functions_still_refuse_binary_strings():
    with pytest.raises(MacroError, match="UnicodeDecodeError"):
        _run(r'opensak.text.trim("\xff")')


def test_functions():
    # lupa hands a coroutine to Python as a function object, so it shows as one too.
    assert _show("{ print, opensak.count, function() end, coroutine.create(function() end) }") \
        == "{ <function>, <function>, <function>, <function> }"


def test_true_and_one_are_different_keys():
    assert _show('{ "one", [true] = "yes", [false] = "no" }') \
        == '{ "one", [false] = "no", [true] = "yes" }'


# ── tables ───────────────────────────────────────────────────────────────────


def test_empty_table():
    assert _show("{}") == "{}"


def test_list_part_first_then_sorted_keys():
    assert _show('{ 10, 20, z = 1, a = 2, [5] = "five", [true] = 0, [1.5] = "x" }') \
        == '{ 10, 20, [1.5] = "x", [5] = "five", a = 2, z = 1, [true] = 0 }'


def test_list_with_gap_shows_keys_after_the_gap():
    assert _show("{ [1] = 'a', [2] = 'b', [4] = 'd' }") == '{ "a", "b", [4] = "d" }'


def test_string_keys_sort_naturally():
    assert _show("{ wp10 = 1, wp2 = 2, wp1 = 3 }") == "{ wp1 = 3, wp2 = 2, wp10 = 1 }"


def test_keys_that_are_not_names_are_bracketed():
    assert _show('{ ["end"] = 1, ["a b"] = 2, ["1x"] = 3, _ok = 4 }') \
        == '{ ["1x"] = 3, _ok = 4, ["a b"] = 2, ["end"] = 1 }'


def test_long_table_has_one_entry_per_line():
    assert _run("""
        local t = { name = "A cache with a rather long name", code = "GC12345",
                    tags = { "a", "b" } }
        print(opensak.inspect(t))
    """) == ['{\n'
             '  code = "GC12345",\n'
             '  name = "A cache with a rather long name",\n'
             '  tags = { "a", "b" }\n'
             '}']


def test_nested_long_tables_are_indented():
    assert _show('{ outer = { a = string.rep("x", 40), b = string.rep("y", 40) } }') == (
        '{\n'
        '  outer = {\n'
        f'    a = "{"x" * 40}",\n'
        f'    b = "{"y" * 40}"\n'
        '  }\n'
        '}'
    )


@pytest.mark.parametrize("indent, shown", [
    (0, '{ outer = { a = "%s", b = "%s" } }' % ("x" * 40, "y" * 40)),
    (4, '{\n    outer = {\n        a = "%s",\n        b = "%s"\n    }\n}' % ("x" * 40, "y" * 40)),
])
def test_indent_option(indent, shown):
    assert _show('{ outer = { a = string.rep("x", 40), b = string.rep("y", 40) } }',
                 f"{{ indent = {indent} }}") == shown


def test_cycle():
    assert _run("""
        local t = { name = "loop" }
        t.self = t
        t.child = { parent = t }
        print(opensak.inspect(t))
    """) == ['{ child = { parent = <cycle> }, name = "loop", self = <cycle> }']


def test_same_table_twice_is_not_a_cycle():
    assert _run("""
        local shared = { 1 }
        print(opensak.inspect({ a = shared, b = shared }))
    """) == ["{ a = { 1 }, b = { 1 } }"]


@pytest.mark.parametrize("depth, shown", [
    (1, "{ a = {...} }"),
    (2, "{ a = { b = {...} } }"),
    (3, "{ a = { b = { c = 1 } } }"),
])
def test_depth_option(depth, shown):
    assert _show("{ a = { b = { c = 1 } } }", f"{{ depth = {depth} }}") == shown


def test_default_depth_is_ten():
    assert _run("""
        local t = { 1 }
        for _ = 1, 11 do t = { t } end
        print(opensak.inspect(t, { indent = 0 }))
    """) == ["{ " * 10 + "{...}" + " }" * 10]


def test_metatables_are_ignored():
    assert _run("""
        local t = setmetatable({ x = 1 }, {
            __index = function() return "dflt" end,
            __tostring = function() return "custom" end,
            __pairs = function() error("not used") end })
        print(opensak.inspect(t))
    """) == ["{ x = 1 }"]


def test_table_keys_are_written_out():
    assert _show("{ [{ 1 }] = true }") == "{ [{ 1 }] = true }"


# ── limits and options ───────────────────────────────────────────────────────


def test_long_text_is_truncated():
    text = _show(f'string.rep("x", {MAX_INSPECT_TEXT})')
    assert text.endswith(TRUNCATED)
    assert len(text) == MAX_INSPECT_TEXT + len(TRUNCATED)


def test_huge_table_stops_walking_at_the_limit():
    from lupa.lua54 import LuaRuntime

    lua = LuaRuntime()
    table = lua.eval("(function() local t = {} for i = 1, 5000 do t[i] = i end return t end)()")
    text = inspect(table, _lua_describe(lua), limit=100)
    assert text.startswith("{\n  1,\n  2,\n")
    assert text.endswith(TRUNCATED)
    assert len(text) == 100 + len(TRUNCATED)


@pytest.mark.parametrize("options, message", [
    ("{ depth = 0 }", "depth must be a number from 1 to 100"),
    ("{ depth = 101 }", "depth must be a number from 1 to 100"),
    ("{ indent = 9 }", "indent must be a number from 0 to 8"),
    ("{ indent = true }", "indent must be a number"),
    ("{ width = 3 }", "unknown option"),
    ('"x"', "options must be a table"),
])
def test_bad_options(options, message):
    with pytest.raises(MacroError, match=message):
        _run(f"opensak.inspect({{}}, {options})")


# ── opensak.log ──────────────────────────────────────────────────────────────


def test_log_writes_tables_out():
    log: list[str] = []
    MacroRuntime(MagicMock(), output=lambda _: None, log=log.append).run(
        'opensak.log("caches:", { "GC1", "GC2" }, 3, nil, { n = { x = true } })')
    assert log == ['caches:\t{ "GC1", "GC2" }\t3\tnil\t{ n = { x = true } }']


def test_log_keeps_strings_unquoted():
    log: list[str] = []
    MacroRuntime(MagicMock(), output=lambda _: None, log=log.append).run(
        'opensak.log("plain", 1.5, true)')
    assert log == ["plain\t1.5\ttrue"]


def test_print_is_still_standard_lua():
    out = _run("print({})")
    assert out[0].startswith("<Lua table") or out[0].startswith("table:")
