"""tests/unit-tests/test_macro_api_reference_1426.py — opensak.api_reference()
(#1426).

A macro reads the compact API reference (docs/macros/api-compact.md) of the
build it runs in, e.g. to put it into a prompt for an AI chat (#1420), so
the prompt always describes the API the user has.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from opensak.macro import MacroRuntime
from opensak.macro.api_docs import render_api_compact
from opensak.macro.headless import HeadlessHost
from opensak.macro.runtime import API, API_VERSION


def _run(source: str, host=None) -> list[str]:
    out: list[str] = []
    MacroRuntime(host or MagicMock(), output=out.append).run(source)
    return out


def test_returns_the_compact_reference():
    compact = render_api_compact()
    out = _run("local ref = opensak.api_reference()\nprint(type(ref), #ref)\nprint(ref)")
    assert out[0] == f"string\t{len(compact.encode('utf-8'))}"
    assert "\n".join(out[1:]) == compact


def test_lists_itself_and_the_current_api_version():
    ref = _run("print(opensak.api_reference())")
    text = "\n".join(ref)
    assert f"API version: **{API_VERSION}**" in text
    assert "- `opensak.api_reference() → string`" in text


def test_works_headless():
    out = _run("print(opensak.api_reference() == opensak.api_reference())",
               host=HeadlessHost())
    assert out == ["true"]


def test_registered_in_api_6_without_feature_flag():
    func = next(f for f in API if f.name == "api_reference")
    assert func.since == 6 <= API_VERSION
    assert func.flag is None
    assert func.returns and func.returns[0] == "string"
