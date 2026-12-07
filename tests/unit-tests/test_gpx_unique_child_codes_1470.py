# tests/unit-tests/test_gpx_unique_child_codes_1470.py — #1470: child
# waypoints of one cache that share a prefix got the same <name> in the GPX
# export. GSAK, for one, stores a cache's stages as STAGE1, STAGE2, … all
# with prefix ST; each was written as ST + the GC code's suffix.

import xml.etree.ElementTree as ET
from types import SimpleNamespace

from opensak.db.database import get_session, init_db, reload_caches_full
from opensak.db.models import Cache, Waypoint
from opensak.export.file_export import write_export_file
from opensak.gps.garmin import _child_codes, generate_gpx
from opensak.importer import import_gpx

GPX = "{http://www.topografix.com/GPX/1/0}"
GC_CODE = "GCZZZZ9"
SUFFIX = "ZZZZ9"


def _child(prefix="ST", wp_code=None, name="Stage") -> SimpleNamespace:
    return SimpleNamespace(
        prefix=prefix, wp_code=wp_code, wp_type="Virtual Stage", name=name,
        description=None, comment=None, latitude=47.1, longitude=8.5, url=None,
        wp_date=None,
    )


def _cache(waypoints) -> SimpleNamespace:
    return SimpleNamespace(
        id=1, gc_code=GC_CODE, gc_cache_id=1, name="Test cache",
        cache_type="Multi-cache", latitude=47.0, longitude=8.0,
        difficulty=2.0, terrain=2.0, placed_by="Owner", owner_name="Owner",
        owner_id=1, available=True, archived=False, country="Nowhere",
        state="Nowhere", encoded_hints=None, hidden_date=None, logs=[],
        user_note=None, container="Small", short_description=None,
        short_desc_html=False, long_description="Text", long_desc_html=False,
        attributes=[], waypoints=waypoints, trackables=[], found=False,
        elevation=None,
    )


def _child_names(gpx: str) -> list[str]:
    root = ET.fromstring(gpx.split("\n", 1)[1])
    return [w.findtext(f"{GPX}name") or "" for w in root.findall(f"{GPX}wpt")][1:]


def test_gsak_stages_sharing_a_prefix_get_unique_codes():
    # The original bug: six GSAK stages (codes STAGE1 … STAGE6, prefix ST)
    # were all exported as ST + suffix.
    stages = [_child(wp_code=f"STAGE{n}") for n in range(1, 7)]
    names = _child_names(generate_gpx([_cache(stages)]))
    assert names == [f"ST{SUFFIX}"] + [f"ST{n}{SUFFIX}" for n in range(2, 7)]


def test_children_without_own_code_sharing_a_prefix_get_unique_codes():
    # GPX-imported and user-made children have no wp_code.
    assert _child_codes([_child(prefix="RP") for _ in range(3)], GC_CODE) == [
        f"RP{SUFFIX}", f"RP2{SUFFIX}", f"RP3{SUFFIX}"]


def test_codes_still_attach_to_their_cache():
    # Every code keeps the cache's suffix and the waypoint's prefix.
    codes = _child_codes([_child() for _ in range(12)], GC_CODE)
    assert len(set(codes)) == 12
    assert all(c.startswith("ST") and c.endswith(SUFFIX) for c in codes)


def test_distinct_prefixes_are_unchanged():
    children = [_child(prefix="PK"), _child(prefix="S1"), _child(prefix="FN")]
    assert _child_codes(children, GC_CODE) == [
        f"PK{SUFFIX}", f"S1{SUFFIX}", f"FN{SUFFIX}"]


def test_a_waypoints_own_code_wins_over_a_rebuilt_one():
    # The second child carries ST + suffix as its own code; the first one,
    # rebuilt to the same code, gets the number instead.
    children = [_child(), _child(wp_code=f"ST{SUFFIX}")]
    assert _child_codes(children, GC_CODE) == [f"ST2{SUFFIX}", f"ST{SUFFIX}"]


def test_numbering_skips_codes_already_taken():
    children = [_child(), _child(), _child(wp_code=f"ST2{SUFFIX}")]
    assert _child_codes(children, GC_CODE) == [
        f"ST{SUFFIX}", f"ST3{SUFFIX}", f"ST2{SUFFIX}"]


def test_codes_compare_case_insensitively():
    children = [_child(prefix="st"), _child(prefix="ST")]
    assert _child_codes(children, GC_CODE) == [f"st{SUFFIX}", f"ST2{SUFFIX}"]


def test_cache_without_gc_code():
    assert _child_codes([_child(), _child()], None) == ["ST", "ST2"]


def test_round_trip_keeps_every_stage(tmp_path):
    # Exported and imported again, each stage arrives as its own waypoint.
    init_db(db_path=tmp_path / "src.db")
    with get_session() as s:
        cache = Cache(gc_code=GC_CODE, name="Test cache", cache_type="Multi-cache",
                      latitude=47.0, longitude=8.0, difficulty=2.0, terrain=2.0,
                      placed_by="Owner", container="Small")
        for n in range(1, 5):
            cache.waypoints.append(Waypoint(
                prefix="ST", wp_code=f"STAGE{n}", wp_type="Virtual Stage",
                name=f"Stage {n}", latitude=47.0 + n / 100, longitude=8.0))
        s.add(cache)
        s.commit()
        caches = s.query(Cache).all()
        s.expunge_all()

    out = tmp_path / "out.gpx"
    write_export_file(caches, out, "gpx")
    assert _child_names(out.read_text(encoding="utf-8")) == [
        f"ST{SUFFIX}", f"ST2{SUFFIX}", f"ST3{SUFFIX}", f"ST4{SUFFIX}"]

    init_db(db_path=tmp_path / "dst.db")
    with get_session() as s:
        import_gpx(out, s)
    with get_session() as s:
        imported = reload_caches_full(s.query(Cache).all())
    assert sorted(w.name for w in imported[0].waypoints) == [
        f"Stage {n}" for n in range(1, 5)]
