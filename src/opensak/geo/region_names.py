# src/opensak/geo/region_names.py — correct state and county names from GSAK's boundary data.

from __future__ import annotations

# Underscores that don't stand for a space.
_SPECIAL_COUNTIES = {"M_Ziraa": "M'Ziraa"}


def _repair_encoding(name: str) -> str:
    """Undo UTF-8 text that was read as Latin-1 or Windows-1252 (#1507):
    "JunÃ\xadn" → "Junín". Any other name isn't valid UTF-8 after the first
    step, so it is returned unchanged."""
    if name.isascii():
        return name
    for encoding in ("latin-1", "cp1252"):
        try:
            return name.encode(encoding).decode("utf-8")
        except UnicodeError:
            pass
    return name


def clean_region_name(layer: str, name: str) -> str:
    """Return *name* as it should be shown and stored.

    GSAK's bb.db3 has county names with underscores for spaces, which GSAK
    replaces when it assigns the county (#1285), and names with garbled
    accents (#1507). Used by the converter, and when reading boundaries.db:
    installed data can be older than the fix.
    """
    name = _repair_encoding(name)
    if layer == "county":
        name = _SPECIAL_COUNTIES.get(name) or name.replace("_", " ")
    return name
