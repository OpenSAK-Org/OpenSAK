"""#195: Quick Filter — a filter from one cell of the cache list."""

from datetime import date, datetime

import pytest

from opensak.db.models import Cache, UserNote
from opensak.filters.engine import (
    AvailabilityFilter,
    AvailableFilter,
    BaseFilter,
    CacheTypeFilter,
    CountryFilter,
    CountyFilter,
    DateFilter,
    DifficultyFilter,
    FilterSet,
    FoundFilter,
    NotFoundFilter,
    StateFilter,
)
from opensak.filters.quick import (
    add_to_filterset,
    filter_for_column,
    filter_for_custom_field,
    flag_value,
)


def _cache(**values) -> Cache:
    defaults = dict(gc_code="GC1", name="One", found=False, available=True, archived=False,
                    premium_only=False)
    return Cache(**{**defaults, **values})


def _filter(column: str, **values) -> BaseFilter:
    f = filter_for_column(_cache(**values), column)
    assert f is not None
    return f


# ── A filter from a cell ──────────────────────────────────────────────────────

@pytest.mark.parametrize("column, value, other", [
    ("gc_code", "GC1A", "GC1AB"),
    ("name", "Canyon", "Canyon View"),
    ("country", "United States", "Denmark"),
    ("state", "Idaho", "Utah"),
    ("county", "Canyon", "Canyon County"),
    ("placed_by", "Bob", "Bobby"),
    ("owner_name", "Bob", None),
    ("user_data_1", "a", "ab"),
    ("user_data_4", "a", ""),
    ("gc_note", "line\nbreak", "line"),
    ("cache_type", "Unknown Cache", "Multi-cache"),
    ("container", "Micro", "Small"),
    ("difficulty", 2.5, 3.0),
    ("terrain", 1.0, 1.5),
    ("found", True, False),
    ("found", False, True),
    ("premium_only", True, False),
    ("premium_only", False, True),
    ("archived", True, False),
    ("archived", False, True),
    ("user_flag", True, False),
    ("locked", False, True),
    ("dnf", True, None),
    ("first_to_find", True, False),
    ("favorite_points", 7, 8),
    ("favorite_points", None, 1),
    ("elevation", 100.4, 102.0),
    ("hidden_date", datetime(2020, 5, 1, 9), datetime(2020, 5, 2)),
    ("found_date", datetime(2020, 5, 1), None),
])
def test_filter_keeps_only_the_cells_value(column, value, other):
    f = _filter(column, **{column: value})
    assert f.matches(_cache(**{column: value}))
    assert not f.matches(_cache(**{column: other}))


@pytest.mark.parametrize("column, attribute", [
    ("last_log", "last_log_date"), ("changed_date", "last_updated"),
    ("creation_date", "imported_at"), ("last_gpx_update", "last_gpx_update"),
])
def test_date_columns_named_differently(column, attribute):
    f = _filter(column, **{attribute: datetime(2020, 5, 1, 12)})
    assert isinstance(f, DateFilter)
    assert f.date1 == date(2020, 5, 1) and not isinstance(f.date1, datetime)


def test_corrected_and_notes():
    plain, corrected = _cache(), _cache()
    corrected.user_note = UserNote(is_corrected=True, note=" solved \n")
    for column in ("corrected", "notes"):
        for this, that in ((plain, corrected), (corrected, plain)):
            f = filter_for_column(this, column)
            assert f is not None and f.matches(this) and not f.matches(that)


@pytest.mark.parametrize("value", [None, ""])
def test_empty_text_cell_filters_on_empty(value):
    f = _filter("county", county=value)
    assert f.matches(_cache(county=None)) and f.matches(_cache(county=""))
    assert not f.matches(_cache(county="Canyon"))


def test_value_with_surrounding_whitespace_still_matches_its_own_cache():
    assert _filter("name", name="Canyon ").matches(_cache(name="Canyon "))
    assert filter_for_column(_cache(name="  "), "name") is None


@pytest.mark.parametrize("column", [
    "distance", "bearing", "latitude", "log_count", "row_number", "last_four_logs",
    "trackables", "hidden_date", "elevation", "difficulty", "cache_type",
])
def test_no_filter_for_unsupported_column_or_missing_value(column):
    assert filter_for_column(_cache(), column) is None


def test_unknown_premium_status_has_no_filter():
    assert filter_for_column(_cache(premium_only=None), "premium_only") is None


def test_flag_value():
    assert flag_value(_cache(found=True), "found") is True
    assert flag_value(_cache(dnf=None), "dnf") is False
    assert flag_value(_cache(), "country") is None


@pytest.mark.parametrize("type_, value, other", [
    ("boolean", 1, 0), ("boolean", None, 1),
    ("string", "abc", "abcd"), ("string", None, "x"), ("string", "abc ", "x"),
    ("integer", 3, 4), ("real", 1.25, 1.5),
    ("date", "2020-05-01", "2020-05-02"),
])
def test_custom_field(type_, value, other):
    f = filter_for_custom_field("Mine", type_, value)
    assert f is not None and f.field == "Mine"
    assert f.match_value(value) and not f.match_value(other)


@pytest.mark.parametrize("type_, value", [
    ("integer", None), ("real", "junk"), ("date", None), ("date", ""), ("string", "  "),
])
def test_custom_field_without_a_usable_value(type_, value):
    assert filter_for_custom_field("Mine", type_, value) is None


# ── Adding to the active filter ───────────────────────────────────────────────

def test_add_narrows_step_by_step():
    # The example of the issue.
    canyon_id = _cache(country="United States", state="Idaho", county="Canyon")
    canyon_tx = _cache(country="United States", state="Texas", county="Canyon")
    ada = _cache(country="United States", state="Idaho", county="Ada")
    fs = FilterSet()
    for column in ("country", "county", "state"):
        f = filter_for_column(canyon_id, column)
        assert f is not None
        fs = add_to_filterset(fs, f)
    assert len(fs) == 3
    assert [fs.matches(c) for c in (canyon_id, canyon_tx, ada)] == [True, False, False]


def test_add_leaves_the_active_filterset_alone():
    active = FilterSet().add(CountryFilter("United"))
    add_to_filterset(active, StateFilter("Idaho", "equals"))
    assert len(active) == 1


def test_add_replaces_a_condition_it_implies():
    active = FilterSet().add(CountryFilter("United")).add(CountyFilter("Canyon"))
    fs = add_to_filterset(active, CountryFilter("United States", "equals"))
    assert [(f.filter_type, f.op) for f in fs._filters] == [
        ("county", "contains"), ("country", "equals")]


def test_add_replaces_the_opposite_answer():
    fs = add_to_filterset(FilterSet().add(FoundFilter()), NotFoundFilter())
    assert [type(f) for f in fs._filters] == [NotFoundFilter]


def test_add_keeps_conditions_the_value_does_not_imply():
    day = DateFilter("hidden_date", "equal", date(2020, 5, 1))
    compare = DateFilter("hidden_date", "compare", other_field="found_date")
    other_field = DateFilter("found_date", "during", amount=1, unit="years")
    fs = add_to_filterset(FilterSet().add(compare).add(other_field), day)
    assert fs._filters == [compare, other_field, day]

    contains = CountryFilter("United", "contains")
    starts = CountryFilter("U", "starts_with")
    assert add_to_filterset(FilterSet().add(starts), contains)._filters == [starts, contains]


@pytest.mark.parametrize("old", [AvailableFilter(), AvailabilityFilter(True, False, False)])
def test_add_not_archived_does_not_bring_back_disabled_caches(old):
    fs = add_to_filterset(FilterSet().add(old), _filter("archived", archived=False))
    assert len(fs) == 1
    assert fs.matches(_cache())
    assert not fs.matches(_cache(available=False))


@pytest.mark.parametrize("active", [FilterSet("AND", negate=True), FilterSet("OR")])
def test_add_to_an_inverted_or_an_or_filter(active):
    active.add(CacheTypeFilter(["Multi-cache"])).add(DifficultyFilter(4.0, 5.0))
    fs = add_to_filterset(active, CountryFilter("Denmark", "equals"))
    for c in (
        _cache(cache_type="Multi-cache", difficulty=2.0, country="Denmark"),
        _cache(cache_type="Multi-cache", difficulty=4.0, country="Denmark"),
        _cache(cache_type="Multi-cache", difficulty=2.0, country="Norway"),
    ):
        assert fs.matches(c) == (active.matches(c) and c.country == "Denmark")


# ── The right-click menu ──────────────────────────────────────────────────────

@pytest.fixture
def quick_menu(qtbot, monkeypatch):
    """Right-click a cell of *column*; returns (view, Quick filter submenu)."""
    import opensak.lang as lang
    from opensak.gui import cache_table as ct
    from opensak.lang.en import STRINGS

    monkeypatch.setattr(lang, "_translations", STRINGS)
    menus: list = []

    class _Menu(ct.QMenu):
        def __init__(self, *args):
            super().__init__(*args)
            menus.append(self)

        def exec(self, *args):
            return None

    monkeypatch.setattr(ct, "QMenu", _Menu)

    def open_on(cache, column):
        monkeypatch.setattr(ct, "_get_active_columns", lambda: ["gc_code", column])
        view = ct.CacheTableView()
        qtbot.addWidget(view)
        view.resize(600, 200)
        view.load_caches([cache])
        view.show()
        view._show_context_menu(view.visualRect(view._model.index(0, 1)).center())
        return view, menus[-1].actions()[0].menu()

    return open_on


@pytest.mark.parametrize("column, values, title", [
    ("country", {"country": "United States"}, "Country = United States"),
    ("found", {"found": True}, "Found = Yes"),
    ("corrected", {}, "Corrected coordinates = No"),
    ("cache_type", {"cache_type": "Unknown Cache"}, "Type = Mystery Cache"),
    ("county", {"county": None}, "County = Is empty"),
    ("placed_by", {"placed_by": "A & B"}, "Placed by = A && B"),
    ("placed_by", {"placed_by": "x" * 60}, "Placed by = " + "x" * 39 + "…"),
])
def test_menu_names_the_cell(quick_menu, column, values, title):
    _view, menu = quick_menu(_cache(**values), column)
    assert menu.title() == f"🔍  Quick filter: {title}"
    assert menu.isEnabled()


def test_menu_is_disabled_for_an_unsupported_column(quick_menu):
    _view, menu = quick_menu(_cache(), "log_count")
    assert not menu.isEnabled()


@pytest.mark.parametrize("action, add", [(0, False), (1, True)])
def test_menu_emits_the_filter(quick_menu, qtbot, action, add):
    view, menu = quick_menu(_cache(country="Denmark"), "country")
    with qtbot.waitSignal(view.quick_filter_requested, timeout=1000) as blocker:
        menu.actions()[action].trigger()
    f, emitted_add = blocker.args
    assert (f.filter_type, f.text, f.op, emitted_add) == ("country", "Denmark", "equals", add)
