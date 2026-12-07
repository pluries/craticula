from __future__ import annotations

import unittest
from datetime import datetime, timezone

from craticula.agrid.dates import PRESET_NAMES, is_iso_instant, local_date_time_to_instant, parse_iso_instant, parse_wire_date, resolve_preset, resolve_zone, valid_calendar
from craticula.errors import CompileError


def at(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


class ZoneTests(unittest.TestCase):
    def test_US2_AS4_a_known_zone_resolves_and_nothing_falls_back(self) -> None:
        for zone in ("UTC", "Europe/Paris", "America/Argentina/Buenos_Aires", "Etc/GMT+5"):
            with self.subTest(zone=zone):
                self.assertEqual(zone, resolve_zone(zone))
        for bad in ("", "Mars/Phobos", "localtime", "Factory", "posixrules", "../etc/passwd", "Europe//Paris", "a b", "Europe/Paris/", "é"):
            with self.subTest(zone=bad), self.assertRaises(CompileError) as caught:
                resolve_zone(bad)
            self.assertEqual(("requestParsing", "malformed-request"), (caught.exception.rejected_at, caught.exception.reason))


class WireDateTests(unittest.TestCase):
    def test_wire_dates_and_calendar_checks(self) -> None:
        self.assertEqual(("2024-02-29", None), parse_wire_date("2024-02-29"))
        self.assertEqual(("2024-02-29", "23:59:59"), parse_wire_date("2024-02-29 23:59:59"))
        for bad in ("2023-02-29", "2024-13-01", "2024-1-01", "2024-02-29 24:00:00", "2024-02-29 00:60:00", "2024-02-29 00:00:60", "2024-02-29T00:00:00", " 2024-02-29", "0000-01-01"):
            with self.subTest(text=bad):
                self.assertIsNone(parse_wire_date(bad))
        self.assertFalse(valid_calendar(0, 1, 1))
        self.assertTrue(valid_calendar(2000, 2, 29))
        self.assertFalse(valid_calendar(1900, 2, 29))

    def test_iso_instants(self) -> None:
        instant = parse_iso_instant("2024-02-29T23:59:59.123456789+05:30")
        assert instant is not None
        self.assertEqual((2024, 2, 29, 23, 59, 59, "123456789", 330), (instant.year, instant.month, instant.day, instant.hour, instant.minute, instant.second, instant.fraction, instant.offset_minutes))
        self.assertEqual(-840, parse_iso_instant("2024-01-01T00:00:00-14:00").offset_minutes)  # type: ignore[union-attr]
        self.assertTrue(is_iso_instant("2024-01-01T00:00:00Z"))
        for bad in ("2024-01-01T24:00:00Z", "2024-01-01T00:00:60Z", "2024-13-01T00:00:00Z", "2024-01-01T00:60:00Z", "2024-01-01T00:00:00+14:30", "2024-01-01T00:00:00+15:00", "2024-01-01T00:00:00+05:60", "2024-01-01", "2024-01-01T00:00:00", "0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00", "x"):
            with self.subTest(text=bad):
                self.assertFalse(is_iso_instant(bad))


class LocalTimeTests(unittest.TestCase):
    def test_a_local_time_becomes_the_utc_instant_with_the_documented_daylight_saving_rules(self) -> None:
        self.assertEqual("2026-01-15T11:00:00Z", local_date_time_to_instant("2026-01-15 12:00:00", "Europe/Paris"))
        self.assertEqual("2026-07-15T10:00:00Z", local_date_time_to_instant("2026-07-15 12:00:00", "Europe/Paris"))
        self.assertEqual("2026-03-29T01:30:00Z", local_date_time_to_instant("2026-03-29 02:30:00", "Europe/Paris"))  # does not exist: the standard offset
        self.assertEqual("2026-10-25T00:30:00Z", local_date_time_to_instant("2026-10-25 02:30:00", "Europe/Paris"))  # ambiguous: the larger offset
        self.assertEqual("2026-06-01T00:00:00Z", local_date_time_to_instant("2026-06-01 00:00:00", "UTC"))
        for edge, zone in (("0001-01-01 00:00:00", "UTC"), ("9999-12-31 23:59:59", "UTC"), ("0001-01-01 00:30:00", "Europe/Paris"), ("9999-12-31 23:59:59", "Pacific/Kiritimati")):
            with self.subTest(edge=edge, zone=zone):
                try:
                    self.assertRegex(local_date_time_to_instant(edge, zone), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
                except CompileError as error:
                    self.assertEqual(("requestParsing", "malformed-request"), (error.rejected_at, error.reason))

    def test_a_text_that_is_not_a_date_and_time_is_refused(self) -> None:
        for bad in ("2026-01-15", "nonsense"):
            with self.subTest(text=bad), self.assertRaises(CompileError):
                local_date_time_to_instant(bad, "UTC")


class PresetTests(unittest.TestCase):
    NOW = at("2026-03-15T23:30:00Z")  # a Sunday; already the next day in Tokyo

    def test_US2_AS4_every_preset_resolves_in_the_zones_calendar(self) -> None:
        expected_utc = {
            "today": ("2026-03-15", "2026-03-16"),
            "yesterday": ("2026-03-14", "2026-03-15"),
            "tomorrow": ("2026-03-16", "2026-03-17"),
            "thisWeek": ("2026-03-09", "2026-03-16"),
            "lastWeek": ("2026-03-02", "2026-03-09"),
            "nextWeek": ("2026-03-16", "2026-03-23"),
            "thisMonth": ("2026-03-01", "2026-04-01"),
            "lastMonth": ("2026-02-01", "2026-03-01"),
            "nextMonth": ("2026-04-01", "2026-05-01"),
            "thisQuarter": ("2026-01-01", "2026-04-01"),
            "lastQuarter": ("2025-10-01", "2026-01-01"),
            "nextQuarter": ("2026-04-01", "2026-07-01"),
            "thisYear": ("2026-01-01", "2027-01-01"),
            "lastYear": ("2025-01-01", "2026-01-01"),
            "nextYear": ("2027-01-01", "2028-01-01"),
            "yearToDate": ("2026-01-01", "2026-03-16"),
            "last7Days": ("2026-03-08", "2026-03-16"),
            "last30Days": ("2026-02-13", "2026-03-16"),
            "last90Days": ("2025-12-15", "2026-03-16"),
            "last6Months": ("2025-09-15", "2026-03-16"),
            "last12Months": ("2025-03-15", "2026-03-16"),
            "last24Months": ("2024-03-15", "2026-03-16"),
        }
        self.assertEqual(set(PRESET_NAMES), set(expected_utc))
        for name, expected in expected_utc.items():
            with self.subTest(name=name):
                self.assertEqual(expected, resolve_preset(name, self.NOW, "UTC"))

    def test_the_zone_decides_the_day_and_the_week_start_is_configurable(self) -> None:
        self.assertEqual(("2026-03-16", "2026-03-17"), resolve_preset("today", self.NOW, "Asia/Tokyo"))
        self.assertEqual(("2026-03-15", "2026-03-22"), resolve_preset("thisWeek", self.NOW, "UTC", 0))
        self.assertEqual(("2026-03-14", "2026-03-21"), resolve_preset("thisWeek", self.NOW, "UTC", 6))

    def test_month_arithmetic_clamps_to_the_last_day_and_crosses_years(self) -> None:
        self.assertEqual(("2026-02-28", "2026-09-01"), resolve_preset("last6Months", at("2026-08-31T12:00:00Z"), "UTC"))
        self.assertEqual(("2027-02-28", "2028-03-01"), resolve_preset("last12Months", at("2028-02-29T12:00:00Z"), "UTC"))
        self.assertEqual(("2025-08-28", "2026-03-01"), resolve_preset("last6Months", at("2026-02-28T12:00:00Z"), "UTC"))
        self.assertEqual(("2025-12-01", "2026-01-01"), resolve_preset("lastMonth", at("2026-01-10T00:00:00Z"), "UTC"))

    def test_a_name_that_is_not_a_preset_is_not_resolved(self) -> None:
        self.assertIsNone(resolve_preset("equals", self.NOW, "UTC"))


if __name__ == "__main__":
    unittest.main()
