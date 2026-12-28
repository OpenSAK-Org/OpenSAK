#!/usr/bin/env python3
# tools/boundaries/build_dataset.py — build a boundary dataset release from all its sources.
#
# Part of #776 (epic #968). Combines
#
#   base     GSAK's data (--gsak-dir, through gsak_to_opensak.py), or without
#            it the packs of the previous release
#   osm      packs built from OpenStreetMap by osm_extract.py, for every
#            country in osm_countries.toml
#   sources  files committed to OpenSAK-Data (reverse-geocoding/sources):
#            GeoJSON packs or GSAK .txt polygons (see gsak_txt.py)
#
# An osm or committed pack replaces the base for its country and layer as a
# whole; features of two sources are never mixed. A country and layer with both
# an OSM recipe and a committed source is an error.
#
#   # 1. the OSM packs, for each country in osm_countries.toml
#   python tools/boundaries/osm_extract.py CH
#   # 2. the build; the previous release is downloaded on the first run
#   python tools/boundaries/build_dataset.py --previous data/previous \
#       --download-previous --sources ../OpenSAK-Data/reverse-geocoding/sources \
#       --out-dir data/release
#   # 3. the check that must pass before publishing
#   python tools/boundaries/verify_release.py --data-dir data/release
#
# Writes boundaries.db, manifest.json and the packs (layout: see
# docs/reverse-geocoding-data.md), and build_report.md: the source and licence
# of every pack, what changed since the previous release, and what is missing.
#
# The app downloads a pack again when its checksum changes. So a pack whose
# content didn't change is copied from the previous release byte for byte and
# keeps its version; one that changed gets the next version.
#
# The app downloads county packs on demand from the latest release, also with an
# older boundaries.db, which finds a region by its position in the pack. So a
# county pack whose list of regions changed gets a new file name
# (gbr_all_gbr_v48.geojson), and the release keeps the old files ("old_packs" in
# manifest.json) for installations that haven't updated their boundary data.

from __future__ import annotations

import argparse
import collections
import json
import re
import shutil
import sqlite3
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import shapely
from shapely.geometry import mapping as _shp_mapping
from shapely.geometry import shape as _shp_shape

from opensak.geo import packs as _packs
from opensak.geo.country_parents import PARENT_COUNTRIES
from opensak.geo.region_names import clean_region_name

if __package__:
    from tools.boundaries import gsak_to_opensak as gsak
    from tools.boundaries import gsak_txt, osm_extract, pack_format, verify_release
else:  # run as a script: this folder is on sys.path, the repo root isn't
    import gsak_to_opensak as gsak  # type: ignore[no-redef]
    import gsak_txt  # type: ignore[no-redef]
    import osm_extract  # type: ignore[no-redef]
    import pack_format  # type: ignore[no-redef]
    import verify_release  # type: ignore[no-redef]

_DATA = Path(__file__).resolve().parents[2] / "data"
LAYER_DIR = {layer: name for name, layer in pack_format.LAYER_BY_DIR.items()}
WORLD = "world.geojson"
# Ending of a county pack that was renamed: the dataset version that did it.
_RENAMED = re.compile(r"_v\d+(?=\.geojson$)")

# (iso3, layer): what a source replaces as a whole. world.geojson has iso3 "".
Key = tuple[str, str]


class BuildError(Exception):
    """The dataset can't be built; the message lists everything that is wrong."""


@dataclass(frozen=True)
class Pack:
    """An input pack."""
    layer: str
    iso3: str
    path: Path
    origin: str            # "gsak", "previous release", "osm" or "committed"
    detail: str = ""       # provenance for the report
    version: int = 1       # used only if the previous release doesn't have the pack

    @property
    def key(self) -> Key:
        return self.iso3, self.layer

    @property
    def name(self) -> str:
        """The name without the ending of a renamed pack: the same in every release."""
        return _RENAMED.sub("", self.path.name) if self.layer == "county" else self.path.name


@dataclass
class Result:
    """What became of a pack."""
    pack: Pack
    name: str              # file name in the release
    version: int
    status: str            # "unchanged", "changed" or "new"
    sources: str
    licences: str
    boxes: list[tuple[str, str | None, tuple[float, float, float, float]]]


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# ── Previous release ──────────────────────────────────────────────────────────

class Previous:
    """A complete local copy of the previous release."""

    def __init__(self, root: Path) -> None:
        self.root = root
        manifest_path = root / "manifest.json"
        if not manifest_path.is_file():
            raise BuildError(f"{manifest_path} not found; use --download-previous to fetch the "
                             "published release")
        self.manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
        if errors := verify_release._verify_checksums(self.manifest, root):
            raise BuildError("the previous release is not complete:\n  " + "\n  ".join(errors))
        self.dataset_version = int(self.manifest["dataset_version"])
        self.old_packs: dict[str, Any] = self.manifest.get("old_packs", {})
        self._files = {(p.layer, p.name): p.path for p in self.packs()}

    def packs(self) -> list[Pack]:
        found = []
        for name, subdir, _info in verify_release._asset_entries(self.manifest):
            if subdir and name not in self.old_packs:
                layer = pack_format.LAYER_BY_DIR[subdir]
                found.append(Pack(layer, _iso3(name), self.root / subdir / name,
                                  "previous release"))
        return found

    def find(self, pack: Pack) -> tuple[Path, int] | None:
        """The file and version of *pack* in this release."""
        path = self._files.get((pack.layer, pack.name))
        if path is None:
            return None
        section = self.manifest["packs" if pack.layer == "county" else "baseline"]
        return path, int(section[path.name]["version"])

    def county_versions(self) -> dict[str, int]:
        """Every county pack file in this release, the old ones included."""
        return {name: int(info["version"])
                for name, info in (self.old_packs | self.manifest["packs"]).items()}


def download_previous(root: Path) -> None:
    """Fetch the published release into *root*, or complete an earlier download."""
    manifest = _packs.fetch_manifest()
    if manifest is None:
        raise BuildError("could not download the published manifest")
    manifest_path = root / "manifest.json"
    if manifest_path.is_file():
        if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
            raise BuildError(f"{root} holds a different release than the published one; "
                             "use an empty folder")
    elif root.is_dir() and any(root.iterdir()):
        raise BuildError(f"{root} is not empty and has no manifest.json; use an empty folder")
    root.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    todo = [(name, root / subdir) for name, subdir, info in verify_release._asset_entries(manifest)
            if _packs._needs_update(root / subdir / name, info)]
    if todo:
        print(f"Downloading {len(todo)} file(s) of the published release …")
    with ThreadPoolExecutor(max_workers=8) as executor:
        done = list(executor.map(lambda item: _packs.fetch_pack(*item), todo))
    if failed := [name for (name, _dir), ok in zip(todo, done) if not ok]:
        raise BuildError("could not download: " + ", ".join(failed) + " (run again to retry)")


# ── Inputs ────────────────────────────────────────────────────────────────────

def _iso3(filename: str) -> str:
    return "" if filename == WORLD else filename[:3]


def gsak_packs(gsak_dir: Path, bb_path: Path, staging: Path, tolerance: float,
               report: Report) -> list[Pack]:
    """Convert GSAK's data into *staging*, and list the regions it didn't yield."""
    bb = sqlite3.connect(f"{bb_path.resolve().as_uri()}?mode=ro", uri=True)
    scratch = sqlite3.connect(":memory:")  # the converter fills a database we don't need
    try:
        gsak.create_schema(scratch)
        versions = gsak._load_versions(bb)
        print("Converting GSAK data …")
        gsak._convert_countries(bb, gsak_dir, staging, scratch, versions, tolerance)
        states = gsak._convert_states(bb, gsak_dir, staging, scratch, versions, tolerance)
        counties = gsak._convert_counties(bb, gsak_dir, staging, scratch, versions)
        report.missing += _missing_regions(bb, scratch)
    finally:
        bb.close()
        scratch.close()
    if not (staging / "countries" / WORLD).is_file():
        raise BuildError(f"no country polygons found in {gsak_dir}")
    found = [Pack("country", "", staging / "countries" / WORLD, "gsak",
                  version=versions.get(("c", "", ""), 1))]
    found += [Pack("state", _iso3(n), staging / "states" / n, "gsak", version=v)
              for n, v in states.items()]
    found += [Pack("county", _iso3(n), staging / "counties" / n, "gsak", version=v)
              for n, v in counties.items()]
    return found


def _missing_regions(bb: sqlite3.Connection, converted: sqlite3.Connection) -> list[str]:
    """Regions listed in bb.db3 that the converter dropped, e.g. for a missing zip.

    The converter keeps bb.db3's row ids, so they can be compared directly. Rows
    with the same polygon file are one region: bb.db3 lists every Jamaican state
    twice, and the converter adds each file only once (#1512)."""
    queries = {
        "country": "SELECT rowid, 'country zip', File, Country FROM bb_country",
        "state": "SELECT rowid, Country, File, Sname FROM bb_state",
        "county": "SELECT rowid, Country || '/' || State, File, Cname FROM bb_county",
    }
    lines = []
    for layer, query in queries.items():
        have = {row[0] for row in converted.execute(f"SELECT id FROM region_{layer}")}
        total: collections.Counter[str] = collections.Counter()
        lost: dict[str, list[str]] = {}
        regions: dict[tuple[str, str], tuple[str, bool]] = {}  # name, found
        for rowid, group, file, name in bb.execute(query):
            _name, found = regions.get((group, file), ("", False))
            regions[group, file] = name, found or rowid in have
        for (group, _file), (name, found) in regions.items():
            total[group] += 1
            if not found:
                lost.setdefault(group, []).append(clean_region_name(layer, str(name)))
        for group, names in sorted(lost.items()):
            what = (f"all {total[group]}" if len(names) == total[group]
                    else f"{len(names)} of {total[group]}: " + ", ".join(sorted(names)))
            lines.append(f"{layer} {group}: {what}")
    return lines


def osm_packs(osm_dir: Path, config: Path) -> tuple[list[Pack], list[str]]:
    """The packs osm_extract.py wrote for the configured countries, and what is wrong."""
    found, errors = [], []
    for cfg in _recipes(config):
        root = osm_dir / cfg.iso3
        meta_path = root / f"osm_extract_{cfg.iso3}.json"
        expected = [("state", cfg.state_pack_name)]
        if cfg.county_level:
            expected.append(("county", cfg.county_pack_name))
        paths = [(layer, root / LAYER_DIR[layer] / name) for layer, name in expected]
        if not meta_path.is_file() or not all(p.is_file() for _layer, p in paths):
            errors.append(f"no complete OSM packs for {cfg.code} in {root}; run osm_extract.py "
                          f"{cfg.code} first, or use --skip-osm")
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        detail = f"OSM data of {meta.get('osm_timestamp') or 'unknown date'}"
        for layer, path in paths:
            errors += [str(i) for i in pack_format.validate_file(path) if i.is_error]
            found.append(Pack(layer, cfg.iso3, path, "osm", detail))
    return found, errors


def _recipes(config: Path) -> list[osm_extract.CountryConfig]:
    with config.open("rb") as fh:
        codes = list(tomllib.load(fh))
    return [osm_extract.load_config(config, code) for code in codes]


def committed_packs(sources: Path, staging: Path) -> tuple[list[Pack], list[str]]:
    """The packs in OpenSAK-Data's sources/<iso3>/ folders, and what is wrong.

    GSAK .txt polygons are converted into *staging*."""
    if not sources.is_dir():
        return [], [f"{sources} not found"]
    if sources.resolve().name != "sources":  # the validator recognises the layout by it
        return [], [f"{sources} must be OpenSAK-Data's 'sources' folder"]
    _count, issues = pack_format.validate_path(sources)
    if errors := [str(issue) for issue in issues if issue.is_error]:
        return [], errors
    found = []
    for country_dir in sorted(p for p in sources.iterdir() if p.is_dir()):
        detail = f"sources/{country_dir.name}/SOURCE.md"
        packs = []
        for path in sorted(p for p in country_dir.rglob("*") if p.suffix.lower() == ".geojson"):
            pack_id, _problem = pack_format.parse_pack_path(path)
            if pack_id is not None and pack_id.iso3 is not None:
                packs.append(Pack(pack_id.layer, pack_id.iso3, path, "committed", detail))
                if packs[-1].name != path.name:
                    errors.append(f"sources/{country_dir.name}: {path.name}: names ending in _v and "
                                  "a number are reserved for the build")
        for txt_pack in gsak_txt.find_packs(country_dir)[0]:
            data, _problems = gsak_txt.convert(txt_pack)  # validated above
            path = staging / LAYER_DIR[txt_pack.layer] / txt_pack.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            packs.append(Pack(txt_pack.layer, txt_pack.iso3, path, "committed",
                              f"GSAK .txt, {detail}"))
        if not packs:
            errors.append(f"sources/{country_dir.name}: no .geojson or .txt files")
        found += packs
    return found, errors


def combine(base: list[Pack], osm: list[Pack], committed: list[Pack],
            recipes: set[Key]) -> list[Pack]:
    """Apply the overlay rules: one source per country and layer."""
    committed_keys = {p.key for p in committed}
    if clash := sorted(committed_keys & (recipes | {p.key for p in osm})):
        raise BuildError("more than one source besides the base for: "
                         + ", ".join(f"{iso3} {layer}" for iso3, layer in clash))
    overlay = osm + committed
    replaced = {p.key for p in overlay}
    order = list(LAYER_DIR)
    return sorted([p for p in base if p.key not in replaced] + overlay,
                  key=lambda p: (order.index(p.layer), p.name))


# ── Packs ─────────────────────────────────────────────────────────────────────

def _read_features(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def _content(features: list[dict[str, Any]]) -> list[Any]:
    """What makes a pack's content: not the members the build fills in itself."""
    return [({k: v for k, v in f["properties"].items() if k not in ("version", "layer")},
             f["geometry"]) for f in features]


def _regions(features: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """What a boundaries.db relies on: which region is at which position."""
    return [(clean_region_name("county", f["properties"]["name"]), f["properties"]["parent"])
            for f in features]


def _simplify_states(features: list[dict[str, Any]], tolerance: float) -> list[str]:
    """Simplify a committed state layer; neighbours keep their shared borders (#782)."""
    warnings: list[str] = []
    regions = [osm_extract.Region(f["properties"]["name"], [], _shp_shape(f["geometry"]))
               for f in features]
    osm_extract.simplify_layer(regions, tolerance, warnings)
    for feature, region in zip(features, regions):
        # Through JSON, so tuples become lists as in a pack read from a file.
        feature["geometry"] = json.loads(json.dumps(_shp_mapping(region.geom)))
    return warnings


def build_pack(pack: Pack, previous: Previous | None, out_dir: Path, tolerance: float,
               dataset_version: int, report: Report) -> list[str]:
    """Write one pack to *out_dir* and add it to the report. Returns errors."""
    features = _read_features(pack.path)
    for feature in features:
        props = feature["properties"]
        props["name"] = clean_region_name(pack.layer, props["name"])
    if pack.origin == "committed" and pack.layer == "state":
        report.notes += [f"{pack.name}: {w}" for w in _simplify_states(features, tolerance)]

    old = previous.find(pack) if previous else None
    old_path = old[0] if old else None
    if old is None:
        status, version, name = "new", pack.version, pack.name
        rename = previous is not None and name in previous.old_packs
    else:
        old_features = _read_features(old[0])
        name = old[0].name
        if _content(old_features) == _content(features):
            status, version, rename = "unchanged", old[1], False
        else:
            status, version = "changed", old[1] + 1
            rename = pack.layer == "county" and _regions(old_features) != _regions(features)
    if rename:
        name = f"{Path(pack.name).stem}_v{dataset_version}.geojson"

    boxes = []
    for feature in features:
        props = feature["properties"]
        min_lon, min_lat, max_lon, max_lat = shapely.bounds(_shp_shape(feature["geometry"])).tolist()
        props.update(layer=pack.layer, version=version)
        feature["bbox"] = [min_lon, min_lat, max_lon, max_lat]
        boxes.append((props["name"], props["parent"], (min_lat, max_lat, min_lon, max_lon)))

    data = {"type": "FeatureCollection", "features": features}
    pack_id = pack_format.PackId(pack.layer, pack.iso3 or None)
    where = f"{LAYER_DIR[pack.layer]}/{name}"
    errors = [str(i) for i in pack_format.validate_collection(data, pack_id, where, generated=True)
              if i.is_error]
    if errors:
        return errors

    out_path = out_dir / LAYER_DIR[pack.layer] / name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if status == "unchanged" and old_path is not None:
        shutil.copyfile(old_path, out_path)
    else:
        out_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                            encoding="utf-8")

    def values(key: str) -> str:
        return ", ".join(sorted({f["properties"][key] for f in features}))
    report.results.append(Result(pack, name, version, status, values("source"), values("licence"),
                                 boxes))
    return []


def keep_old_packs(previous: Previous, out_dir: Path, report: Report) -> dict[str, int]:
    """Copy the county packs that only an older boundaries.db uses. Returns their versions."""
    current = {r.name for r in report.results if r.pack.layer == "county"}
    old = {name: v for name, v in previous.county_versions().items() if name not in current}
    (out_dir / "counties").mkdir(exist_ok=True)
    for name in old:
        shutil.copyfile(previous.root / "counties" / name, out_dir / "counties" / name)
    report.kept = sorted(old)
    return old


# ── Output ────────────────────────────────────────────────────────────────────

def write_database(path: Path, results: list[Result], dataset_version: int) -> None:
    conn = sqlite3.connect(path)
    try:
        gsak.create_schema(conn)
        next_id: collections.Counter[str] = collections.Counter()
        for result in results:
            layer = result.pack.layer
            for index, (name, parent, box) in enumerate(result.boxes):
                next_id[layer] += 1
                region_id = next_id[layer]
                conn.execute(f"INSERT INTO rtree_{layer} VALUES (?, ?, ?, ?, ?)", (region_id, *box))
                conn.execute(f"INSERT INTO region_{layer} VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (region_id, name, parent, result.name, index, result.version,
                              0 if layer == "county" else 1))
        conn.execute("INSERT INTO file_version VALUES ('dataset', NULL, NULL, ?)",
                     (dataset_version,))
        conn.commit()
    finally:
        conn.close()


def render_report(report: Report, dataset_version: int, previous: Previous | None) -> str:
    results = report.results
    counts = collections.Counter(r.status for r in results)
    lines = [f"# Boundary dataset {dataset_version}", "",
             f"- Previous release: {previous.dataset_version if previous else 'none'}",
             f"- Packs: {len(results)} ({counts['new']} new, {counts['changed']} changed, "
             f"{counts['unchanged']} unchanged, {len(report.removed)} removed)"]

    def section(title: str, items: list[str]) -> None:
        if items:
            lines.extend(["", f"## {title}", ""] + [f"- {item}" for item in items])

    section("Sources besides the base (check ATTRIBUTION.md)",
            [f"{r.pack.iso3} {r.pack.layer}: {r.sources}, {r.licences} ({r.pack.origin}, "
             f"{r.pack.detail})" for r in results if r.pack.detail])
    section("New and changed packs",
            [f"{r.name}: {r.status}, version {r.version}" for r in results
             if r.status != "unchanged"])
    section("Removed packs", report.removed)
    section("Old county packs kept for installations with older boundary data", report.kept)
    section("Missing from the GSAK data", report.missing)
    section("Notes", report.notes)
    lines += ["", "## All packs", "", "| Pack | Built from | Source | Licence | Version | Regions |",
              "|---|---|---|---|---|---|"]
    lines += [f"| {r.name} | {r.pack.origin} | {r.sources} | {r.licences} | {r.version} | "
              f"{len(r.boxes)} |" for r in results]
    return "\n".join(lines) + "\n"


def build(*, out_dir: Path, previous_dir: Path | None = None, gsak_dir: Path | None = None,
          bb_path: Path | None = None, osm_dir: Path | None = None,
          osm_config: Path = osm_extract.DEFAULT_CONFIG, sources: Path | None = None,
          dataset_version: int | None = None, allow_removed: bool = False,
          tolerance: float = osm_extract.DEFAULT_STATE_TOLERANCE) -> Report:
    """Build the dataset in *out_dir*. osm_dir=None leaves the OSM packs out."""
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise BuildError(f"{out_dir} is not empty; use a new folder")
    if previous_dir is None and gsak_dir is None:
        raise BuildError("nothing to build from: give --gsak-dir, --previous or both")

    previous = Previous(previous_dir) if previous_dir else None
    if dataset_version is None:
        if previous is None:
            raise BuildError("--dataset-version is needed without --previous")
        dataset_version = previous.dataset_version + 1
    elif previous and dataset_version <= previous.dataset_version:
        raise BuildError(f"dataset version {dataset_version} must be higher than the previous "
                         f"release's {previous.dataset_version}")

    report = Report()
    # The sources first: they are quick to check, the GSAK conversion isn't.
    recipes = {(cfg.iso3, layer) for cfg in _recipes(osm_config)
               for layer in (("state", "county") if cfg.county_level else ("state",))}
    osm, errors = osm_packs(osm_dir, osm_config) if osm_dir else ([], [])
    if osm_dir is None and recipes:
        report.notes.append("OSM packs left out: " + ", ".join(sorted({k[0] for k in recipes})))

    with tempfile.TemporaryDirectory(prefix="opensak-boundaries-") as tmp:
        committed, source_errors = (committed_packs(sources, Path(tmp) / "sources") if sources
                                    else ([], []))
        if errors + source_errors:
            raise BuildError("\n".join(errors + source_errors))

        if gsak_dir is not None:
            if bb_path is None or not bb_path.is_file():
                raise BuildError(f"bb.db3 not found: {bb_path}")
            base = gsak_packs(gsak_dir, bb_path, Path(tmp) / "gsak", tolerance, report)
        else:
            assert previous is not None
            base = previous.packs()
        chosen = combine(base, osm, committed, recipes)

        if previous:
            names = {(p.layer, p.name) for p in chosen}
            overlaid = {p.key for p in osm + committed}
            gone = [p for p in previous.packs() if (p.layer, p.name) not in names]
            report.removed = [p.path.name for p in gone]
            lost = [p.path.name for p in gone if p.key not in overlaid]
            if lost and not allow_removed:
                raise BuildError("packs of the previous release have no source any more: "
                                 + ", ".join(lost) + " (--allow-removed to build without them)")

        out_dir.mkdir(parents=True, exist_ok=True)
        print(f"Building {len(chosen)} packs …")
        errors = []
        for pack in chosen:
            errors += build_pack(pack, previous, out_dir, tolerance, dataset_version, report)
        if errors:  # no manifest is written, so the folder can't be mistaken for a release
            raise BuildError("\n".join(errors))

    new_codes = {p.iso3 for p in chosen if p.iso3} - set(PARENT_COUNTRIES)
    if new_codes:
        report.notes.append("country codes not in country_parents.py, regenerate it for this "
                            "release: " + ", ".join(sorted(new_codes)))
    write_database(out_dir / "boundaries.db", report.results, dataset_version)
    old_packs = keep_old_packs(previous, out_dir, report) if previous else {}
    versions = {county: {r.name: r.version for r in report.results
                         if (r.pack.layer == "county") == county} for county in (False, True)}
    gsak._write_manifest(out_dir, dataset_version, versions[False], versions[True], old_packs)
    (out_dir / "build_report.md").write_text(render_report(report, dataset_version, previous),
                                             encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build a boundary dataset release from GSAK, OSM and committed sources.")
    parser.add_argument("--out-dir", type=Path, required=True, metavar="DIR",
                        help="where to write the release (new or empty folder)")
    parser.add_argument("--previous", type=Path, metavar="DIR",
                        help="the previous release: for the pack versions, and as the base "
                             "without --gsak-dir")
    parser.add_argument("--download-previous", action="store_true",
                        help="download the published release into the --previous folder first")
    parser.add_argument("--gsak-dir", type=Path, metavar="DIR",
                        help="GSAK data: country_v*.zip, states/, counties/")
    parser.add_argument("--bb-path", type=Path, metavar="FILE",
                        help="GSAK's bb.db3 (default: in --gsak-dir)")
    parser.add_argument("--osm-dir", type=Path, default=osm_extract.DEFAULT_OUT, metavar="DIR",
                        help="output of osm_extract.py (default: %(default)s)")
    parser.add_argument("--skip-osm", action="store_true", help="build without the OSM packs")
    parser.add_argument("--sources", type=Path, metavar="DIR",
                        help="OpenSAK-Data's reverse-geocoding/sources folder")
    parser.add_argument("--dataset-version", type=int, metavar="N",
                        help="default: the previous release's plus one")
    parser.add_argument("--allow-removed", action="store_true",
                        help="build even if a pack of the previous release has no source any more")
    args = parser.parse_args(argv)
    if args.download_previous and not args.previous:
        parser.error("--download-previous needs --previous")

    try:
        if args.download_previous:
            download_previous(args.previous)
        bb_path = args.bb_path or (args.gsak_dir / "bb.db3" if args.gsak_dir else None)
        report = build(out_dir=args.out_dir, previous_dir=args.previous, gsak_dir=args.gsak_dir,
                       bb_path=bb_path, osm_dir=None if args.skip_osm else args.osm_dir,
                       sources=args.sources, dataset_version=args.dataset_version,
                       allow_removed=args.allow_removed)
    except BuildError as exc:
        print(f"FAILED\n{exc}")
        return 1
    counts = collections.Counter(r.status for r in report.results)
    print(f"OK — {len(report.results)} packs: {counts['new']} new, {counts['changed']} changed, "
          f"{counts['unchanged']} unchanged, {len(report.removed)} removed; "
          f"{len(report.kept)} old county pack(s) kept; "
          f"{len(report.missing)} gap(s) in the GSAK data")
    print(f"Report: {args.out_dir / 'build_report.md'}")
    print(f"Next: python tools/boundaries/verify_release.py --data-dir {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
