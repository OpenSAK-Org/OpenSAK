"""tests/unit-tests/test_macro_api_compact_1426.py — the compact macro API
reference (#1426).

docs/macros/api-compact.md gives the facts of docs/macros/api.md without
examples, short enough for an AI chat that is
asked to write a macro (#1420). A hand-written short reference went wrong
in exactly these places: form field keys per type (`required` listed for
every field) and missing behaviour notes (opensak.filter{} returning 0 and
leaving the view unchanged). Both come from the registry now.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from opensak.macro.api_docs import (
    COMPACT_PATH,
    GENERATED_FILES,
    _first_sentence,
    render_api_compact,
    render_api_markdown,
)
from opensak.macro.cache_data import CACHE_FIELDS
from opensak.macro.child_write import CHILD_TABLES
from opensak.macro.db_schema import TABLES
from opensak.macro.forms import FIELD_KEY_DOCS, FIELD_TYPES
from opensak.macro.metadata import HEADER_KEYS, PERMISSIONS
from opensak.macro.runtime import API, API_VERSION, FILTER_KEY_DOCS


@pytest.fixture(scope="module")
def compact() -> str:
    return render_api_compact()


def test_compact_reference_is_a_generated_file():
    assert (COMPACT_PATH, render_api_compact) in GENERATED_FILES
    assert COMPACT_PATH == Path("docs/macros/api-compact.md")


def test_compact_reference_is_deterministic(compact):
    assert render_api_compact() == compact


def test_compact_reference_names_the_api_version(compact):
    assert f"API version: **{API_VERSION}**" in compact


def test_compact_reference_is_much_smaller_than_the_full_one(compact):
    assert len(compact) < len(render_api_markdown()) / 2


def test_compact_reference_has_no_examples(compact):
    assert "Example:" not in compact
    # The only code block is the macro header
    assert compact.count("```lua") == 1


@pytest.mark.parametrize("func", API, ids=[f.name for f in API])
def test_every_function_has_its_signature_line(compact, func):
    lines = compact.splitlines()
    head = f"- `opensak.{func.name}{':' if func.value else '('}"
    entry = [line for line in lines if line.startswith(head)]
    assert len(entry) == 1, head
    assert f"(API {func.since}" in entry[0]
    if func.deprecated:
        assert "deprecated, use" in entry[0]
    for p in (*func.params, *(q for form in func.overloads for q in form)):
        assert f"{p.name}: {p.type}" in compact


def test_every_filter_key_is_listed(compact):
    for doc in FILTER_KEY_DOCS:
        for key in doc.keys:
            assert f"`{key}`" in compact


def test_filter_without_matches_is_described(compact):
    # Missing from the hand-written reference of #1420
    assert "Number of matching caches (0 = view unchanged)." in compact
    assert "with 0 the view stays unchanged" in compact


def test_form_field_keys_are_listed_per_type(compact):
    # #1420: `required` was given for every field type; it only exists for some
    lines = {line.split(" — ")[0]: line for line in compact.splitlines()
             if line.startswith("- `") and (" — value " in line or " — no value;" in line)}
    for t in FIELD_TYPES:
        line = lines[f"- `{t.name}`"]
        assert ("`required`" in line) == ("required" in t.keys), t.name
        for key in t.keys:
            assert f"`{key}`" in line
    for doc in FIELD_KEY_DOCS:
        assert f"- `{doc.key}` (`{doc.type}`)" in compact


def test_form_cancel_is_described(compact):
    assert "Cancel, Esc, the close button and a button with `cancel = true` return nil." in compact


def test_cache_fields_tables_and_rows_are_listed(compact):
    for field in CACHE_FIELDS:
        assert f"- `{field.name}` (`{field.type}`)" in compact
    for table in TABLES:
        assert f"`{table.name}` — " in compact
        for column in table.columns:
            assert f"- `{column.name}` (" in compact
    for child in CHILD_TABLES:
        assert f"`opensak.{child.plural}()` rows" in compact


def test_fixed_values_are_listed(compact):
    for value in ('"Traditional Cache"', '"Found it"', '"Didn\'t find it"', '"Micro"'):
        assert value in compact


def test_header_and_permissions_are_listed(compact):
    for key in HEADER_KEYS:
        if not key.deprecated:
            assert f"-- {key.name}: " in compact
    for word in PERMISSIONS:
        assert f"- `{word}` — " in compact


def test_every_entry_is_one_line(compact):
    # Multi-line descriptions are joined, so an entry never breaks a list
    for line in compact.splitlines():
        assert line == line.rstrip()
        if line.startswith(("- ", "  - ")):
            assert "  " not in line.lstrip(" -"), line


@pytest.mark.parametrize("text, first", [
    ("One. Two.", "One."),
    ("Ends without a dot", "Ends without a dot"),
    ("Keeps abbreviations, e.g. This one. Then more.", "Keeps abbreviations, e.g. This one."),
    ("Calls opensak.filter() first. Then more.", "Calls opensak.filter() first."),
    ("Quoted `x`. `y` follows.", "Quoted `x`."),
])
def test_first_sentence(text, first):
    assert _first_sentence(text) == first
