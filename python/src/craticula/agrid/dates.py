from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .filter_node import zone_shaped
from .values import malformed

#: SEM-4: dates and zones, resolved without the host's time zone or locale. Civil dates are plain calendar dates; an IANA zone is
#: applied through `zoneinfo` only to find the local date of an instant and the offset of a local wall-clock time.
#: tzdata files that load as zones but name whatever zone the server happens to be configured with.
_NON_ZONES = frozenset({"localtime", "factory", "posixrules"})
_DAY = timedelta(days=1)
_WIRE_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?: (\d{2}):(\d{2}):(\d{2}))?", re.ASCII)
_INSTANT = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})", re.ASCII)

PRESET_NAMES = (
    "today", "yesterday", "tomorrow", "thisWeek", "lastWeek", "nextWeek", "thisMonth", "lastMonth", "nextMonth", "thisQuarter", "lastQuarter",
    "nextQuarter", "thisYear", "lastYear", "nextYear", "yearToDate", "last7Days", "last30Days", "last90Days", "last6Months", "last12Months", "last24Months",
)


def resolve_zone(zone_id: str) -> str:
    """The zone id if it names an IANA zone this host can resolve; otherwise a malformed-request refusal. Never falls back to a default."""
    if not zone_shaped(zone_id) or zone_id.lower() in _NON_ZONES:
        raise malformed(f"'requestContext.zone' must be an IANA time zone id such as 'UTC' or 'Europe/Paris', got '{zone_id[:64]}'.")
    try:
        ZoneInfo(zone_id)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise malformed(
            f"'requestContext.zone' names a time zone id this host cannot resolve: '{zone_id[:64]}' (expected an IANA id such as 'UTC' or 'Europe/Paris'). "
            "A host without a time-zone database needs one installed (on Windows, the `tzdata` package)."
        ) from error
    return zone_id


def valid_calendar(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def parse_wire_date(raw: str) -> tuple[str, str | None] | None:
    """AG Grid's wire date: `YYYY-MM-DD` with an optional ` hh:mm:ss`. Returns (date text, time text or None), or None."""
    match = _WIRE_DATE.fullmatch(raw)
    if match is None:
        return None
    year, month, day, hour, minute, second = match.groups()
    if not valid_calendar(int(year), int(month), int(day)):
        return None
    if hour is None:
        return f"{year}-{month}-{day}", None
    if int(hour) > 23 or int(minute) > 59 or int(second) > 59:
        return None
    return f"{year}-{month}-{day}", f"{hour}:{minute}:{second}"


@dataclass(frozen=True)
class IsoInstant:
    year: int
    month: int
    day: int
    hour: int
    minute: int
    second: int
    #: The fraction digits as written, without the point (empty when there is none).
    fraction: str
    #: The offset from UTC in minutes.
    offset_minutes: int


def parse_iso_instant(raw: str) -> IsoInstant | None:
    """An ISO-8601 instant with a date, a time and Z or an offset, or None.

    Month 13, `T24:00`, a 60th second and an offset beyond 14 hours are not instants, and neither is an instant outside years 1 to 9999.
    """
    match = _INSTANT.fullmatch(raw)
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    fraction = match.group(7) or ""
    zone = match.group(8)
    if not valid_calendar(year, month, day) or hour > 23 or minute > 59 or second > 59:
        return None
    offset_minutes = 0
    if zone != "Z":
        offset_hours, offset_part = int(zone[1:3]), int(zone[4:6])
        if offset_hours > 14 or offset_part > 59 or (offset_hours == 14 and offset_part != 0):
            return None
        offset_minutes = (-1 if zone.startswith("-") else 1) * (offset_hours * 60 + offset_part)
    try:
        datetime(year, month, day, hour, minute, second) - timedelta(minutes=offset_minutes)
    except OverflowError:
        return None
    return IsoInstant(year, month, day, hour, minute, second, fraction, offset_minutes)


def is_iso_instant(raw: str) -> bool:
    return parse_iso_instant(raw) is not None


def _offset_seconds(zone: str, instant: datetime) -> int:
    """The zone's UTC offset at a naive UTC instant, in seconds."""
    offset = instant.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).utcoffset()
    return 0 if offset is None else int(offset.total_seconds())


def _probe(zone: str, wall: datetime, shift: timedelta) -> int:
    """The zone's offset at `wall + shift`; at the ends of the calendar, where the shifted time does not exist, the offset at `wall` itself."""
    try:
        return _offset_seconds(zone, wall + shift)
    except OverflowError:
        return _offset_seconds(zone, wall)


def local_date_time_to_instant(wall_clock: str, zone: str) -> str:
    """A local wall-clock time (`YYYY-MM-DD HH:mm:ss`) in a zone as a UTC instant (`...Z`).

    An ambiguous time takes the later offset; a time that does not exist takes the standard offset.
    """
    parsed = parse_wire_date(wall_clock)
    if parsed is None or parsed[1] is None:
        raise malformed(f"'{wall_clock[:64]}' is not a date and time.")
    year, month, day = (int(part) for part in parsed[0].split("-"))
    hour, minute, second = (int(part) for part in parsed[1].split(":"))
    wall = datetime(year, month, day, hour, minute, second)
    try:
        candidates = {_probe(zone, wall, -_DAY), _probe(zone, wall, _DAY)}
        valid = [offset for offset in candidates if _probe(zone, wall, timedelta(seconds=-offset)) == offset]
        chosen = max(valid) if valid else min(candidates)
        instant = wall - timedelta(seconds=chosen)
    except OverflowError as error:
        raise malformed(f"'{wall_clock[:64]}' is outside the range of dates this parser supports (years 1 to 9999).") from error
    return f"{instant.year:04d}-{instant.month:02d}-{instant.day:02d}T{instant.hour:02d}:{instant.minute:02d}:{instant.second:02d}Z"


def _add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year = day.year + index // 12
    month = index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _local_today(zone: str, now: datetime) -> date:
    return now.astimezone(ZoneInfo(zone)).date()


def _text(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}-{day.day:02d}"


def resolve_preset(name: str, now: datetime, zone: str, first_day_of_week: int = 1) -> tuple[str, str] | None:
    """The half-open civil range `[from, to)` a preset names, in the zone's calendar; None when `name` is not a preset."""
    if name not in PRESET_NAMES:
        return None
    today = _local_today(zone, now)
    tomorrow = today + _DAY
    weekday = (today.weekday() + 1) % 7  # 0 = Sunday, as `first_day_of_week`
    week = today - timedelta(days=(weekday - first_day_of_week + 7) % 7)
    month = date(today.year, today.month, 1)
    quarter = date(today.year, (today.month - 1) // 3 * 3 + 1, 1)
    year = date(today.year, 1, 1)
    ranges = {
        "today": (today, tomorrow),
        "yesterday": (today - _DAY, today),
        "tomorrow": (tomorrow, today + 2 * _DAY),
        "thisWeek": (week, week + 7 * _DAY),
        "lastWeek": (week - 7 * _DAY, week),
        "nextWeek": (week + 7 * _DAY, week + 14 * _DAY),
        "thisMonth": (month, _add_months(month, 1)),
        "lastMonth": (_add_months(month, -1), month),
        "nextMonth": (_add_months(month, 1), _add_months(month, 2)),
        "thisQuarter": (quarter, _add_months(quarter, 3)),
        "lastQuarter": (_add_months(quarter, -3), quarter),
        "nextQuarter": (_add_months(quarter, 3), _add_months(quarter, 6)),
        "thisYear": (year, _add_months(year, 12)),
        "lastYear": (_add_months(year, -12), year),
        "nextYear": (_add_months(year, 12), _add_months(year, 24)),
        "yearToDate": (year, tomorrow),
        "last7Days": (today - 7 * _DAY, tomorrow),
        "last30Days": (today - 30 * _DAY, tomorrow),
        "last90Days": (today - 90 * _DAY, tomorrow),
        "last6Months": (_add_months(today, -6), tomorrow),
        "last12Months": (_add_months(today, -12), tomorrow),
        "last24Months": (_add_months(today, -24), tomorrow),
    }
    start, end = ranges[name]
    return _text(start), _text(end)
