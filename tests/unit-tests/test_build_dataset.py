# tests/unit-tests/test_build_dataset.py — boundary dataset build (tools/boundaries/build_dataset.py).

import copy
import json
import shutil
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

import pytest

from opensak.geo.boundaries import TerritoryResolver
from opensak.geo.store import BoundaryStore
from tools.boundaries import build_dataset as bd
from tools.boundaries import verify_release as vr

# The previous release: two countries side by side, "gbr" (lon 0–10) and "nor"
# (lon 10–20), each with one state; gbr has two county packs, nor has one.
_NO_RECIPES = "# no countries\n"
_NO_RECIPE = '[NO]\niso3 = "nor"\nstate_level = 4\ncounty_level = 7\n'


def _square(lon: float, lat: float = 0, size: float = 10) -> dict[str, Any]:
    e, n = lon + size, lat + size
    return {"type": "Polygon", "coordinates": [[[lon, lat], [e, lat], [e, n], [lon, n], [lon, lat]]]}


def _feature(name: str, parent: str | None, geometry: dict[str, Any], *,
             layer: str | None = None, source: str = "gsak", **extra: Any) -> dict[str, Any]:
    props = {"name": name, "parent": parent, "version": 1, "source": source, "licence": "ODbL"}
    if layer:
        props["layer"] = layer
    return {"type": "Feature", "properties": props | extra, "geometry": geometry}


def _write(path: Path, *features: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": list(features)}),
                    encoding="utf-8")
    return path


def _names(path: Path) -> list[str]:
    return [f["properties"]["name"] for f in json.loads(path.read_text(encoding="utf-8"))["features"]]


@pytest.fixture
def previous(tmp_path: Path) -> Path:
    root = tmp_path / "previous"
    _write(root / "countries" / "world.geojson",
           _feature("United Kingdom", None, _square(0)), _feature("Norway", None, _square(10)))
    _write(root / "states" / "gbr.geojson", _feature("South East", "gbr", _square(0)))
    _write(root / "states" / "nor.geojson", _feature("Old Oslo", "nor", _square(10)))
    _write(root / "counties" / "gbr_a.geojson", _feature("Kent", "gbr", _square(0, 0, 5)))
    _write(root / "counties" / "gbr_b.geojson", _feature("Essex", "gbr", _square(5, 0, 5)))
    _write(root / "counties" / "nor_all_nor.geojson", _feature("Old Asker", "nor", _square(10)))
    (root / "boundaries.db").write_bytes(b"not read by the build")
    bd.gsak._write_manifest(root, 47, {"world.geojson": 46, "gbr.geojson": 1, "nor.geojson": 3},
                            {"gbr_a.geojson": 1, "gbr_b.geojson": 2, "nor_all_nor.geojson": 4})
    return root


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "osm.toml"
    path.write_text(_NO_RECIPES, encoding="utf-8")
    return path


def _committed(tmp_path: Path, iso3: str, layer: str, pack: str, *names: str) -> Path:
    """A committed source; its regions share the country's square as vertical strips."""
    lon = {"gbr": 0.0, "nor": 10.0}[iso3]
    width = 10 / len(names)
    features = []
    for i, name in enumerate(names):
        w, e = lon + i * width, lon + (i + 1) * width
        ring = [[w, 0], [e, 0], [e, 10], [w, 10], [w, 0]]
        features.append(_feature(name, iso3, {"type": "Polygon", "coordinates": [ring]},
                                 layer=layer, source="Kartverket"))
    root = tmp_path / "sources"
    _write(root / iso3 / bd.LAYER_DIR[layer] / f"{pack}.geojson", *features)
    (root / iso3 / "SOURCE.md").write_text("Kartverket, 2024-01-01, CC BY 4.0", encoding="utf-8")
    return root


def _osm(tmp_path: Path) -> Path:
    root = tmp_path / "osm"
    for layer, name in (("state", "nor"), ("county", "nor_all_nor")):
        _write(root / "nor" / bd.LAYER_DIR[layer] / f"{name}.geojson",
               _feature(f"OSM {layer}", "nor", _square(10), layer=layer, source="osm", osm_id="r1"))
    (root / "nor" / "osm_extract_nor.json").write_text(
        json.dumps({"osm_timestamp": "2026-10-27T20:21:00Z"}), encoding="utf-8")
    return root


def _status(report: bd.Report) -> dict[str, tuple[str, int]]:
    return {f"{r.pack.layer}/{r.pack.name}": (r.status, r.version) for r in report.results}


# ── Rebuild from the previous release ────────────────────────────────────────

def test_unchanged_packs_are_copied_byte_for_byte(tmp_path: Path, previous: Path, config: Path) -> None:
    out = tmp_path / "out"
    report = bd.build(out_dir=out, previous_dir=previous, osm_config=config)
    assert _status(report) == {
        "country/world.geojson": ("unchanged", 46),
        "state/gbr.geojson": ("unchanged", 1), "state/nor.geojson": ("unchanged", 3),
        "county/gbr_a.geojson": ("unchanged", 1), "county/gbr_b.geojson": ("unchanged", 2),
        "county/nor_all_nor.geojson": ("unchanged", 4),
    }
    for path in previous.rglob("*.geojson"):
        assert (out / path.relative_to(previous)).read_bytes() == path.read_bytes()


def test_result_passes_verification_and_resolves(tmp_path: Path, previous: Path, config: Path,
                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vr, "_SMOKE_COORDS", ((5.0, 5.0, "United Kingdom"),))
    out = tmp_path / "out"
    bd.build(out_dir=out, previous_dir=previous, osm_config=config,
             sources=_committed(tmp_path, "nor", "state", "nor", "Akershus", "Oslo"))
    assert vr.verify(out) == []
    store = BoundaryStore(out)
    try:
        resolver = TerritoryResolver(store)
        assert resolver.resolve(2, 7) == ("United Kingdom", "South East", "Essex")
        assert resolver.resolve(2, 12) == ("Norway", "Akershus", "Old Asker")
        assert resolver.resolve(2, 18) == ("Norway", "Oslo", "Old Asker")
    finally:
        store.close()


def test_dataset_version_is_the_same_in_both_files(tmp_path: Path, previous: Path, config: Path) -> None:
    # They differed in the first release, so the app offered the update forever (#781).
    out = tmp_path / "out"
    bd.build(out_dir=out, previous_dir=previous, osm_config=config)
    db = sqlite3.connect(out / "boundaries.db")
    try:
        assert db.execute("SELECT version FROM file_version WHERE layer = 'dataset'").fetchall() == [(48,)]
    finally:
        db.close()
    assert json.loads((out / "manifest.json").read_text())["dataset_version"] == "48"


def test_dataset_version_must_increase(tmp_path: Path, previous: Path, config: Path) -> None:
    with pytest.raises(bd.BuildError, match="must be higher"):
        bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config, dataset_version=47)


def test_names_of_the_previous_release_are_corrected(tmp_path: Path, previous: Path, config: Path) -> None:
    # #1285: the correction changes the content, so the pack gets a new version.
    _write(previous / "counties" / "gbr_a.geojson", _feature("East_Sussex", "gbr", _square(0, 0, 5)))
    manifest = json.loads((previous / "manifest.json").read_text())
    manifest["packs"]["gbr_a.geojson"].update(bd.gsak._file_digest(previous / "counties" / "gbr_a.geojson"))
    (previous / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    report = bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config)
    assert _status(report)["county/gbr_a.geojson"] == ("changed", 2)
    path = tmp_path / "out" / "counties" / "gbr_a.geojson"
    assert _names(path) == ["East Sussex"]
    feature = json.loads(path.read_text(encoding="utf-8"))["features"][0]
    assert feature["properties"]["layer"] == "county" and feature["properties"]["version"] == 2
    assert feature["bbox"] == [0, 0, 5, 5]


def test_incomplete_previous_release_is_an_error(tmp_path: Path, previous: Path, config: Path) -> None:
    (previous / "counties" / "gbr_b.geojson").unlink()
    with pytest.raises(bd.BuildError, match="gbr_b.geojson: not found"):
        bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config)


def test_output_folder_must_be_empty(tmp_path: Path, previous: Path, config: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(bd.BuildError, match="not empty"):
        bd.build(out_dir=out, previous_dir=previous, osm_config=config)
    assert (out / "keep.txt").read_text(encoding="utf-8") == "mine"


# ── Overlay rules ────────────────────────────────────────────────────────────

def test_source_replaces_all_packs_of_its_country_and_layer(
        tmp_path: Path, previous: Path, config: Path) -> None:
    out = tmp_path / "out"
    report = bd.build(out_dir=out, previous_dir=previous, osm_config=config,
                      sources=_committed(tmp_path, "gbr", "county", "gbr_all_gbr", "Medway", "Thurrock"))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest["packs"]) == ["gbr_all_gbr.geojson", "nor_all_nor.geojson"]
    assert report.removed == report.kept == ["gbr_a.geojson", "gbr_b.geojson"]
    status = _status(report)
    assert status["county/gbr_all_gbr.geojson"] == ("new", 1)
    assert status["state/gbr.geojson"] == ("unchanged", 1)  # the other layer keeps its source


def test_osm_packs_replace_the_base(tmp_path: Path, previous: Path, config: Path) -> None:
    config.write_text(_NO_RECIPE, encoding="utf-8")
    out = tmp_path / "out"
    report = bd.build(out_dir=out, previous_dir=previous, osm_config=config, osm_dir=_osm(tmp_path))
    assert _status(report)["state/nor.geojson"] == ("changed", 4)
    assert _names(out / "states" / "nor.geojson") == ["OSM state"]
    assert _names(out / "counties" / "nor_all_nor_v48.geojson") == ["OSM county"]
    text = (out / "build_report.md").read_text(encoding="utf-8")
    assert "nor state: osm, ODbL (osm, OSM data of 2026-10-27T20:21:00Z)" in text


def test_missing_osm_packs_are_an_error_unless_skipped(tmp_path: Path, previous: Path, config: Path) -> None:
    config.write_text(_NO_RECIPE, encoding="utf-8")
    with pytest.raises(bd.BuildError, match="run osm_extract.py NO"):
        bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config,
                 osm_dir=tmp_path / "osm")
    report = bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config)
    assert report.notes == ["OSM packs left out: nor"]


@pytest.mark.parametrize("with_osm", [True, False])
def test_two_sources_for_one_country_and_layer_are_an_error(
        tmp_path: Path, previous: Path, config: Path, with_osm: bool) -> None:
    # Also with the OSM packs skipped: the result must not depend on that.
    config.write_text(_NO_RECIPE, encoding="utf-8")
    with pytest.raises(bd.BuildError, match="more than one source.*nor state"):
        bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config,
                 osm_dir=_osm(tmp_path) if with_osm else None,
                 sources=_committed(tmp_path, "nor", "state", "nor", "Oslo"))


def test_committed_source_is_unchanged_in_the_next_build(tmp_path: Path, previous: Path, config: Path) -> None:
    sources = _committed(tmp_path, "nor", "state", "nor", "Akershus", "Oslo")
    first, second = tmp_path / "first", tmp_path / "second"
    report = bd.build(out_dir=first, previous_dir=previous, osm_config=config, sources=sources)
    assert _status(report)["state/nor.geojson"] == ("changed", 4)
    report = bd.build(out_dir=second, previous_dir=first, osm_config=config, sources=sources)
    assert {status for status, _version in _status(report).values()} == {"unchanged"}
    assert (second / "states" / "nor.geojson").read_bytes() == (first / "states" / "nor.geojson").read_bytes()


def test_committed_states_are_simplified_with_shared_borders(tmp_path: Path) -> None:
    border = [[15, y / 10] for y in range(0, 101)]  # straight, so nearly all of it is redundant
    west = _feature("W", "nor", {"type": "Polygon", "coordinates": [[[10, 0], *border, [10, 10], [10, 0]]]})
    east = _feature("E", "nor", {"type": "Polygon", "coordinates": [[[20, 10], *border[::-1], [20, 0], [20, 10]]]})
    features = copy.deepcopy([west, east])
    assert bd._simplify_states(features, 0.0005) == []
    shapes = [bd._shp_shape(f["geometry"]) for f in features]
    assert all(len(s.exterior.coords) < 10 for s in shapes)
    assert shapes[0].union(shapes[1]).area == pytest.approx(100)


@pytest.mark.parametrize("break_it, message", [
    (lambda root: (root / "nor" / "SOURCE.md").unlink(), "SOURCE.md is missing"),
    (lambda root: (root / "nor" / "Oslo.txt").write_text("1,1"), "must be in <iso3>/states"),
    (lambda root: (root / "nor" / "states" / "Oslo.txt").write_text("1,1"), "use one format"),
    (lambda root: _write(root / "nor" / "states" / "nor.geojson",
                         _feature("Os_lo", "nor", _square(10), layer="state")), "underscore"),
    (lambda root: (root / "swe").mkdir(), "sources/swe: no .geojson or .txt"),
])
def test_bad_sources_stop_the_build(tmp_path: Path, previous: Path, config: Path,
                                    break_it: Any, message: str) -> None:
    sources = _committed(tmp_path, "nor", "state", "nor", "Oslo")
    break_it(sources)
    with pytest.raises(bd.BuildError, match=message):
        bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config, sources=sources)
    assert not (tmp_path / "out").exists()


def test_gsak_txt_polygons_as_a_committed_source(tmp_path: Path, previous: Path, config: Path) -> None:
    country = tmp_path / "sources" / "nor"
    for name, west, east in (("Akershus", 10, 15), ("Troms\u00f8", 15, 20)):
        path = country / "states" / f"{name}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# GsakName={name}\n0,{west}\n0,{east}\n10,{east}\n10,{west}\n0,{west}\n",
                        encoding="utf-8")
    (country / "SOURCE.md").write_text("Source: Kartverket\nLicence: CC BY 4.0\n", encoding="utf-8")
    out = tmp_path / "out"
    report = bd.build(out_dir=out, previous_dir=previous, osm_config=config, sources=tmp_path / "sources")
    assert _status(report)["state/nor.geojson"] == ("changed", 4)
    assert _names(out / "states" / "nor.geojson") == ["Akershus", "Troms\u00f8"]
    assert "nor state: Kartverket, CC BY 4.0 (committed, GSAK .txt, sources/nor/SOURCE.md)" in (
        out / "build_report.md").read_text(encoding="utf-8")


# ── County packs and older installations ──────────────────────────────────────

def _county(root: Path, db_from: Path, lat: float, lon: float) -> str | None:
    """Look up a county with the boundaries.db of one release and the packs of another."""
    mixed = root.parent / f"{db_from.name}_with_{root.name}"
    if not mixed.exists():
        shutil.copytree(root, mixed)
        shutil.copyfile(db_from / "boundaries.db", mixed / "boundaries.db")
    store = BoundaryStore(mixed)
    try:
        return TerritoryResolver(store).resolve(lat, lon).county
    finally:
        store.close()


def test_older_installations_still_find_their_counties(
        tmp_path: Path, previous: Path, config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The app gets packs from the latest release, whatever its boundaries.db is.
    monkeypatch.setattr(bd._packs, "fetch_pack", lambda *_args, **_kwargs: False)
    releases = [tmp_path / name for name in ("r48", "r49", "r50", "r51")]
    names = [("Old Asker",), ("Asker", "Oslo"), ("Oslo", "Asker", "Moss"), ("Oslo", "Asker", "Moss")]
    base = previous
    for out, counties in zip(releases, names):
        sources = (_committed(tmp_path, "nor", "county", "nor_all_nor", *counties)
                   if len(counties) > 1 else None)
        bd.build(out_dir=out, previous_dir=base, osm_config=config, sources=sources)
        base = out

    manifest = json.loads((releases[-1] / "manifest.json").read_text(encoding="utf-8"))
    assert "nor_all_nor_v50.geojson" in manifest["packs"]  # r51 changed nothing
    assert list(manifest["old_packs"]) == ["nor_all_nor.geojson", "nor_all_nor_v49.geojson"]
    assert [_county(releases[-1], old, 2, 11) for old in releases] == ["Old Asker", "Asker", "Oslo", "Oslo"]
    assert vr._verify_checksums(manifest, releases[-1]) == []


def test_new_borders_alone_keep_the_file_name(tmp_path: Path, previous: Path, config: Path) -> None:
    report = bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config,
                      sources=_committed(tmp_path, "nor", "county", "nor_all_nor", "Old Asker"))
    assert _status(report)["county/nor_all_nor.geojson"] == ("changed", 5)
    assert (tmp_path / "out" / "counties" / "nor_all_nor.geojson").is_file()
    assert report.kept == []


def test_a_returning_pack_does_not_take_the_name_of_an_old_one(
        tmp_path: Path, previous: Path, config: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    sources = _committed(tmp_path, "gbr", "county", "gbr_all_gbr", "Medway", "Thurrock")
    bd.build(out_dir=first, previous_dir=previous, osm_config=config, sources=sources)
    (sources / "gbr" / "counties" / "gbr_all_gbr.geojson").unlink()
    _committed(tmp_path, "gbr", "county", "gbr_a", "Surrey")
    bd.build(out_dir=second, previous_dir=first, osm_config=config, sources=sources)
    assert _names(second / "counties" / "gbr_a.geojson") == ["Kent"]
    assert _names(second / "counties" / "gbr_a_v49.geojson") == ["Surrey"]


def test_sources_cannot_use_the_ending_of_a_renamed_pack(
        tmp_path: Path, previous: Path, config: Path) -> None:
    with pytest.raises(bd.BuildError, match="gbr_a_v2.geojson: names ending in _v"):
        bd.build(out_dir=tmp_path / "out", previous_dir=previous, osm_config=config,
                 sources=_committed(tmp_path, "gbr", "county", "gbr_a_v2", "Kent"))


# ── GSAK data ────────────────────────────────────────────────────────────────

def _gsak(tmp_path: Path) -> Path:
    """GSAK data for the same countries, without a zip for Norway's states and gbr's pack b."""
    root = tmp_path / "gsak"
    db_path = root / "bb.db3"
    root.mkdir()
    db = sqlite3.connect(db_path)
    db.executescript("""
        CREATE TABLE Version (Type, Country, State, Version integer);
        CREATE TABLE bb_country (File, Country, MaxLat real, MinLat real, MaxLon real, MinLon real);
        CREATE TABLE bb_state (Country, File, MaxLat real, MinLat real, MaxLon real, MinLon real, Sname);
        CREATE TABLE bb_county (Country, State, File, MaxLat real, MinLat real, MaxLon real, MinLon real, Cname);
        INSERT INTO Version VALUES ('c', '', '', 46);
        INSERT INTO bb_country VALUES ('1.txt', 'United Kingdom', 10, 0, 10, 0);
        INSERT INTO bb_country VALUES ('2.txt', 'Norway', 10, 0, 20, 10);
        INSERT INTO bb_state VALUES ('gbr', '1', 10, 0, 10, 0, 'South East');
        INSERT INTO bb_state VALUES ('gbr', '2', 10, 0, 10, 0, 'Wales');
        INSERT INTO bb_state VALUES ('nor', '1', 10, 0, 20, 10, 'Oslo');
        INSERT INTO bb_county VALUES ('gbr', 'a', '1', 5, 0, 5, 0, 'Kent');
        INSERT INTO bb_county VALUES ('gbr', 'b', '1', 5, 0, 10, 5, 'East_Sussex');
        INSERT INTO bb_county VALUES ('nor', 'all_nor', '1', 10, 0, 20, 10, 'Asker');
    """)
    db.close()

    def write_zip(path: Path, **entries: tuple[float, float]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as zf:
            for name, (lon, size) in entries.items():
                ring = _square(lon, 0, size)["coordinates"][0]
                zf.writestr(f"{name[1:]}.txt", "\n".join(f"{y},{x}" for x, y in ring))

    write_zip(root / "country_v46.zip", _1=(0, 10), _2=(10, 10))
    write_zip(root / "states" / "gbr.zip", _1=(0, 10))
    write_zip(root / "counties" / "gbr" / "a.zip", _1=(0, 5))
    write_zip(root / "counties" / "nor" / "all_nor.zip", _1=(10, 10))
    return root


def test_gsak_base_reports_every_gap_by_name(tmp_path: Path, config: Path) -> None:
    gsak_dir, out = _gsak(tmp_path), tmp_path / "out"
    report = bd.build(out_dir=out, gsak_dir=gsak_dir, bb_path=gsak_dir / "bb.db3",
                      osm_config=config, dataset_version=1)
    assert report.missing == ["state gbr: 1 of 2: Wales", "state nor: all 1", "county gbr/b: all 1"]
    assert "- state gbr: 1 of 2: Wales" in (out / "build_report.md").read_text(encoding="utf-8")
    assert _names(out / "countries" / "world.geojson") == ["United Kingdom", "Norway"]


def test_regions_listed_twice_are_not_reported_as_missing() -> None:
    # bb.db3 has two rows for every Jamaican state; only one is converted (#1512).
    bb, converted = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
    try:
        bb.executescript("""
            CREATE TABLE bb_country (File, Country);
            CREATE TABLE bb_state (Country, File, Sname);
            CREATE TABLE bb_county (Country, State, File, Cname);
            INSERT INTO bb_state VALUES
                ('jam', 'Kingston', 'Kingston'), ('jam', 'Hanover', 'Hanover'),
                ('jam', 'Kingston', 'Kingston'), ('jam', 'Hanover', 'Hanover'),
                ('nor', 'Oslo_1', 'Oslo'), ('nor', 'Oslo_2', 'Oslo');
        """)
        bd.gsak.create_schema(converted)
        add = "INSERT INTO region_state VALUES (?, 'x', 'x', 'x', 0, 1, 1)"
        converted.executemany(add, [(1,), (4,), (5,)])  # either row of a pair counts
        # Two files with the same name are two polygons, so a lost one is a gap.
        assert bd._missing_regions(bb, converted) == ["state nor: 1 of 2: Oslo"]
        converted.execute("DELETE FROM region_state WHERE id = 4")
        assert bd._missing_regions(bb, converted) == [
            "state jam: 1 of 2: Hanover", "state nor: 1 of 2: Oslo"]
    finally:
        bb.close()
        converted.close()


def test_losing_a_pack_of_the_previous_release_is_an_error(
        tmp_path: Path, previous: Path, config: Path) -> None:
    gsak_dir = _gsak(tmp_path)
    args: dict[str, Any] = {"out_dir": tmp_path / "out", "previous_dir": previous, "gsak_dir": gsak_dir,
                            "bb_path": gsak_dir / "bb.db3", "osm_config": config}
    with pytest.raises(bd.BuildError, match="no source any more: nor.geojson, gbr_b.geojson"):
        bd.build(**args)
    report = bd.build(**args, allow_removed=True)
    assert report.removed == ["nor.geojson", "gbr_b.geojson"]


# ── Previous release download, command line ──────────────────────────────────

def test_download_previous_fetches_only_what_is_missing(
        tmp_path: Path, previous: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched = []

    def fetch(name: str, dest_dir: Path) -> bool:
        fetched.append(name)
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / name).write_bytes(next(previous.rglob(name)).read_bytes())
        return True

    monkeypatch.setattr(bd._packs, "fetch_manifest",
                        lambda: json.loads((previous / "manifest.json").read_text(encoding="utf-8")))
    monkeypatch.setattr(bd._packs, "fetch_pack", fetch)
    copy_dir = tmp_path / "copy"
    bd.download_previous(copy_dir)
    assert len(fetched) == 7
    (copy_dir / "states" / "gbr.geojson").unlink()
    fetched.clear()
    bd.download_previous(copy_dir)
    assert fetched == ["gbr.geojson"]
    assert bd.Previous(copy_dir).dataset_version == 47


def test_download_previous_leaves_other_folders_alone(
        tmp_path: Path, previous: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bd._packs, "fetch_manifest", lambda: {"dataset_version": "99"})
    with pytest.raises(bd.BuildError, match="different release"):
        bd.download_previous(previous)
    with pytest.raises(bd.BuildError, match="not empty"):
        bd.download_previous(tmp_path)


def test_main_exit_code(tmp_path: Path, previous: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--previous", str(previous), "--skip-osm", "--out-dir", str(tmp_path / "out")]
    assert bd.main(args) == 0
    assert "OK — 6 packs: 0 new, 0 changed, 6 unchanged" in capsys.readouterr().out
    assert bd.main(args) == 1  # the folder isn't empty any more
    assert "not empty" in capsys.readouterr().out
