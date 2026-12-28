#!/usr/bin/env python3
# tools/boundaries/pack_format.py — check boundary packs against the pack format.
#
# One validator for everything that reads or writes packs (#776, epic #968):
# contributions to OpenSAK-Data, the packs the pipeline builds, and later the
# users' own polygon files (#777). The format is described in
# docs/reverse-geocoding-data.md.
#
#   tools/boundaries/pack_format.py reverse-geocoding/sources       # contributions
#   tools/boundaries/pack_format.py --generated data                # pipeline output
#
# A path is a .geojson file or a folder, which is searched recursively. The
# layer and the country come from the path: states/<iso3>.geojson or
# counties/<iso3>_<pack>.geojson. Contributed GSAK .txt polygons are converted
# and then checked the same way; for their layout see gsak_txt.py.
#
# Contributions are checked strictly. --generated is for packs written by the
# pipeline: it also accepts countries/world.geojson, requires `version`, and
# doesn't ask for what GSAK-derived packs don't have (yet): a `layer` property
# and names without underscores (#1285).
#
# Exits non-zero if there is an error; warnings alone don't fail.

from __future__ import annotations

import argparse
import collections
import io
import json
import re
import sys
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shapely import is_valid_reason
from shapely.geometry import shape as _shp_shape

from opensak.geo.country_parents import PARENT_COUNTRIES

if __package__:
    from tools.boundaries import gsak_txt
else:  # run as a script: this folder is on sys.path, the repo root isn't
    import gsak_txt  # type: ignore[no-redef]

LAYER_BY_DIR = {"countries": "country", "states": "state", "counties": "county"}

# `version` and `bbox` are filled in by the pipeline, so contributions don't need them.
REQUIRED_PROPERTIES = ("layer", "name", "parent", "source", "licence")

# GitHub rejects files over 100 MiB and warns above 50 MiB.
MAX_FILE_SIZE = 100 * 1024 * 1024
WARN_FILE_SIZE = 50 * 1024 * 1024

_STATE_FILE = re.compile(r"([a-z]{3})\.geojson")
# The pack part as _sanitize_filename_part() in gsak_to_opensak.py writes it:
# GitHub Release assets don't keep spaces or accents in file names.
_COUNTY_FILE = re.compile(r"([a-z]{3})_([A-Za-z0-9]+(?:_[A-Za-z0-9]+)*)\.geojson")

# ISO 3166-1 alpha-3, lower case as in the pack names.
_ISO3 = frozenset("""
abw afg ago aia ala alb and are arg arm asm ata atf atg aus aut aze bdi bel ben
bes bfa bgd bgr bhr bhs bih blm blr blz bmu bol bra brb brn btn bvt bwa caf can
cck che chl chn civ cmr cod cog cok col com cpv cri cub cuw cxr cym cyp cze deu
dji dma dnk dom dza ecu egy eri esh esp est eth fin fji flk fra fro fsm gab gbr
geo ggy gha gib gin glp gmb gnb gnq grc grd grl gtm guf gum guy hkg hmd hnd hrv
hti hun idn imn ind iot irl irn irq isl isr ita jam jey jor jpn kaz ken kgz khm
kir kna kor kwt lao lbn lbr lby lca lie lka lso ltu lux lva mac maf mar mco mda
mdg mdv mex mhl mkd mli mlt mmr mne mng mnp moz mrt msr mtq mus mwi mys myt nam
ncl ner nfk nga nic niu nld nor npl nru nzl omn pak pan pcn per phl plw png pol
pri prk prt pry pse pyf qat reu rou rus rwa sau sdn sen sgp sgs shn sjm slb sle
slv smr som spm srb ssd stp sur svk svn swe swz sxm syc syr tca tcd tgo tha tjk
tkl tkm tls ton tto tun tur tuv twn tza uga ukr umi ury usa uzb vat vct ven vgb
vir vnm vut wlf wsm yem zaf zmb zwe
""".split())


@dataclass(frozen=True)
class Issue:
    """One finding; `where` is the file, with the feature if it concerns one."""
    where: str
    message: str
    is_error: bool = True

    def __str__(self) -> str:
        return f"{'error' if self.is_error else 'warning'}: {self.where}: {self.message}"


@dataclass(frozen=True)
class PackId:
    """What a pack's path says about it. `iso3` is None for world.geojson."""
    layer: str
    iso3: str | None


def has_errors(issues: Iterable[Issue]) -> bool:
    return any(issue.is_error for issue in issues)


# ── Path ──────────────────────────────────────────────────────────────────────

def parse_pack_path(path: Path, *, generated: bool = False) -> tuple[PackId | None, str | None]:
    """Return (pack id, None), or (None, what is wrong with the path)."""
    layer = LAYER_BY_DIR.get(path.parent.name)
    if layer == "country" and generated:
        if path.name != "world.geojson":
            return None, "the only file in countries/ is world.geojson"
        return PackId("country", None), None
    if layer == "state":
        match = _STATE_FILE.fullmatch(path.name)
        expected = "states/<iso3>.geojson, e.g. states/nor.geojson"
    elif layer == "county":
        match = _COUNTY_FILE.fullmatch(path.name)
        expected = ("counties/<iso3>_<pack>.geojson with only unaccented letters, digits "
                    "and single underscores in <pack>, e.g. counties/gbr_all_gbr.geojson")
    else:
        return None, "a pack must be in a folder named states or counties"
    if match is None:
        return None, f"file name must be {expected}"
    iso3 = match.group(1)
    # The data also has codes outside ISO 3166-1, so those are accepted too.
    if iso3 not in _ISO3 and iso3 not in PARENT_COUNTRIES:
        return None, f"'{iso3}' is not an ISO 3166-1 alpha-3 country code"
    return PackId(layer, iso3), None


# ── Features ──────────────────────────────────────────────────────────────────

def _is_double_encoded(name: str) -> bool:
    """UTF-8 read as Latin-1 or Windows-1252, e.g. "TrÃ¸ndelag" for "Trøndelag"."""
    for encoding in ("latin-1", "cp1252"):
        try:
            if name.encode(encoding).decode("utf-8") != name:
                return True
        except UnicodeError:
            pass
    return False


def _name_problem(name: str, generated: bool) -> str | None:
    if name != name.strip():
        return "name starts or ends with a space"
    if _is_double_encoded(name):
        return "name has garbled accents (UTF-8 text read in another encoding)"
    if "\ufffd" in name or any(unicodedata.category(c) == "Cc" for c in name):
        return "name contains broken or control characters (wrong text encoding?)"
    if generated:
        return None
    if "_" in name:
        return "name contains an underscore, use a space"
    if not unicodedata.is_normalized("NFC", name):
        return "name is not in Unicode NFC form (accents stored as separate characters)"
    return None


def _property_problems(props: dict[str, Any], pack: PackId, generated: bool) -> list[str]:
    required = set(REQUIRED_PROPERTIES)
    if generated:
        required.discard("layer")
    if pack.layer == "country":
        required.discard("parent")

    problems = []
    for key in REQUIRED_PROPERTIES:
        value = props.get(key)
        if value is None:
            if key in required:
                problems.append(f"property '{key}' is missing")
        elif not isinstance(value, str) or not value.strip():
            problems.append(f"property '{key}' must be a non-empty text")
        elif key == "layer" and value != pack.layer:
            problems.append(f"layer is '{value}', but the file is a {pack.layer} pack")
        elif key == "parent" and value != pack.iso3:
            problems.append(f"parent is '{value}', expected '{pack.iso3}' as in the file name"
                            if pack.iso3 else f"a country can't have a parent ('{value}')")
        elif key == "name" and (problem := _name_problem(value, generated)):
            problems.append(problem)
    if generated and props.get("version") is None:
        problems.append("property 'version' is missing")
    return problems


def _ring_problem(ring: object) -> str | None:
    if not isinstance(ring, list) or len(ring) < 4:
        return "a ring needs at least 4 positions"
    prev: tuple[float, float] | None = None
    for pos in ring:
        if not isinstance(pos, list) or len(pos) < 2:
            return "a position must be [longitude, latitude]"
        lon, lat = pos[0], pos[1]
        if type(lon) not in (int, float) or type(lat) not in (int, float):
            return f"coordinates must be numbers: {pos}"
        # Written so that NaN fails as well.
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            return (f"{pos} is outside the valid range — expected [longitude, latitude] "
                    "in degrees (WGS 84)")
        # Along a pole, 180 to -180 is fine: that is how Antarctica is closed.
        if (prev is not None and abs(lon - prev[0]) > 180
                and not (abs(lat) == 90 and lat == prev[1])):
            return ("a ring crosses the antimeridian (180° longitude); "
                    "split the region there into a MultiPolygon")
        prev = (lon, lat)
    if ring[0][:2] != ring[-1][:2]:
        return "a ring is not closed (first and last position differ)"
    return None


def _geometry_problem(geom: object) -> str | None:
    if not isinstance(geom, dict):
        return "geometry is missing"
    kind, coords = geom.get("type"), geom.get("coordinates")
    if kind not in ("Polygon", "MultiPolygon"):
        return f"geometry must be a Polygon or MultiPolygon, not {kind}"
    polygons = [coords] if kind == "Polygon" else coords
    if not isinstance(polygons, list) or not polygons:
        return "geometry is empty"
    for rings in polygons:
        if not isinstance(rings, list) or not rings:
            return "geometry is empty"
        for ring in rings:
            if problem := _ring_problem(ring):
                return problem
    try:
        shp = _shp_shape(geom)
    except Exception as exc:  # noqa: BLE001 — any shapely error is a defect in the data
        return f"unreadable geometry ({exc})"
    # An invalid polygon doesn't raise on lookup, it silently gives wrong answers.
    if not shp.is_valid:
        return f"invalid geometry: {is_valid_reason(shp)}"
    return None


def validate_collection(data: object, pack: PackId, where: str, *,
                        generated: bool = False) -> list[Issue]:
    """Check a parsed GeoJSON document, wherever it came from."""
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        return [Issue(where, "must be a GeoJSON FeatureCollection")]
    features = data.get("features")
    if not isinstance(features, list) or not features:
        return [Issue(where, "has no features")]

    issues: list[Issue] = []
    names: collections.Counter[str] = collections.Counter()
    for i, feature in enumerate(features):
        at = f"{where}, feature {i}"
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            issues.append(Issue(at, "must be a GeoJSON Feature"))
            continue
        props = feature.get("properties")
        if isinstance(props, dict):
            name = props.get("name")
            if isinstance(name, str) and name.strip():
                names[name] += 1
                at += f" ({name})"
            issues += [Issue(at, p) for p in _property_problems(props, pack, generated)]
        else:
            issues.append(Issue(at, "has no properties"))
        if problem := _geometry_problem(feature.get("geometry")):
            issues.append(Issue(at, problem))

    # Two regions can really share a name, but it can also be a copy left behind.
    repeated = sorted(name for name, count in names.items() if count > 1)
    if repeated:
        issues.append(Issue(where, "names used more than once: " + ", ".join(repeated),
                            is_error=False))
    return issues


# ── Files ─────────────────────────────────────────────────────────────────────

def _reject_constant(value: str) -> float:
    raise ValueError(f"{value} is not valid JSON")


def validate_file(path: Path, *, generated: bool = False) -> list[Issue]:
    """Check one pack: its path, its size and its content."""
    path = path.resolve()  # the folder names matter, also for a relative path
    where = f"{path.parent.name}/{path.name}"
    issues: list[Issue] = []

    pack, problem = parse_pack_path(path, generated=generated)
    if pack is None:
        return [Issue(where, problem or "unknown pack")]
    source_dir = path.parent.parent
    if not generated and source_dir.parent.name == "sources":
        where = f"{source_dir.name}/{where}"
        if source_dir.name != pack.iso3:
            issues.append(Issue(where, f"is in sources/{source_dir.name}/, "
                                       f"expected sources/{pack.iso3}/"))

    try:
        size = path.stat().st_size
        if not generated and size > MAX_FILE_SIZE:
            return issues + [Issue(where, f"is {size / 2**20:.0f} MiB; "
                                          "GitHub accepts at most 100 MiB")]
        if not generated and size > WARN_FILE_SIZE:
            issues.append(Issue(where, f"is large ({size / 2**20:.0f} MiB)", is_error=False))
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError) as exc:  # ValueError: bad UTF-8 or JSON
        return issues + [Issue(where, f"not readable as UTF-8 JSON ({exc})")]
    return issues + validate_collection(data, pack, where, generated=generated)


def _validate_txt_packs(root: Path, geojson: list[Path]) -> tuple[int, list[Issue]]:
    """Check GSAK .txt polygons by converting them. Returns (packs checked, issues)."""
    packs, stray = gsak_txt.find_packs(root)
    issues = [Issue(p.relative_to(root.parent).as_posix(),
                    "a .txt polygon must be in <iso3>/states, <iso3>/counties or "
                    "<iso3>/counties/<pack>") for p in stray]
    geojson_layers = {f.parent for f in geojson}
    for pack in packs:
        layer_dir = pack.source_md.parent / ("states" if pack.layer == "state" else "counties")
        where = f"{pack.iso3}/{layer_dir.name}"
        pack_id, problem = parse_pack_path(Path(layer_dir.name) / pack.name)
        if pack_id is None:
            issues.append(Issue(where, problem or "unknown pack"))
            continue
        if layer_dir in geojson_layers:
            issues.append(Issue(where, "has both .txt and .geojson files; use one format"))
        data, errors = gsak_txt.convert(pack)
        issues += [Issue(path.relative_to(layer_dir.parent.parent).as_posix(), message)
                   for path, message in errors]
        if not errors:
            issues += validate_collection(data, pack_id, f"{where} (as {pack.name})")
    return len(packs), issues


def _validate_source_dirs(files: list[Path]) -> list[Issue]:
    """What a contribution folder needs besides its packs."""
    issues = []
    dirs = {f.parent.parent for f in files if f.parent.parent.parent.name == "sources"}
    for source_dir in sorted(dirs):
        if not (source_dir / "SOURCE.md").is_file():
            issues.append(Issue(f"sources/{source_dir.name}",
                                "SOURCE.md is missing (origin, date and licence of the data)"))
    return issues


def validate_path(path: Path, *, generated: bool = False) -> tuple[int, list[Issue]]:
    """Check a pack, or every pack below a folder. Returns (packs checked, issues)."""
    path = path.resolve()
    if path.is_file():
        return 1, validate_file(path, generated=generated)
    if not path.is_dir():
        return 0, [Issue(str(path), "not found")]
    # Also .json in a layer folder, so a wrong extension is reported, not skipped.
    files = sorted(p for p in path.rglob("*") if p.suffix.lower() == ".geojson"
                   or (p.suffix.lower() == ".json" and p.parent.name in LAYER_BY_DIR))
    issues = [issue for f in files for issue in validate_file(f, generated=generated)]
    count = len(files)
    if not generated:
        issues += _validate_source_dirs(files)
        txt_count, txt_issues = _validate_txt_packs(path, files)
        count += txt_count
        issues += [issue for issue in txt_issues if issue not in issues]
    if not count and not issues:
        issues.append(Issue(str(path), "no boundary packs found"))
    return count, issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check boundary packs against the pack format.")
    parser.add_argument("paths", nargs="+", type=Path, metavar="PATH",
                        help=".geojson file, or folder to search recursively")
    parser.add_argument("--generated", action="store_true",
                        help="check packs built by the pipeline instead of contributions")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")  # names the Windows console can't show

    checked = 0
    issues: list[Issue] = []
    for path in args.paths:
        count, found = validate_path(path, generated=args.generated)
        checked += count
        issues += found
    for issue in issues:
        print(issue)
    errors = sum(issue.is_error for issue in issues)
    print(f"{'FAILED' if errors else 'OK'} — {checked} pack(s) checked, "
          f"{errors} error(s), {len(issues) - errors} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
