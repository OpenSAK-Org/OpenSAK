# tests/unit-tests/test_pack_format.py — boundary pack validator (tools/boundaries/pack_format.py).

import json
from pathlib import Path
from typing import Any

import pytest

from opensak.geo.country_parents import PARENT_COUNTRIES
from tools.boundaries import pack_format as pf

_SQUARE = [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]
_BOWTIE = [[[0, 0], [2, 2], [2, 0], [0, 2], [0, 0]]]


def _feature(coords: Any = _SQUARE, kind: str = "Polygon", **props: Any) -> dict[str, Any]:
    base = {"layer": "state", "name": "Hamilton", "parent": "bmu",
            "source": "osm", "licence": "ODbL"}
    base.update(props)
    return {
        "type": "Feature",
        "properties": {k: v for k, v in base.items() if v is not None},
        "geometry": {"type": kind, "coordinates": coords},
    }


def _write(path: Path, *features: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": list(features)}),
                    encoding="utf-8")
    return path


def _check(tmp_path: Path, *features: dict[str, Any], generated: bool = False) -> list[pf.Issue]:
    return pf.validate_file(_write(tmp_path / "states" / "bmu.geojson", *features),
                            generated=generated)


def _only(issues: list[pf.Issue]) -> str:
    assert len(issues) == 1, [str(i) for i in issues]
    return issues[0].message


# ── Path ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path, layer, iso3", [
    ("states/nor.geojson", "state", "nor"),
    ("counties/gbr_all_gbr.geojson", "county", "gbr"),
    ("counties/can_British_Columbia.geojson", "county", "can"),
])
def test_pack_path_gives_layer_and_country(path: str, layer: str, iso3: str) -> None:
    assert pf.parse_pack_path(Path(path)) == (pf.PackId(layer, iso3), None)


@pytest.mark.parametrize("path, message", [
    ("nor.geojson", "folder named states or counties"),
    ("countries/world.geojson", "folder named states or counties"),
    ("states/NOR.geojson", "file name must be"),
    ("states/no.geojson", "file name must be"),
    ("states/nor.json", "file name must be"),
    ("states/nro.geojson", "not an ISO 3166-1"),
    ("counties/gbr.geojson", "file name must be"),
    ("counties/can_British Columbia.geojson", "file name must be"),
    ("counties/can_Québec.geojson", "file name must be"),
])
def test_bad_pack_paths(path: str, message: str) -> None:
    pack, problem = pf.parse_pack_path(Path(path))
    assert pack is None
    assert problem is not None and message in problem


def test_every_code_in_the_published_data_is_accepted() -> None:
    for code in PARENT_COUNTRIES:
        assert pf.parse_pack_path(Path(f"states/{code}.geojson"))[1] is None


# ── Properties ────────────────────────────────────────────────────────────────

def test_valid_contribution_has_no_issues(tmp_path: Path) -> None:
    names = ("St. George's", "Trøndelag", "Québec", "Łódzkie", "北京市")
    assert _check(tmp_path, _feature(), *(_feature(name=n) for n in names)) == []


@pytest.mark.parametrize("key", pf.REQUIRED_PROPERTIES)
def test_required_properties(tmp_path: Path, key: str) -> None:
    missing: dict[str, Any] = {key: None}
    blank: dict[str, Any] = {key: " "}
    assert _only(_check(tmp_path, _feature(**missing))) == f"property '{key}' is missing"
    assert "non-empty text" in _only(_check(tmp_path, _feature(**blank)))


@pytest.mark.parametrize("props, message", [
    ({"layer": "county"}, "the file is a state pack"),
    ({"parent": "BMU"}, "expected 'bmu'"),
    ({"name": "St_George"}, "underscore"),
    ({"name": "Hamilton "}, "starts or ends with a space"),
    ({"name": "Tr\ufffdndelag"}, "text encoding"),
    ({"name": "Que\u0301bec"}, "NFC"),
    # As in the published data: "Peñaloza" and "Urōzgān" in UTF-8, read as Latin-1
    ({"name": "Pe\u00c3\u00b1aloza"}, "garbled"),
    ({"name": "Ur\u00c5\u008dzg\u00c4\u0081n"}, "garbled"),
])
def test_wrong_property_values(tmp_path: Path, props: dict[str, str], message: str) -> None:
    assert message in _only(_check(tmp_path, _feature(**props)))


def test_repeated_name_is_only_a_warning(tmp_path: Path) -> None:
    issues = _check(tmp_path, _feature(), _feature())
    assert "Hamilton" in _only(issues)
    assert not pf.has_errors(issues)


# ── Geometry ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("coords, message", [
    (_BOWTIE, "Self-intersection"),
    ([], "empty"),
    ([[[0, 0], [2, 0], [0, 0]]], "at least 4"),
    ([[[0, 0], [2, 0], [2, 2], [0, 2]]], "not closed"),
    ([[[0, 0], ["2", 0], [2, 2], [0, 0]]], "must be numbers"),
    ([[[0, 0], [2], [2, 2], [0, 0]]], "[longitude, latitude]"),
    # UTM metres instead of degrees
    ([[[598000, 6643000], [599000, 6643000], [599000, 6644000], [598000, 6643000]]],
     "outside the valid range"),
    ([[[179, 0], [-179, 0], [-179, 2], [179, 2], [179, 0]]], "antimeridian"),
])
def test_bad_polygons(tmp_path: Path, coords: Any, message: str) -> None:
    assert message in _only(_check(tmp_path, _feature(coords)))


def test_geometry_type(tmp_path: Path) -> None:
    assert "not Point" in _only(_check(tmp_path, _feature([0, 0], "Point")))
    feature = _feature()
    feature["geometry"] = None
    assert "missing" in _only(_check(tmp_path, feature))


def test_region_split_at_the_antimeridian_is_valid(tmp_path: Path) -> None:
    east = [[[179, 0], [180, 0], [180, 2], [179, 2], [179, 0]]]
    west = [[[-180, 0], [-179, 0], [-179, 2], [-180, 2], [-180, 0]]]
    assert _check(tmp_path, _feature([east, west], "MultiPolygon")) == []


def test_ring_along_the_pole_is_valid(tmp_path: Path) -> None:
    # Antarctica: the ring is closed along -90°, from 180° back to -180°.
    ring = [[-180, -90], [-180, -70], [0, -65], [180, -70], [180, -90], [-180, -90]]
    assert _check(tmp_path, _feature([ring])) == []


def test_wrong_extension_in_a_layer_folder_is_reported(tmp_path: Path) -> None:
    _write(tmp_path / "states" / "bmu.json", _feature())
    count, issues = pf.validate_path(tmp_path)
    assert count == 1 and "file name must be" in _only(issues)


# ── Files ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("content, message", [
    (b"{", "UTF-8 JSON"),
    ('{"type": "Tr\u00f8ndelag"}'.encode("latin-1"), "UTF-8 JSON"),
    (b'{"type": NaN}', "UTF-8 JSON"),
    (b"[]", "FeatureCollection"),
    (b'{"type": "FeatureCollection", "features": []}', "no features"),
    (b'{"type": "FeatureCollection", "features": [1]}', "GeoJSON Feature"),
])
def test_unusable_files(tmp_path: Path, content: bytes, message: str) -> None:
    path = tmp_path / "states" / "bmu.geojson"
    path.parent.mkdir()
    path.write_bytes(content)
    assert message in _only(pf.validate_file(path))


def test_file_size_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pf, "WARN_FILE_SIZE", 10)
    issues = _check(tmp_path, _feature())
    assert "large" in _only(issues) and not pf.has_errors(issues)
    monkeypatch.setattr(pf, "MAX_FILE_SIZE", 10)
    issues = _check(tmp_path, _feature())
    assert "at most" in _only(issues) and pf.has_errors(issues)
    assert _check(tmp_path, _feature(version=1), generated=True) == []


# ── Contribution folders ──────────────────────────────────────────────────────

def test_source_folder_needs_source_md(tmp_path: Path) -> None:
    sources = tmp_path / "sources"
    _write(sources / "bmu" / "states" / "bmu.geojson", _feature())
    count, issues = pf.validate_path(sources)
    assert count == 1
    assert "SOURCE.md" in _only(issues)
    (sources / "bmu" / "SOURCE.md").write_text("OSM", encoding="utf-8")
    assert pf.validate_path(sources) == (1, [])


def test_source_folder_must_match_the_country(tmp_path: Path) -> None:
    path = _write(tmp_path / "sources" / "gbr" / "states" / "bmu.geojson", _feature())
    assert "expected sources/bmu/" in _only(pf.validate_file(path))


def test_gsak_txt_polygons_are_checked_after_conversion(tmp_path: Path) -> None:
    country = tmp_path / "sources" / "bmu"
    (country / "states").mkdir(parents=True)
    polygon = country / "states" / "Hamilton.txt"
    polygon.write_text("# GsakName=Hamilton\n0,0\n0,2\n2,2\n2,0\n0,0\n", encoding="utf-8")
    (country / "SOURCE.md").write_text("Source: osm\nLicence: ODbL\n", encoding="utf-8")
    assert pf.validate_path(tmp_path / "sources") == (1, [])

    polygon.write_text("# GsakName=St_George\n0,0\n0,2\n2,2\n2,0\n0,0\n", encoding="utf-8")
    assert "underscore" in _only(pf.validate_path(tmp_path / "sources")[1])
    _write(country / "states" / "bmu.geojson", _feature())
    assert any("use one format" in i.message for i in pf.validate_path(tmp_path / "sources")[1])


def test_missing_or_empty_folder_is_an_error(tmp_path: Path) -> None:
    assert pf.has_errors(pf.validate_path(tmp_path / "nope")[1])
    assert pf.has_errors(pf.validate_path(tmp_path)[1])


# ── Generated packs ───────────────────────────────────────────────────────────

def test_gsak_derived_pack_passes_only_as_generated(tmp_path: Path) -> None:
    feature = _feature(layer=None, name="East_Sussex", version=1)
    assert _check(tmp_path, feature, generated=True) == []
    assert len(_check(tmp_path, feature)) == 2  # no layer, underscore


def test_generated_pack_needs_a_version(tmp_path: Path) -> None:
    assert _only(_check(tmp_path, _feature(), generated=True)) == "property 'version' is missing"


def test_generated_world_pack(tmp_path: Path) -> None:
    world = _write(tmp_path / "countries" / "world.geojson",
                   _feature(layer=None, name="Bermuda", parent=None, version=46))
    assert pf.validate_file(world, generated=True) == []
    assert pf.has_errors(pf.validate_file(world))


# ── Command line ──────────────────────────────────────────────────────────────

def test_main_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(tmp_path / "states" / "bmu.geojson", _feature())
    assert pf.main([str(path)]) == 0
    assert "OK — 1 pack(s) checked" in capsys.readouterr().out
    _write(path, _feature(_BOWTIE))
    assert pf.main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "error: states/bmu.geojson, feature 0 (Hamilton): invalid geometry" in out
    assert "FAILED" in out
