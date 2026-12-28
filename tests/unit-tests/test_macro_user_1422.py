"""tests/unit-tests/test_macro_user_1422.py — opensak.user() (#1422).

A macro reads the user's geocaching name and finder ID from Settings →
General instead of asking for them, e.g. to find the user's own logs.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from opensak.gui.settings import get_settings
from opensak.macro import MacroRuntime
from opensak.macro.api_docs import render_api_markdown, render_lua_stub
from opensak.macro.headless import HeadlessHost
from opensak.macro.runtime import API, API_VERSION
from opensak.settings_store import get_store

SHOW = ("local u = opensak.user()\n"
        "print('[' .. u.name .. ']', '[' .. u.finder_id .. ']', type(u.finder_id))")


def _run(source: str, host=None) -> list[str]:
    out: list[str] = []
    MacroRuntime(host or MagicMock(), output=out.append).run(source)
    return out


def _account(name: str, finder_id: str) -> None:
    settings = get_settings()
    settings.gc_username, settings.gc_finder_id = name, finder_id


@pytest.mark.parametrize("name, finder_id, expected", [
    ("Tester", "999", "[Tester]\t[999]\tstring"),
    ("Tester", "", "[Tester]\t[]\tstring"),
    ("", "999", "[]\t[999]\tstring"),
    ("", "", "[]\t[]\tstring"),
])
def test_returns_the_account_from_settings(name, finder_id, expected):
    _account(name, finder_id)
    assert _run(SHOW) == [expected]


def test_nothing_configured_gives_empty_strings():
    assert _run(SHOW) == ["[]\t[]\tstring"]


def test_spaces_around_the_stored_values_are_removed():
    # Written directly to the store, as an older or hand-edited settings
    # file can hold them; the Settings setters strip already.
    get_store().set("user.gc_username", "  Tester ")
    get_store().set("user.gc_finder_id", " 999  ")
    assert _run(SHOW) == ["[Tester]\t[999]\tstring"]


def test_a_numeric_finder_id_in_the_store_comes_back_as_text():
    get_store().set("user.gc_finder_id", 999)
    assert _run(SHOW) == ["[]\t[999]\tstring"]


def test_a_change_in_settings_applies_to_the_next_call():
    _account("Before", "1")
    runtime = MacroRuntime(MagicMock(), output=(out := []).append)
    runtime.run("print(opensak.user().name)")
    _account("After", "2")
    runtime.run("print(opensak.user().name)")
    assert out == ["Before", "After"]


def test_changing_the_table_changes_no_setting():
    _account("Tester", "999")
    assert _run("local u = opensak.user()\n"
                "u.name = 'Other'; u.finder_id = '1'\n"
                "print(opensak.user().name, opensak.user().finder_id)") == ["Tester\t999"]
    settings = get_settings()
    assert (settings.gc_username, settings.gc_finder_id) == ("Tester", "999")


def test_works_headless():
    _account("Tester", "999")
    assert _run(SHOW, host=HeadlessHost()) == ["[Tester]\t[999]\tstring"]


def test_registered_in_api_6_without_permission():
    func = next(f for f in API if f.name == "user")
    assert func.since == 6 <= API_VERSION
    assert func.flag is None


def test_documented_in_docs_and_stub():
    assert "opensak.user()" in render_api_markdown()
    stub = render_lua_stub()
    assert "---@class opensak.User" in stub
    assert "---@return opensak.User" in stub
