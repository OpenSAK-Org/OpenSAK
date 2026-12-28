# tests/unit-tests/test_gsak_to_opensak.py — GSAK boundary converter output contract.

import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from tools.boundaries import gsak_to_opensak as conv

_SQUARE = "1.0,1.0\n1.0,2.0\n2.0,2.0\n2.0,1.0\n1.0,1.0\n"


def _write_bb_db3(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE Version (Type, Country, State, Version integer);
        CREATE TABLE bb_country (File, Country, MaxLat real, MinLat real, MaxLon real, MinLon real);
        CREATE TABLE bb_state (Country, File, MaxLat real, MinLat real, MaxLon real, MinLon real, Sname);
        CREATE TABLE bb_county (Country, State, File, MaxLat real, MinLat real, MaxLon real, MinLon real, Cname);
        """
    )
    db.execute("INSERT INTO Version VALUES ('c', '', '', 1)")
    db.execute("INSERT INTO Version VALUES ('s', 'usa', '', 2)")
    db.execute("INSERT INTO Version VALUES ('y', 'usa', 'california', 3)")
    db.execute("INSERT INTO Version VALUES ('y', 'usa', 'texas', 5)")
    db.execute("INSERT INTO bb_country VALUES ('1', 'United States', 2.0, 1.0, 2.0, 1.0)")
    db.execute(
        "INSERT INTO bb_state VALUES ('usa', '1', 2.0, 1.0, 2.0, 1.0, 'California')"
    )
    db.execute(
        "INSERT INTO bb_county VALUES ('usa', 'california', '1', 2.0, 1.0, 2.0, 1.0, 'Alpha County')"
    )
    db.execute(
        "INSERT INTO bb_county VALUES ('usa', 'texas', '2', 2.0, 1.0, 2.0, 1.0, 'Beta County')"
    )
    db.commit()
    db.close()


def _write_county_zip(path: Path, file_id: str, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{file_id}.txt", f"# GsakName={name}\n{_SQUARE}")


def _write_country_zip(path: Path, file_id: str, name: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(file_id, f"# GsakName={name}\n{_SQUARE}")


def _write_state_zip(path: Path, file_id: str, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{file_id}.txt", f"# GsakName={name}\n{_SQUARE}")


def test_county_packs_are_flat_and_manifest_matches_real_versions(tmp_path: Path) -> None:
    bb_path = tmp_path / "bb.db3"
    _write_bb_db3(bb_path)
    _write_country_zip(tmp_path / "country_v1.zip", "1", "United States")
    _write_state_zip(tmp_path / "states" / "usa_v2.zip", "1", "California")
    _write_county_zip(tmp_path / "counties" / "usa" / "california_v3.zip", "1", "Alpha County")
    _write_county_zip(tmp_path / "counties" / "usa" / "texas_v5.zip", "2", "Beta County")

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    _run(bb_path, tmp_path, out_dir)

    counties_dir = out_dir / "counties"
    packs = sorted(p.name for p in counties_dir.iterdir())
    assert packs == ["usa_california.geojson", "usa_texas.geojson"]
    # No nested per-country subdirectory should be created.
    assert all(p.is_file() for p in counties_dir.iterdir())

    db = sqlite3.connect(out_dir / "boundaries.db")
    db.row_factory = sqlite3.Row
    rows = {r["name"]: r["pack"] for r in db.execute("SELECT name, pack FROM region_county")}
    assert rows == {"Alpha County": "usa_california.geojson", "Beta County": "usa_texas.geojson"}
    assert all("/" not in pack for pack in rows.values())

    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert manifest["dataset_version"] == "1"
    assert manifest["baseline"]["world.geojson"]["version"] == "1"
    assert manifest["baseline"]["usa.geojson"]["version"] == "2"
    assert manifest["packs"]["usa_california.geojson"]["version"] == "3"
    assert manifest["packs"]["usa_texas.geojson"]["version"] == "5"

    def _digest(path: Path) -> tuple[str, int]:
        data = path.read_bytes()
        return hashlib.sha256(data).hexdigest(), len(data)

    db_sha, db_size = _digest(out_dir / "boundaries.db")
    assert (manifest["boundaries_db"]["sha256"], manifest["boundaries_db"]["size"]) == (db_sha, db_size)

    world_sha, world_size = _digest(out_dir / "countries" / "world.geojson")
    assert manifest["baseline"]["world.geojson"]["sha256"] == world_sha
    assert manifest["baseline"]["world.geojson"]["size"] == world_size

    usa_sha, usa_size = _digest(out_dir / "states" / "usa.geojson")
    assert manifest["baseline"]["usa.geojson"]["sha256"] == usa_sha
    assert manifest["baseline"]["usa.geojson"]["size"] == usa_size

    pack_sha, pack_size = _digest(out_dir / "counties" / "usa_california.geojson")
    assert manifest["packs"]["usa_california.geojson"]["sha256"] == pack_sha
    assert manifest["packs"]["usa_california.geojson"]["size"] == pack_size


def test_simplify_preserves_shape_when_tolerance_is_zero() -> None:
    # tolerance=0 skips Douglas-Peucker, but the result still round-trips through
    # shapely for the validity check (counties rely on this — see the comment
    # on _simplify), so compare geometrically rather than by raw dict equality.
    from shapely.geometry import shape

    geom: dict[str, object] = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    result = conv._simplify(geom, 0.0)
    assert shape(result).equals(shape(geom))


def test_simplify_repairs_self_intersection_from_preserve_topology(monkeypatch) -> None:
    # preserve_topology=True doesn't fully guarantee validity on complex
    # multi-ring geometries (see gsak_to_opensak.py's _simplify comment) — force
    # that failure mode with a bowtie (classic self-intersecting polygon) to
    # confirm the buffer(0) repair kicks in and always yields valid output.
    from shapely.geometry import Polygon

    bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])
    assert not bowtie.is_valid

    class _FakeShape:
        def simplify(self, tolerance: float, preserve_topology: bool) -> Polygon:
            return bowtie

    monkeypatch.setattr(conv, "_shp_shape", lambda geom: _FakeShape())

    fake_geom: dict[str, object] = {"type": "Polygon", "coordinates": [[[0, 0]]]}
    result = conv._simplify(fake_geom, 1.0)
    from shapely.geometry import shape

    assert shape(result).is_valid


def test_county_output_is_validity_repaired(tmp_path: Path) -> None:
    # Real GSAK county rings are self-intersecting for ~6% of real counties —
    # not something simplification introduces, present in the raw parsed data
    # itself. Counties are never Douglas-Peucker simplified, but must still go
    # through the same validity repair as the baseline layers (see _simplify).
    from shapely.geometry import shape

    bb_path = tmp_path / "bb.db3"
    _write_bb_db3(bb_path)
    _write_country_zip(tmp_path / "country_v1.zip", "1", "United States")
    # Bowtie ring (lat,lon lines): (0,0),(10,10),(10,0),(0,10),(0,0) in [lon,lat].
    bowtie_txt = "0,0\n10,10\n0,10\n10,0\n0,0\n"
    zip_path = tmp_path / "counties" / "usa" / "california_v3.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("1.txt", f"# GsakName=Bowtie County\n{bowtie_txt}")

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    _run(bb_path, tmp_path, out_dir)

    fc = json.loads((out_dir / "counties" / "usa_california.geojson").read_text())
    assert shape(fc["features"][0]["geometry"]).is_valid


def test_sanitize_filename_part_strips_spaces_and_accents() -> None:
    # GitHub Release assets silently rewrite spaces to dots on upload — a raw
    # GSAK state name in the output filename would permanently diverge from
    # the real asset name (found via Canada's "British Columbia", "Québec").
    assert conv._sanitize_filename_part("British Columbia") == "British_Columbia"
    assert conv._sanitize_filename_part("Québec") == "Quebec"
    assert conv._sanitize_filename_part("Newfoundland and Labrador") == "Newfoundland_and_Labrador"
    assert conv._sanitize_filename_part("Alberta") == "Alberta"


def test_county_pack_filename_is_sanitized(tmp_path: Path) -> None:
    bb_path = tmp_path / "bb.db3"
    _write_bb_db3(bb_path)
    _write_country_zip(tmp_path / "country_v1.zip", "1", "United States")
    _write_county_zip(tmp_path / "counties" / "usa" / "california_v3.zip", "1", "Alpha County")
    _write_county_zip(tmp_path / "counties" / "usa" / "texas_v5.zip", "2", "Beta County")

    # Rename the "california" pack to something with a space, mirroring a
    # real GSAK state name — bb.db3/Version rows drive the version lookup,
    # the zip filename drives which file gets opened, so both need updating.
    db = sqlite3.connect(bb_path)
    db.execute("UPDATE bb_county SET State = 'New Brunswick' WHERE State = 'california'")
    db.execute("UPDATE Version SET State = 'New Brunswick' WHERE State = 'california'")
    db.commit()
    db.close()
    (tmp_path / "counties" / "usa" / "california_v3.zip").rename(
        tmp_path / "counties" / "usa" / "New Brunswick_v3.zip"
    )

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    _run(bb_path, tmp_path, out_dir)

    packs = sorted(p.name for p in (out_dir / "counties").iterdir())
    assert packs == ["usa_New_Brunswick.geojson", "usa_texas.geojson"]

    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert "usa_New_Brunswick.geojson" in manifest["packs"]
    assert " " not in "".join(manifest["packs"].keys())


def test_state_and_county_names_are_corrected(tmp_path: Path) -> None:
    # bb.db3 has underscores for spaces in county names (#1285) and garbled
    # accents in both layers (#1507); neither may reach the output.
    bb_path = tmp_path / "bb.db3"
    _write_bb_db3(bb_path)
    db = sqlite3.connect(bb_path)
    db.execute("UPDATE bb_state SET Sname = ?", ("Ur\u00c5\u008dzg\u00c4\u0081n",))
    db.execute("UPDATE bb_county SET Cname = 'East_Sussex' WHERE File = '1'")
    db.execute("UPDATE bb_county SET Cname = ? WHERE File = '2'", ("Jun\u00c3\u00adn",))
    db.commit()
    db.close()
    _write_country_zip(tmp_path / "country_v1.zip", "1", "United States")
    _write_state_zip(tmp_path / "states" / "usa_v2.zip", "1", "x")
    _write_county_zip(tmp_path / "counties" / "usa" / "california_v3.zip", "1", "x")
    _write_county_zip(tmp_path / "counties" / "usa" / "texas_v5.zip", "2", "x")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    _run(bb_path, tmp_path, out_dir)

    out = sqlite3.connect(out_dir / "boundaries.db")
    try:
        assert out.execute("SELECT name FROM region_state").fetchall() == [("Urōzgān",)]
        assert {n for (n,) in out.execute("SELECT name FROM region_county")} == {"East Sussex", "Junín"}
    finally:
        out.close()
    packs = {"states/usa.geojson": "Urōzgān", "counties/usa_california.geojson": "East Sussex",
             "counties/usa_texas.geojson": "Junín"}
    for pack, name in packs.items():
        fc = json.loads((out_dir / pack).read_text(encoding="utf-8"))
        assert [f["properties"]["name"] for f in fc["features"]] == [name]


# ── Packs and regions whose names differ from bb.db3 (#1512) ──────────────────

def _zip(path: Path, entries: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return path


def _match(path: Path, *wanted: str) -> dict[str, str]:
    with zipfile.ZipFile(path) as zf:
        return {n: i.filename for n, i in conv._match_entries(zf, path.name, wanted).items()}


def test_find_zip_uses_the_matching_version_ver(tmp_path: Path, capsys) -> None:
    # As for Zimbabwe: the unversioned zip is older and has no version.ver.
    base = _zip(tmp_path / "zwe.zip", {"1.txt": "old"})
    assert conv._find_zip(tmp_path, "zwe", 1) == base
    v1 = _zip(tmp_path / "zwe_v1.zip", {"1.txt": "new", "version.ver": "1"})
    assert conv._find_zip(tmp_path, "zwe", 1) == v1

    # version.ver counts more than the file name.
    _zip(tmp_path / "dnk_v3.zip", {"version.ver": "2"})
    base = _zip(tmp_path / "dnk.zip", {"dnk/Version.ver": "3\r\n"})
    assert conv._find_zip(tmp_path, "dnk", 3) == base
    assert capsys.readouterr().out == ""


def test_find_zip_falls_back_to_the_file_name(tmp_path: Path, capsys) -> None:
    base = _zip(tmp_path / "nor.zip", {"1.txt": "a"})
    assert conv._find_zip(tmp_path, "nor", 8) == base
    assert "no zip for version 8 of nor" in capsys.readouterr().out
    _zip(base, {"version.ver": "7"})
    assert conv._find_zip(tmp_path, "nor", 8) == base
    assert "version 8 of nor, but its version.ver says 7" in capsys.readouterr().out

    v8 = _zip(tmp_path / "nor_v8.zip", {"1.txt": "a", "version.ver": "?"})
    assert conv._find_zip(tmp_path, "nor", 8) == v8
    v1 = _zip(tmp_path / "arm_v1.zip", {"1.txt": "a"})
    _zip(tmp_path / "arm.zip", {"1.txt": "b"})
    assert conv._find_zip(tmp_path, "arm", 1) == v1
    assert capsys.readouterr().out == ""
    assert conv._find_zip(tmp_path, "swe", 1) is None


@pytest.mark.parametrize(("wanted", "entry"), [
    ("1.txt", "all_blr/1.txt"),
    ("Aargau.txt", "Aargau.TXT"),
    ("Aleutians_East.txt", "AK Counties_500k/Aleutians East.txt"),
])
def test_entry_names_match_loosely(tmp_path: Path, capsys, wanted: str, entry: str) -> None:
    path = _zip(tmp_path / "a.zip", {entry: "a", "__MACOSX/" + entry: "junk"})
    assert _match(path, wanted) == {wanted: entry}
    assert capsys.readouterr().out == ""


def test_cp850_entry_name_is_repaired(tmp_path: Path) -> None:
    # Python can only write non-ASCII names as UTF-8, so write a placeholder of
    # the same length and patch in the CP850 bytes.
    path = _zip(tmp_path / "nor_v8.zip", {"15 M#re og Romsdal.txt": "a"})
    path.write_bytes(path.read_bytes().replace(b"M#re", "Møre".encode("cp850")))
    assert _match(path, "15 Møre og Romsdal.txt") == {
        "15 Møre og Romsdal.txt": "15 M¢re og Romsdal.txt"}


def test_exact_entry_names_win(tmp_path: Path) -> None:
    path = _zip(tmp_path / "a.zip", {"St._Louis.txt": "a", "St. Louis.txt": "b"})
    names = ("St. Louis.txt", "St._Louis.txt")
    assert _match(path, *names) == {n: n for n in names}
    # An entry that belongs to another region isn't used for a missing one.
    path = _zip(tmp_path / "b.zip", {"St._Louis.txt": "a"})
    assert _match(path, *names) == {"St._Louis.txt": "St._Louis.txt"}


def test_ambiguous_entries_are_reported(tmp_path: Path, capsys) -> None:
    path = _zip(tmp_path / "a.zip", {"x/A.txt": "same", "y/A.txt": "same",
                                     "x/B.txt": "one", "y/B.txt": "two",
                                     "c d.TXT": "c"})
    assert _match(path, "A.txt", "B.txt", "C D.txt", "C_D.txt") == {"A.txt": "x/A.txt"}
    out = capsys.readouterr().out
    assert "3 of 4 file(s) skipped" in out
    assert "B.txt, C D.txt, C_D.txt" in out


def test_detailed_folder_is_preferred(tmp_path: Path, capsys) -> None:
    fine, coarse = "AK Counties_500k/", "AK Counties_5m/"
    path = _zip(tmp_path / "Alaska_v6.zip", {
        coarse + "Anchorage.txt": "c", coarse + "Copper_River.txt": "c",
        coarse + "Valdez-Cordova.txt": "c",
        fine + "Anchorage.txt": "f", fine + "Copper River.txt": "f"})
    assert _match(path, "Anchorage.txt", "Copper_River.txt", "Valdez-Cordova.txt") == {
        "Anchorage.txt": fine + "Anchorage.txt", "Copper_River.txt": fine + "Copper River.txt"}
    out = capsys.readouterr().out
    assert "ignoring AK Counties_5m/" in out
    assert "1 of 3 file(s) not in the zip: Valdez-Cordova.txt" in out

    # Without the detailed folder, the coarse one is used.
    path = _zip(tmp_path / "b.zip", {coarse + "Anchorage.txt": "c"})
    assert _match(path, "Anchorage.txt") == {"Anchorage.txt": coarse + "Anchorage.txt"}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "latin-1", "utf-16", "utf-16-be"])
def test_polygon_file_encodings(tmp_path: Path, capsys, encoding: str) -> None:
    raw = f"# GsakName=Kédah\n{_SQUARE}".encode(encoding)
    if encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    path = tmp_path / "mys_v1.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Kedah.txt", raw)
    with zipfile.ZipFile(path) as zf:
        polygons = conv._read_polygons(zf, "states/mys_v1.zip", zf.getinfo("Kedah.txt"))
    assert polygons == conv._parse_gsak_txt(_SQUARE)
    assert capsys.readouterr().out == ""


def test_file_without_positions_is_reported(tmp_path: Path, capsys) -> None:
    path = _zip(tmp_path / "a.zip", {"1.txt": "# GsakName=Empty\n"})
    with zipfile.ZipFile(path) as zf:
        assert conv._read_polygons(zf, "states/a.zip", zf.getinfo("1.txt")) == []
    assert capsys.readouterr().out == "  ! states/a.zip: no positions found in 1.txt\n"


def test_missing_and_duplicate_regions(tmp_path: Path, capsys) -> None:
    bb_path = tmp_path / "bb.db3"
    _write_bb_db3(bb_path)
    db = sqlite3.connect(bb_path)
    box = "2.0, 1.0, 2.0, 1.0"
    db.execute(f"INSERT INTO bb_country VALUES ('Lost.txt', 'Lost Country', {box})")
    for _ in range(2):  # as for Jamaica
        db.execute(f"INSERT INTO bb_state VALUES ('jam', 'Kingston', {box}, 'Kingston')")
    db.execute(f"INSERT INTO bb_state VALUES ('arm', 'Yerevan', {box}, 'Yerevan')")
    db.execute(f"INSERT INTO bb_state VALUES ('arm', 'Guria', {box}, 'Guria')")
    db.commit()
    db.close()
    _write_country_zip(tmp_path / "country_v1.zip", "1", "United States")
    _write_state_zip(tmp_path / "states" / "jam_v1.zip", "Kingston", "x")
    _write_state_zip(tmp_path / "states" / "arm_v1.zip", "Yerevan", "x")
    _write_county_zip(tmp_path / "counties" / "usa" / "california_v3.zip", "1", "x")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    _run(bb_path, tmp_path, out_dir)

    out = sqlite3.connect(out_dir / "boundaries.db")
    try:
        rows = out.execute("SELECT name, pack, feature_index FROM region_state ORDER BY name")
        assert rows.fetchall() == [("Kingston", "jam.geojson", 0), ("Yerevan", "arm.geojson", 0)]
        assert out.execute("SELECT COUNT(*) FROM rtree_state").fetchone() == (2,)
    finally:
        out.close()
    fc = json.loads((out_dir / "states" / "jam.geojson").read_text(encoding="utf-8"))
    assert len(fc["features"]) == 1

    warnings = [line for line in capsys.readouterr().out.splitlines() if "!" in line]
    assert warnings == [
        "  ! country_v1.zip: 1 of 2 file(s) not in the zip: Lost.txt",
        "  ! states/arm_v1.zip: 1 of 2 file(s) not in the zip: Guria.txt",
        "  ! states/usa: no zip found for version 2",
        "  ! counties/usa/texas: no zip found for version 5",
    ]


def _run(bb_path: Path, gsak_dir: Path, out_dir: Path) -> None:
    import sys

    argv = sys.argv
    sys.argv = [
        "gsak_to_opensak.py",
        "--bb-path", str(bb_path),
        "--gsak-dir", str(gsak_dir),
        "--out-dir", str(out_dir),
    ]
    try:
        conv.main()
    finally:
        sys.argv = argv
