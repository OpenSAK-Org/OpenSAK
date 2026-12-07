# tests/unit-tests/test_copy_log_ids_1418.py
#
# #1418 (ianwok): Move/Copy Caches cleared logs.log_id on every copied log,
# so the copy had blank log ids (seen with the sql_report macro) and the next
# import into the target added every log a second time. A log now keeps its
# id; only an id another cache in the target already uses is cleared.

import pytest

from opensak.db.database import get_session, init_db
from opensak.db.models import Cache, Log
from opensak.db.transfer import transfer_caches

from tests.data import build_gpx, cache_wpt, write_gpx


def _add_cache(gc_code: str, log_ids: list) -> None:
    with get_session() as s:
        cache = Cache(gc_code=gc_code, name=gc_code, cache_type="Traditional Cache",
                      latitude=55.0, longitude=12.0)
        s.add(cache)
        s.flush()
        for lid in log_ids:
            s.add(Log(cache_id=cache.id, log_id=lid, log_type="Found it", finder="F"))


def _log_ids(db_path, gc_code: str) -> list:
    init_db(db_path=db_path)
    with get_session() as s:
        return sorted(
            (lid for (lid,) in s.query(Log.log_id).join(Cache).filter(Cache.gc_code == gc_code)),
            key=lambda v: (v is None, v or ""),
        )


@pytest.fixture
def dbs(tmp_path):
    source, target = tmp_path / "source.db", tmp_path / "target.db"
    init_db(db_path=target)
    init_db(db_path=source)
    return source, target


class TestLogIdsKept:
    @pytest.mark.parametrize("copy_only", [True, False])
    def test_copy_and_move_keep_log_ids(self, dbs, copy_only):
        source, target = dbs
        _add_cache("GC2P56Y", ["GC2P56Y_1391937708", "GC2P56Y_1391937709"])

        assert transfer_caches(["GC2P56Y"], source, target, copy_only=copy_only) == 1
        assert _log_ids(target, "GC2P56Y") == ["GC2P56Y_1391937708", "GC2P56Y_1391937709"]

    def test_replacing_a_cache_reuses_its_own_ids(self, dbs):
        """The target's copy of the same cache has the same log ids; it is
        deleted first, so they are free again — no UNIQUE error."""
        source, target = dbs
        _add_cache("GC100", ["GC100_1", "GC100_2"])
        init_db(db_path=target)
        _add_cache("GC100", ["GC100_1"])

        assert transfer_caches(["GC100"], source, target, copy_only=True) == 1
        assert _log_ids(target, "GC100") == ["GC100_1", "GC100_2"]

    def test_id_used_by_another_cache_is_cleared(self, dbs):
        """A dummy id such as "-2" on another cache in the target: only that
        log loses its id; the copy still succeeds and the rest keep theirs."""
        source, target = dbs
        _add_cache("GC200", ["-2", "5005"])
        init_db(db_path=target)
        _add_cache("GC999", ["-2"])

        assert transfer_caches(["GC200"], source, target, copy_only=True) == 1
        assert _log_ids(target, "GC200") == ["5005", None]
        assert _log_ids(target, "GC999") == ["-2"]

    def test_many_logs_on_one_cache(self, dbs):
        """More ids than one IN (...) slice holds."""
        source, target = dbs
        ids = [f"GC300_{i}" for i in range(1200)]
        _add_cache("GC300", ids)

        assert transfer_caches(["GC300"], source, target, copy_only=True) == 1
        assert _log_ids(target, "GC300") == sorted(ids)


class TestReimportAfterCopy:
    def test_reimport_into_the_copy_does_not_duplicate_logs(self, tmp_path, dbs):
        from opensak.importer import import_gpx

        source, target = dbs
        gpx = write_gpx(tmp_path, "pq.gpx", build_gpx(
            cache_wpt("GC400", gs_id=400, logs=[
                {"id": 1001, "text": "first"},
                {"id": 1002, "text": "second"},
            ]),
        ))
        init_db(db_path=source)
        import_gpx(gpx)

        assert transfer_caches(["GC400"], source, target, copy_only=True) == 1

        init_db(db_path=target)
        import_gpx(gpx)
        assert _log_ids(target, "GC400") == ["1001", "1002"]
