# tools/boundaries/gsak_txt.py — read GSAK .txt polygons contributed to OpenSAK-Data.
#
# Part of #776: contributions may be GSAK polygon files instead of a GeoJSON
# pack. Layout, next to the country's SOURCE.md:
#
#   sources/<iso3>/states/*.txt              → states/<iso3>.geojson
#   sources/<iso3>/counties/*.txt            → counties/<iso3>_all_<iso3>.geojson
#   sources/<iso3>/counties/<pack>/*.txt     → counties/<iso3>_<pack>.geojson
#
# A file holds one region, or a part of one: files with the same name in their
# "# GsakName=" line (a mainland and its islands) become one region. The files
# can't say where the data comes from in a uniform way, so SOURCE.md must have
# a "Source:" and a "Licence:" line.

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import mapping as _shp_mapping
from shapely.geometry import shape as _shp_shape
from shapely.geometry.base import BaseGeometry

if __package__:
    from tools.boundaries import gsak_to_opensak as gsak
else:
    import gsak_to_opensak as gsak  # type: ignore[no-redef]

_NAME = re.compile(r"^#\s*GsakName\s*=(.*)$", re.MULTILINE | re.IGNORECASE)
_NUMBER = r"[-+]?\d+(?:\.\d*)?"
# lat and lon, separated by a tab, comma or spaces; some GSAK files end lines with a comma.
_POSITION = re.compile(rf"{_NUMBER}(?:\s*,\s*|\s+){_NUMBER}\s*,?")


@dataclass
class TxtPack:
    """The .txt files that make up one pack."""
    layer: str
    iso3: str
    name: str                  # file name of the resulting pack
    source_md: Path
    files: list[Path] = field(default_factory=list)


def find_packs(root: Path) -> tuple[list[TxtPack], list[Path]]:
    """Group the .txt files below *root* into packs; also returns those outside the layout."""
    packs: dict[tuple[Path, str], TxtPack] = {}
    stray: list[Path] = []
    for path in sorted(p for p in root.rglob("*") if p.suffix.lower() == ".txt" and p.is_file()):
        folder = path.parent
        if folder.name in ("states", "counties"):
            layer_dir, pack = folder, None
        elif folder.parent.name == "counties":
            layer_dir, pack = folder.parent, folder.name
        else:
            stray.append(path)
            continue
        iso3 = layer_dir.parent.name
        if layer_dir.name == "states":
            layer, name = "state", f"{iso3}.geojson"
        else:
            layer, name = "county", f"{iso3}_{pack or f'all_{iso3}'}.geojson"
        packs.setdefault((layer_dir, name), TxtPack(
            layer, iso3, name, layer_dir.parent / "SOURCE.md")).files.append(path)
    return list(packs.values()), stray


def _read_source_md(path: Path) -> tuple[dict[str, str], list[str]]:
    """The "Source:" and "Licence:" lines, also as a list item or in bold."""
    if not path.is_file():
        return {}, ["SOURCE.md is missing (origin, date and licence of the data)"]
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    found, errors = {}, []
    for key, spelling in (("source", "Source"), ("licence", "Licen[cs]e")):
        match = re.search(rf"^[ \t>*_-]*{spelling}[ \t*_]*:[ \t*_]*(\S.*?)[ \t*_]*$", text,
                          re.MULTILINE | re.IGNORECASE)
        if match:
            found[key] = match.group(1)
        else:
            errors.append(f"SOURCE.md needs a '{key.capitalize()}: …' line for GSAK .txt polygons")
    return found, errors


def read_region(path: Path) -> tuple[str, BaseGeometry]:
    """Name and geometry of one file. Raises ValueError saying what is wrong.

    Stricter than the converter for GSAK's own data, which skips lines it can't
    read: in a contribution such a line is a mistake to correct."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")  # as older GSAK files
    match = _NAME.search(text)
    if match is None or not match.group(1).strip():
        raise ValueError("has no '# GsakName=<name>' line")
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("#") and not _POSITION.fullmatch(line):
            raise ValueError(f"line {number} is not 'latitude,longitude': {line[:40]!r}")

    polygons = gsak._parse_gsak_txt(text)
    if not polygons:
        raise ValueError("has no coordinates")
    for rings in polygons:
        for ring in rings:
            if ring[0] != ring[-1]:  # GSAK closes a ring itself
                ring.append(ring[0])
            if len(ring) < 4:
                raise ValueError("an area needs at least 3 different positions")
            if not all(abs(lon) <= 180 and abs(lat) <= 90 for lon, lat in ring):
                raise ValueError("has positions outside the valid range — expected "
                                 "latitude,longitude in degrees (WGS 84)")
    geom = _shp_shape(gsak._geometry(polygons))
    if not geom.is_valid:
        raise ValueError(f"invalid geometry: {shapely.is_valid_reason(geom)}")
    return match.group(1).strip(), geom


def convert(pack: TxtPack) -> tuple[dict[str, Any], list[tuple[Path, str]]]:
    """The pack as a GeoJSON FeatureCollection, and (file, problem) for each problem."""
    meta, problems = _read_source_md(pack.source_md)
    errors = [(pack.source_md, problem) for problem in problems]
    regions: dict[str, list[BaseGeometry]] = {}
    for path in pack.files:
        try:
            name, geom = read_region(path)
        except (OSError, ValueError) as exc:
            errors.append((path, str(exc)))
            continue
        regions.setdefault(name, []).append(geom)

    features = []
    for name, geoms in sorted(regions.items()):
        geom = geoms[0]
        if len(geoms) > 1:
            geom = shapely.MultiPolygon([p for g in geoms for p in getattr(g, "geoms", [g])])
            if not geom.is_valid:  # parts that overlap or share a border
                geom = shapely.union_all(geoms)
        features.append({
            "type": "Feature",
            "properties": {"layer": pack.layer, "name": name, "parent": pack.iso3,
                           "source": meta.get("source", ""), "licence": meta.get("licence", "")},
            "geometry": _to_lists(_shp_mapping(geom)),
        })
    return {"type": "FeatureCollection", "features": features}, errors


def _to_lists(value: Any) -> Any:
    """shapely's tuples as lists, as in GeoJSON read from a file."""
    if isinstance(value, dict):
        return {k: _to_lists(v) for k, v in value.items()}
    return [_to_lists(v) for v in value] if isinstance(value, (list, tuple)) else value
