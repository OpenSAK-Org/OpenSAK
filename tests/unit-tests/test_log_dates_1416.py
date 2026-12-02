# tests/unit-tests/test_log_dates_1416.py — issue #1416.
#
# C3GPS' find of GC674Q4 (Arizona) on Feb 8 2020 is stamped
# 2020-02-09T00:00:00Z in his My Finds Pocket Query. #875 read a timestamp of
# exactly midnight UTC as a bare date, so it came out as Feb 9. That is right
# for files that only carry a date (GSAK's export writes such dates as
# T00:00:00Z, and so does a find marked by hand in OpenSAK), but
# geocaching.com never uses midnight UTC as a fixed time: in a Pocket Query
# it is a real time — 5 PM on Feb 8 in Arizona.

import functools
import textwrap
from datetime import date, datetime, timedelta, timezone

import pytest

import opensak.importer as importer_mod
from opensak.db.database import get_session, init_db
from opensak.db.models import Cache, Log
from opensak.importer import import_gpx
from opensak.utils.log_dates import (
    is_utc_midnight, log_calendar_date, log_calendar_midnight, shown_log_date,
)
from tests.data import write_gpx

UTC = timezone.utc
US_MOUNTAIN = timezone(timedelta(hours=-7))   # Arizona, no DST
US_CENTRAL = timezone(timedelta(hours=-6))    # CST, St. Louis in February
DENMARK = timezone(timedelta(hours=1))        # CET
NZ = timezone(timedelta(hours=13))            # NZDT

GC674Q4 = datetime(2020, 2, 9, 0, 0, 0, tzinfo=UTC)


# ── is_utc_midnight ──────────────────────────────────────────────────────────

def test_is_utc_midnight():
    assert is_utc_midnight(GC674Q4)
    assert is_utc_midnight(datetime(2020, 2, 9))              # naive = UTC
    assert not is_utc_midnight(datetime(2020, 2, 9, 0, 0, 1, tzinfo=UTC))
    assert not is_utc_midnight(datetime(2020, 2, 9, 19, 0, tzinfo=UTC))
    # Midnight in another zone is not midnight UTC.
    assert not is_utc_midnight(datetime(2020, 2, 9, 0, 0, tzinfo=DENMARK))


# ── log_calendar_date(midnight_is_date=...) ──────────────────────────────────

class TestMidnightInAPocketQuery:
    @pytest.mark.parametrize("tz", [US_MOUNTAIN, US_CENTRAL])
    def test_own_find_in_the_americas_is_the_previous_evening(self, tz):
        assert log_calendar_date(GC674Q4, own=True, local_tz=tz,
                                 midnight_is_date=False) == date(2020, 2, 8)

    @pytest.mark.parametrize("tz", [DENMARK, NZ])
    def test_own_find_east_of_greenwich_keeps_the_date(self, tz):
        assert log_calendar_date(GC674Q4, own=True, local_tz=tz,
                                 midnight_is_date=False) == date(2020, 2, 9)

    def test_other_finders_stay_utc(self):
        assert log_calendar_date(GC674Q4, own=False, local_tz=US_MOUNTAIN,
                                 midnight_is_date=False) == date(2020, 2, 9)


class TestMidnightAsADate:
    @pytest.mark.parametrize("tz", [US_MOUNTAIN, DENMARK, NZ])
    def test_default_is_still_a_bare_date(self, tz):
        # GSAK exports and OpenSAK's own Mark as found: unchanged from #875.
        assert log_calendar_date(GC674Q4, own=True, local_tz=tz) == date(2020, 2, 9)
        assert log_calendar_date(GC674Q4, own=True, local_tz=tz,
                                 midnight_is_date=True) == date(2020, 2, 9)


@pytest.mark.parametrize("stamp, expected", [
    (datetime(2012, 8, 9, 2, 0, tzinfo=UTC), date(2012, 8, 8)),    # 19:00 PDT
    (datetime(2026, 8, 8, 19, 0, tzinfo=UTC), date(2026, 8, 8)),   # noon PDT
    (datetime(2026, 8, 8, 12, 0, tzinfo=UTC), date(2026, 8, 8)),   # opted out
    (datetime(2006, 6, 1, 14, 0, tzinfo=UTC), date(2006, 6, 1)),   # 07:00 PDT
])
@pytest.mark.parametrize("tz", [US_MOUNTAIN, DENMARK, NZ])
def test_other_fixed_times_are_untouched_by_the_flag(stamp, expected, tz):
    assert log_calendar_date(stamp, own=True, local_tz=tz,
                             midnight_is_date=False) == expected


def test_midnight_form_passes_the_flag_on():
    assert log_calendar_midnight(GC674Q4, own=True, local_tz=US_MOUNTAIN,
                                 midnight_is_date=False) == datetime(2020, 2, 8)
    assert log_calendar_midnight(GC674Q4, own=True,
                                 local_tz=US_MOUNTAIN) == datetime(2020, 2, 9)


# ── shown_log_date (the log list in the detail panel) ────────────────────────

class TestShownLogDate:
    def test_follows_a_found_date_derived_from_a_pocket_query(self):
        assert shown_log_date(GC674Q4, own=True, stored_day=date(2020, 2, 8),
                              local_tz=US_MOUNTAIN) == date(2020, 2, 8)

    def test_keeps_the_bare_date_when_the_found_date_agrees(self):
        # A find marked by hand on Feb 9 in OpenSAK, or from a GSAK export.
        assert shown_log_date(GC674Q4, own=True, stored_day=date(2020, 2, 9),
                              local_tz=US_MOUNTAIN) == date(2020, 2, 9)

    def test_an_unrelated_found_date_changes_nothing(self):
        # A found date set by hand to some other day is no reason to read the
        # log differently.
        assert shown_log_date(GC674Q4, own=True, stored_day=date(2020, 3, 1),
                              local_tz=US_MOUNTAIN) == date(2020, 2, 9)

    def test_no_found_date(self):
        assert shown_log_date(GC674Q4, own=True, stored_day=None,
                              local_tz=US_MOUNTAIN) == date(2020, 2, 9)

    def test_someone_elses_log_is_never_moved(self):
        assert shown_log_date(GC674Q4, own=False, stored_day=date(2020, 2, 8),
                              local_tz=US_MOUNTAIN) == date(2020, 2, 9)

    def test_only_midnight_is_affected(self):
        stamp = datetime(2020, 2, 9, 2, 0, tzinfo=UTC)   # 18:00 PST, not 19
        assert shown_log_date(stamp, own=True, stored_day=date(2020, 2, 8),
                              local_tz=US_MOUNTAIN) == date(2020, 2, 9)

    def test_none(self):
        assert shown_log_date(None, own=True, stored_day=date(2020, 2, 8)) is None


# ── import ───────────────────────────────────────────────────────────────────

_GPX = textwrap.dedent("""\
    <?xml version="1.0" encoding="utf-8"?>
    <gpx version="1.0" creator="{creator}"
     xmlns="http://www.topografix.com/GPX/1/0">
     <wpt lat="32.6" lon="-113.6">
      <time>2015-11-19T00:00:00</time>
      <name>GC674Q4</name>
      <urlname>Power trail cache</urlname>
      <sym>Geocache Found</sym>
      <type>Geocache|Traditional Cache</type>
      <groundspeak:cache id="1416" available="True" archived="False"
       xmlns:groundspeak="http://www.groundspeak.com/cache/1/0/1">
       <groundspeak:name>Power trail cache</groundspeak:name>
       <groundspeak:placed_by>Owner</groundspeak:placed_by>
       <groundspeak:owner id="1">Owner</groundspeak:owner>
       <groundspeak:type>Traditional Cache</groundspeak:type>
       <groundspeak:container>Small</groundspeak:container>
       <groundspeak:difficulty>1.5</groundspeak:difficulty>
       <groundspeak:terrain>2.5</groundspeak:terrain>
       <groundspeak:logs>
        <groundspeak:log id="2">
          <groundspeak:date>2020-02-09T00:00:00Z</groundspeak:date>
          <groundspeak:type>Found it</groundspeak:type>
          <groundspeak:finder id="1768915">AB Green</groundspeak:finder>
          <groundspeak:text encoded="False">TFTC</groundspeak:text>
        </groundspeak:log>
        <groundspeak:log id="1">
          <groundspeak:date>2020-01-05T00:00:00Z</groundspeak:date>
          <groundspeak:type>Didn't find it</groundspeak:type>
          <groundspeak:finder id="1768915">AB Green</groundspeak:finder>
          <groundspeak:text encoded="False">No luck</groundspeak:text>
        </groundspeak:log>
       </groundspeak:logs>
      </groundspeak:cache>
     </wpt>
    </gpx>
    """)


@pytest.fixture()
def account():
    from opensak.gui.settings import get_settings
    get_settings().gc_username = "AB Green"
    get_settings().gc_finder_id = "1768915"


@pytest.fixture()
def in_arizona(monkeypatch):
    monkeypatch.setattr(
        importer_mod, "log_calendar_midnight",
        functools.partial(log_calendar_midnight, local_tz=US_MOUNTAIN))


def _import(tmp_path, creator: str):
    init_db(db_path=tmp_path / "finds.db")
    write_gpx(tmp_path, "finds.gpx", _GPX.format(creator=creator))
    with get_session() as s:
        import_gpx(tmp_path / "finds.gpx", s)
    with get_session() as s:
        cache = s.query(Cache).filter_by(gc_code="GC674Q4").one()
        return cache.found_date, cache.dnf_date


@pytest.mark.parametrize("creator", ["Groundspeak Pocket Query", "Groundspeak, Inc."])
def test_pocket_query_midnight_is_the_previous_evening(tmp_path, account, in_arizona, creator):
    found_date, dnf_date = _import(tmp_path, creator)
    assert found_date == datetime(2020, 2, 8)
    assert dnf_date == datetime(2020, 1, 4)


@pytest.mark.parametrize("creator", ["GSAK", "OpenSAK", "lab2gpx", ""])
def test_other_files_keep_midnight_as_a_date(tmp_path, account, in_arizona, creator):
    found_date, dnf_date = _import(tmp_path, creator)
    assert found_date == datetime(2020, 2, 9)
    assert dnf_date == datetime(2020, 1, 5)


def test_log_row_keeps_the_original_timestamp(tmp_path, account, in_arizona):
    _import(tmp_path, "Groundspeak Pocket Query")
    with get_session() as s:
        log = s.query(Log).filter_by(log_type="Found it").one()
        assert log.log_date.replace(tzinfo=None) == datetime(2020, 2, 9, 0, 0, 0)
