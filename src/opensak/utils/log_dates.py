"""
src/opensak/utils/log_dates.py — the calendar date a geocaching log was
written for (issue #875).

A log on geocaching.com has a date the logger picked, but GPX files (and the
API) carry it as a UTC timestamp. Taking the UTC calendar date puts an
evening find in the Americas on the next day. How the timestamp relates to
the chosen date has changed over the years (from lignumaqua, GSAK forum
topic 37364):

* before 2008, every log was stamped 07:00 Pacific;
* 2008 – May 2017, every log was stamped 19:00 Pacific;
* since May 2017, app logs carry the real time of logging, while website
  logs still get a fixed time;
* since Sep 2026, found logs of users who opted out of data sharing are
  always 12:00 UTC.

The fixed times are not always written the same way: PQs and databases
also show 19:00 and 20:00 UTC (noon Pacific) and midnight for files that
only carry a date (GSAK's export writes such dates as T00:00:00Z, and so
does a find marked by hand in OpenSAK). So:

* A timestamp on one of these known fixed times — 07:00, 12:00 or 19:00
  Pacific, or 12:00 UTC — is taken as a fixed time, not a real one, and
  its calendar date is used. The one fixed time whose UTC date is not the
  chosen date is 19:00 Pacific (02:00 or 03:00 UTC the next day); that one
  is read in Pacific time.
* Any other whole hour is a real time (issue #1416). Pocket Queries store
  log times to the minute, so about one real log in sixty lands on a whole
  hour; reading those as fixed times put evening finds in the Americas on
  the next day (02:00 UTC in February is 18:00 PST, not a fixed time).
* Midnight UTC is the exception (issue #1416): geocaching.com itself
  never uses it as a fixed time, so in a file straight from geocaching.com
  (a Pocket Query) it is a real time — 00:00 UTC is still the previous
  evening in the Americas. The caller says which kind of file it has
  (``midnight_is_date``); where that is unknown, midnight stays a date.
* Any other timestamp is a real time. For the user's own logs it is
  converted to the local time zone of this computer, the best guess for
  where they were when they logged. For other finders' logs there is no
  better guess than UTC.

Like GSAK, this is an educated guess, not a certainty: a log written while
travelling, or days after the find, can still come out a day off. The
stored log rows keep the original timestamp; the guess is made when
found_date / dnf_date are derived and when log dates are shown.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Optional


def _nth_sunday(year: int, month: int, n: int) -> date:
    """The *n*-th Sunday of *month* (n = -1 for the last one)."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    next_month = date(year + month // 12, month % 12 + 1, 1)
    last = next_month - timedelta(days=1)
    return last - timedelta(days=(last.weekday() + 1) % 7)


def _pacific(value: datetime) -> datetime:
    """An aware UTC *value* as naive US Pacific wall time, DST included.

    The US rules are written out here rather than taken from zoneinfo,
    which needs the tzdata package on Windows."""
    year = value.year
    if year >= 2007:
        start, end = _nth_sunday(year, 3, 2), _nth_sunday(year, 11, 1)
    else:
        start, end = _nth_sunday(year, 4, 1), _nth_sunday(year, 10, -1)
    # DST runs from 02:00 PST (10:00 UTC) to 02:00 PDT (09:00 UTC).
    dst_start = datetime.combine(start, time(10), timezone.utc)
    dst_end = datetime.combine(end, time(9), timezone.utc)
    offset = -7 if dst_start <= value < dst_end else -8
    return (value + timedelta(hours=offset)).replace(tzinfo=None)


def _as_aware_utc(value: datetime) -> datetime:
    """Stored log dates are UTC; SQLite gives them back naive."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _on_the_hour(value: datetime) -> bool:
    return value.minute == 0 and value.second == 0 and value.microsecond == 0


# Pacific wall-clock hours geocaching.com has stamped logs with: 07:00
# before 2008, 19:00 from 2008, and noon (written as 19:00 / 20:00 UTC).
_PACIFIC_FIXED_HOURS = (7, 12, 19)


def is_fixed_time(value: datetime, *, midnight_is_date: bool = True) -> bool:
    """True when *value* (naive = UTC) is one of the known fixed times
    geocaching.com gives logs that carry no real time of logging: 07:00,
    12:00 or 19:00 Pacific, or 12:00 UTC — and 00:00 UTC, the bare date of
    a GSAK export or a find marked by hand, unless *midnight_is_date* is
    False. Any other whole hour is a real time (#1416)."""
    utc = _as_aware_utc(value)
    if not _on_the_hour(utc):
        return False
    if utc.hour == 0:
        return midnight_is_date
    if utc.hour == 12:
        return True
    return _pacific(utc).hour in _PACIFIC_FIXED_HOURS


def is_utc_midnight(value: datetime) -> bool:
    """True when *value* (naive = UTC) is exactly 00:00:00 UTC."""
    utc = _as_aware_utc(value)
    return _on_the_hour(utc) and utc.hour == 0


def log_calendar_date(value: Optional[datetime], *, own: bool,
                      local_tz: Optional[tzinfo] = None,
                      midnight_is_date: bool = True) -> Optional[date]:
    """The date a log with timestamp *value* was most likely written for.

    *own* is True for the current user's own logs, which are read in this
    computer's local time zone (*local_tz*, for tests). Naive *value* is
    taken as UTC. *midnight_is_date* is False when the timestamp comes from
    a file straight from geocaching.com, where 00:00:00 UTC is a real time
    rather than a bare date (#1416)."""
    if value is None:
        return None
    utc = _as_aware_utc(value)
    if is_fixed_time(utc, midnight_is_date=midnight_is_date):
        pacific = _pacific(utc)
        if pacific.hour == 19:
            return pacific.date()
        return utc.date()
    if own:
        try:
            return utc.astimezone(local_tz).date()
        except (OverflowError, ValueError, OSError):
            return utc.date()
    return utc.date()


def log_calendar_midnight(value: Optional[datetime], *, own: bool,
                          local_tz: Optional[tzinfo] = None,
                          midnight_is_date: bool = True) -> Optional[datetime]:
    """log_calendar_date() as a naive midnight datetime — the form found and
    DNF dates are stored in (as the Mark as found dialog and the GSAK
    importer already store them)."""
    d = log_calendar_date(value, own=own, local_tz=local_tz,
                          midnight_is_date=midnight_is_date)
    return datetime.combine(d, time()) if d is not None else None


def shown_log_date(value: Optional[datetime], *, own: bool,
                   stored_day: Optional[date] = None,
                   local_tz: Optional[tzinfo] = None) -> Optional[date]:
    """The date to show for a stored log (issue #1416).

    A stored log no longer says which kind of file it came from, so an own
    log at 00:00:00 UTC is ambiguous: a bare date, or a real time from a
    Pocket Query. *stored_day* is the cache's found or DNF date derived at
    import, when it knew; if it matches the real-time reading, that reading
    is shown, so the log list agrees with the found / DNF date columns."""
    day = log_calendar_date(value, own=own, local_tz=local_tz)
    if (value is not None and own and stored_day is not None
            and is_utc_midnight(value) and stored_day != day):
        as_time = log_calendar_date(value, own=True, local_tz=local_tz,
                                    midnight_is_date=False)
        if as_time == stored_day:
            return as_time
    return day


def is_own_log(finder_id: object, finder: Optional[str],
               gc_finder_id: Optional[str], gc_username: Optional[str]) -> bool:
    """True when a log with *finder_id* / *finder* is the current user's,
    matched the same way as found_date and count_own_found_logs()."""
    from opensak.utils.utils import normalize_geocacher_name

    gc_finder_id = (gc_finder_id or "").strip()
    if gc_finder_id and str(finder_id or "").strip() == gc_finder_id:
        return True
    username = normalize_geocacher_name(gc_username)
    return bool(username) and normalize_geocacher_name(finder) == username
