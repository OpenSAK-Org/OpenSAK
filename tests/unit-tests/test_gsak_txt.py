# tests/unit-tests/test_gsak_txt.py — GSAK .txt polygons as contributions (tools/boundaries/gsak_txt.py).

from pathlib import Path

import pytest
from shapely.geometry import shape

from tools.boundaries import gsak_txt as gt

_SOURCE_MD = "# Great Britain\n\n- **Source:** OpenStreetMap\n- **Licence:** ODbL\n"


def _ring(lon: float, lat: float = 0, size: float = 1, sep: str = ",") -> str:
    corners = [(lat, lon), (lat, lon + size), (lat + size, lon + size), (lat + size, lon), (lat, lon)]
    return "".join(f"{y}{sep}{x}\n" for y, x in corners)


def _write(path: Path, name: str, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# GsakName={name}\n# (c) OpenStreetMap contributors\n\n{body}", encoding="utf-8")
    return path


@pytest.fixture
def country(tmp_path: Path) -> Path:
    root = tmp_path / "gbr"
    root.mkdir()
    (root / "SOURCE.md").write_text(_SOURCE_MD, encoding="utf-8")
    return root


def _convert(country: Path) -> tuple[list[dict], list[str]]:
    packs, stray = gt.find_packs(country)
    assert len(packs) == 1 and not stray
    data, errors = gt.convert(packs[0])
    return data["features"], [message for _path, message in errors]


def test_layout_gives_the_pack_names(country: Path) -> None:
    for folder in ("states", "counties", "counties/Wales"):
        _write(country / folder / "a.txt", "A", _ring(0))
    stray = _write(country / "a.txt", "A", _ring(0))
    packs, others = gt.find_packs(country)
    assert {(p.layer, p.iso3, p.name) for p in packs} == {
        ("state", "gbr", "gbr.geojson"), ("county", "gbr", "gbr_all_gbr.geojson"),
        ("county", "gbr", "gbr_Wales.geojson")}
    assert others == [stray]


@pytest.mark.parametrize("sep", ["\t", ",", ", ", " "])
def test_name_properties_and_coordinates(country: Path, sep: str) -> None:
    _write(country / "counties" / "Isle_of_Wight.txt", "Isle of Wight", _ring(-2, 50, sep=sep))
    features, errors = _convert(country)
    assert errors == []
    assert features[0]["properties"] == {"layer": "county", "name": "Isle of Wight", "parent": "gbr",
                                         "source": "OpenStreetMap", "licence": "ODbL"}
    assert shape(features[0]["geometry"]).bounds == (-2, 50, -1, 51)  # lon, lat


def test_files_with_the_same_name_become_one_region(country: Path) -> None:
    # As in the GBR data (#839): Northern_Scotland_1.txt … _4.txt, a mainland and islands.
    _write(country / "states" / "Northern_Scotland_1.txt", "Northern Scotland", _ring(0))
    _write(country / "states" / "Northern_Scotland_2.txt", "Northern Scotland", _ring(5))
    features, errors = _convert(country)
    assert errors == [] and len(features) == 1
    geom = shape(features[0]["geometry"])
    assert geom.is_valid and geom.geom_type == "MultiPolygon" and geom.area == 2


def test_parts_that_share_a_border_are_joined(country: Path) -> None:
    _write(country / "states" / "1.txt", "Wales", _ring(0))
    _write(country / "states" / "2.txt", "Wales", _ring(1))
    geom = shape(_convert(country)[0][0]["geometry"])
    assert geom.is_valid and geom.area == 2


def test_exclusion_area_is_a_hole(country: Path) -> None:
    _write(country / "counties" / "1.txt", "Surrey",
           f"# Inclusion area\n{_ring(0, 0, 3)}# Exclusion area\n{_ring(1, 1)}")
    features, errors = _convert(country)
    assert errors == [] and shape(features[0]["geometry"]).area == 8


def test_ring_that_is_not_closed_is_closed(country: Path) -> None:
    _write(country / "counties" / "1.txt", "Kent", "0,0\n0,1\n1,1\n1,0\n")
    features, errors = _convert(country)
    assert errors == [] and shape(features[0]["geometry"]).area == 1


@pytest.mark.parametrize("content, message", [
    ("0,0\n0,1\n1,1\n", "GsakName"),
    ("# GsakName=\n0,0\n0,1\n1,1\n", "GsakName"),
    ("# GsakName=Kent\n", "no coordinates"),
    ("# GsakName=Kent\n0,0\n0,1\n", "at least 3"),
    ("# GsakName=Kent\n0,0\n0,1\n1,x\n1,1\n", "line 4 is not"),
    ("# GsakName=Kent\n0,0\n0,1,2\n1,1\n", "line 3 is not"),
    ("# GsakName=Kent\n6643000,598000\n6643000,599000\n6644000,599000\n", "outside the valid range"),
    ("# GsakName=Kent\n0,0\n2,2\n0,2\n2,0\n", "Self-intersection"),
])
def test_bad_files_are_reported_not_skipped(country: Path, content: str, message: str) -> None:
    path = country / "counties" / "Kent.txt"
    path.parent.mkdir()
    path.write_text(content, encoding="utf-8")
    _features, errors = _convert(country)
    assert len(errors) == 1 and message in errors[0]


def test_older_file_encoding(country: Path) -> None:
    path = country / "states" / "1.txt"
    path.parent.mkdir()
    path.write_bytes(f"# GsakName=Tr\u00f8ndelag\n{_ring(0)}".encode("cp1252"))
    assert _convert(country)[0][0]["properties"]["name"] == "Tr\u00f8ndelag"


@pytest.mark.parametrize("text, missing", [
    (None, ["SOURCE.md is missing"]),
    ("From OSM", ["'Source: …'", "'Licence: …'"]),
    ("Source: Kartverket\nLicense: CC BY 4.0", []),
    ("Source:\nLicence: ODbL", ["'Source: …'"]),
])
def test_source_md_must_give_source_and_licence(country: Path, text: str | None, missing: list[str]) -> None:
    _write(country / "states" / "1.txt", "Wales", _ring(0))
    if text is None:
        (country / "SOURCE.md").unlink()
    else:
        (country / "SOURCE.md").write_text(text, encoding="utf-8")
    errors = _convert(country)[1]
    assert len(errors) == len(missing)
    assert all(part in error for part, error in zip(missing, errors))
