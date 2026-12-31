"""
src/opensak/filters/quick.py — GSAK's Quick Filter (#195): a filter made from
one cell of the cache list, and adding it to the active filter.

Only columns that the "Set filter" dialog has a condition for are supported,
so a quick filter can be opened, changed and saved there like any other.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

from opensak.db.models import Cache
from opensak.filters.engine import (
    DATE_FILTER_FIELDS,
    ArchivedFilter,
    AvailabilityFilter,
    AvailableFilter,
    BaseFilter,
    CacheTypeFilter,
    ContainerFilter,
    CountryFilter,
    CountyFilter,
    CustomFieldFilter,
    DateFilter,
    DifficultyFilter,
    DnfFilter,
    ElevationFilter,
    FavoritePointsFilter,
    FilterSet,
    FoundFilter,
    FtfFilter,
    GcCodeFilter,
    GcNoteFilter,
    HasCorrectedFilter,
    LockedFilter,
    NameFilter,
    NoCorrectedFilter,
    NonPremiumFilter,
    NotFoundFilter,
    OwnerFilter,
    PlacedByFilter,
    PremiumFilter,
    StateFilter,
    TerrainFilter,
    TextMatchFilter,
    UserData1Filter,
    UserData2Filter,
    UserData3Filter,
    UserData4Filter,
    UserFlagFilter,
    UserNoteFilter,
)

# Cache list column → the text filter on it.
_TEXT_COLUMNS: dict[str, type[TextMatchFilter]] = {
    "gc_code": GcCodeFilter,
    "name": NameFilter,
    "country": CountryFilter,
    "state": StateFilter,
    "county": CountyFilter,
    "placed_by": PlacedByFilter,
    "owner_name": OwnerFilter,
    "user_data_1": UserData1Filter,
    "user_data_2": UserData2Filter,
    "user_data_3": UserData3Filter,
    "user_data_4": UserData4Filter,
    "gc_note": GcNoteFilter,
}

# Yes/no columns → whether the cache has it, and the filter for either answer.
_FLAG_COLUMNS: dict[str, tuple[Callable[[Cache], Any], Callable[[bool], BaseFilter]]] = {
    "found": (lambda c: c.found, lambda on: FoundFilter() if on else NotFoundFilter()),
    "premium_only": (lambda c: c.premium_only,
                     lambda on: PremiumFilter() if on else NonPremiumFilter()),
    "archived": (lambda c: c.archived,
                 lambda on: AvailabilityFilter(not on, not on, on)),
    "corrected": (lambda c: c.user_note and c.user_note.is_corrected,
                  lambda on: HasCorrectedFilter() if on else NoCorrectedFilter()),
    "user_flag": (lambda c: c.user_flag, UserFlagFilter),
    "locked": (lambda c: c.locked, LockedFilter),
    "dnf": (lambda c: c.dnf, DnfFilter),
    "first_to_find": (lambda c: c.first_to_find, FtfFilter),
}

# The date columns are named like DateFilter's fields, but for this one.
_DATE_COLUMNS = {"last_log": "last_log_date"}


def flag_value(cache: Cache, column: str) -> Optional[bool]:
    """A yes/no column's value for *cache*; None for any other column."""
    entry = _FLAG_COLUMNS.get(column)
    return None if entry is None else bool(entry[0](cache))


def _text_condition(value: Optional[str]) -> Optional[tuple[str, str]]:
    """(text, operator) matching *value*, or None if there is no such match."""
    if not value:
        return "", "empty"
    if not value.strip():
        return None
    # A filter's text is stored stripped, so it never equals a value with
    # surrounding whitespace.
    return value, "equals" if value == value.strip() else "contains"


def filter_for_column(cache: Cache, column: str) -> Optional[BaseFilter]:
    """The filter that keeps the caches with *cache*'s value in the built-in
    *column*, or None when the column or this value can't be filtered on."""
    f = _build(cache, column)
    # E.g. an unknown premium status passes neither premium filter.
    return f if f is not None and f.matches(cache) else None


def _build(cache: Cache, column: str) -> Optional[BaseFilter]:
    if column in _TEXT_COLUMNS or column == "notes":
        if column == "notes":
            note = cache.user_note
            # Matched without the surrounding whitespace — see UserNoteFilter.
            cond = _text_condition(((note.note if note else None) or "").strip())
            return None if cond is None else UserNoteFilter(*cond)
        cls = _TEXT_COLUMNS[column]
        cond = _text_condition(getattr(cache, cls.column))
        return None if cond is None else cls(*cond)
    if column in _FLAG_COLUMNS:
        value, make = _FLAG_COLUMNS[column]
        return make(bool(value(cache)))
    if column == "cache_type":
        return CacheTypeFilter([cache.cache_type]) if cache.cache_type else None
    if column == "container":
        return ContainerFilter([cache.container]) if cache.container else None
    if column == "difficulty":
        d = cache.difficulty
        return DifficultyFilter(d, d) if d else None
    if column == "terrain":
        t = cache.terrain
        return TerrainFilter(t, t) if t else None
    if column == "favorite_points":
        return FavoritePointsFilter("equal", cache.favorite_points or 0)
    if column == "elevation":
        # Whole metres, as in the filter dialog; "equal" has a tolerance.
        return None if cache.elevation is None else ElevationFilter("equal", round(cache.elevation))
    field = _DATE_COLUMNS.get(column, column)
    if field in DATE_FILTER_FIELDS:
        shown = DateFilter._value(cache, field)
        if shown is None:
            return None
        return DateFilter(field, "equal", shown.date() if isinstance(shown, datetime) else shown)
    return None


def filter_for_custom_field(name: str, type_: str, value: Any) -> Optional[CustomFieldFilter]:
    """The filter that keeps the caches whose custom field *name* has the
    stored value *value*, or None when it can't be filtered on."""
    if type_ == "boolean":
        yes = value not in (None, 0, "0", "", False)
        return CustomFieldFilter(name, type_, "yes" if yes else "no")
    if type_ == "string":
        cond = _text_condition(None if value is None else str(value))
        return None if cond is None else CustomFieldFilter(name, type_, cond[1], text=cond[0])
    try:
        if type_ == "date":
            day = datetime.fromisoformat(str(value).strip()).date()
            f = CustomFieldFilter(name, type_, "equal", date1=day)
        else:
            f = CustomFieldFilter(name, type_, "equal", value1=float(value))
    except (TypeError, ValueError):
        return None   # no value, or not one of the field's type
    return f if f.match_value(value) else None


# ── Adding to the active filter ───────────────────────────────────────────────

# Filters that share one condition in the filter dialog.
_SAME_CONDITION = {
    "not_found": "found",
    "non_premium": "premium",
    "no_corrected": "has_corrected",
}


def _condition(f: BaseFilter) -> tuple[str, str]:
    """What *f* is a condition on: its kind, and the field where it has one."""
    field = f.field.lower() if isinstance(f, (DateFilter, CustomFieldFilter)) else ""
    return _SAME_CONDITION.get(f.filter_type, f.filter_type), field


def _replaces(new: BaseFilter, old: BaseFilter) -> bool:
    """Whether the quick filter *new* makes *old* redundant.

    The cell clicked is in the list, so its value passes *old*. When both
    test only that value, "is exactly this value" implies *old*, and
    replacing it gives the same list as AND — in a form the filter dialog,
    with its one row per field, can show.
    """
    if _condition(new) != _condition(old):
        return False
    if isinstance(old, DateFilter) and (
        old.op == "compare"   # depends on a second date
        or isinstance(old.date1, datetime) or isinstance(old.date2, datetime)  # part of a day
    ):
        return False
    return getattr(new, "op", "equals") != "contains"


def _availability(f: "BaseFilter | FilterSet") -> Optional[tuple[bool, bool, bool]]:
    """(available, unavailable, archived) shown by *f*, None if it's another filter."""
    if isinstance(f, AvailabilityFilter):
        return f.show_avail, f.show_unavail, f.show_archived
    if isinstance(f, AvailableFilter):
        return True, False, False
    if isinstance(f, ArchivedFilter):
        return False, False, True
    return None


def add_to_filterset(active: FilterSet, new: BaseFilter) -> FilterSet:
    """*active* AND *new*, the filter of a cell that is in the list *active*
    gives. Returns a new FilterSet; *active* is left as it is."""
    result = FilterSet(mode="AND")
    if len(active) == 0:
        return result.add(new)
    if active.negate or active.mode != "AND":
        return result.add(active).add(new)
    for old in active._filters:
        old_shown, new_shown = _availability(old), _availability(new)
        if old_shown is not None and new_shown is not None:
            # "Not archived" on top of "only available" stays "only available".
            new = AvailabilityFilter(*(a and b for a, b in zip(old_shown, new_shown)))
        elif isinstance(old, FilterSet) or not _replaces(new, old):
            result.add(old)
    return result.add(new)
