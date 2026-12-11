import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from northline.rules import rule_state
from northline.scan import cutoff_timestamp, main, render_brief, write_brief


class BriefCommandTests(unittest.TestCase):
    def call(self, cutoff, output, archive):
        return subprocess.run(
            [sys.executable, "-m", "northline.scan", "--as-of", cutoff,
             "--output", str(output), "--archive", str(archive)],
            capture_output=True, text=True, check=False,
        )

    def test_past_morning_with_empty_archive_is_a_deterministic_brief(self):
        with TemporaryDirectory() as folder:
            archive = Path(folder) / "empty"
            output = Path(folder) / "nested" / "brief.txt"
            cutoff = "2025-01-15T08:45:00-05:00"
            response = self.call(cutoff, output, archive)
            self.assertEqual(response.returncode, 0, response.stderr)
            first = output.read_bytes()
            content = first.decode("utf-8")
            self.assertIn("Coverage: DATA FAILURE\n", content)
            self.assertIn("Strategy: CALIBRATION\n", content)
            self.assertIn(cutoff, content)
            self.assertNotIn("Status: NO MATCH", content)
            self.assertTrue(content.endswith("\n"))
            response = self.call(cutoff, output, archive)
            self.assertEqual(response.returncode, 0, response.stderr)
            self.assertEqual(first, output.read_bytes())

    def test_cutoff_validation_and_daylight_offsets(self):
        for value in ("2025-03-09", "2025-03-09T07:00:00", "2025-13-01T12:00Z",
                      "2025-01-01T12:00:00+02:60"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                cutoff_timestamp(value)
        self.assertEqual(cutoff_timestamp("2025-11-02T01:30-05:00") -
                         cutoff_timestamp("2025-11-02T01:30-04:00"), timedelta(hours=1))
        self.assertEqual(cutoff_timestamp("2025-03-09T03:30:00-04:00"),
                         cutoff_timestamp("2025-03-09T07:30Z"))

    def test_future_cutoff_preserves_previous_output(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "brief.txt"
            write_brief(output, "earlier report\n")
            later = datetime.now(timezone.utc) + timedelta(days=1)
            response = self.call(later.isoformat(), output, Path(folder) / "market")
            self.assertNotEqual(response.returncode, 0)
            self.assertEqual(output.read_text(), "earlier report\n")

    def test_interrupted_publish_preserves_previous_utf8_output(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "brief.txt"
            original = "Première observation\n"
            write_brief(output, original)
            with patch("northline.scan.os.replace", side_effect=OSError("write interrupted")):
                with self.assertRaises(OSError):
                    write_brief(output, "replacement\n")
            self.assertEqual(output.read_bytes(), original.encode("utf-8"))
            self.assertEqual(list(output.parent.iterdir()), [output])

    def test_partial_holiday_scan_displays_only_open_venue_prior_close(self):
        cutoff = cutoff_timestamp("2026-07-03T08:45:00-04:00")
        price = {
            "symbol": "SAMPLE", "provider_symbol": "SAMPLE", "currency": "CAD",
            "session_date": "2026-07-02", "close": "10.25", "adjustment": "unadjusted",
            "source_id": "fixture", "available_at": "2026-07-02T21:00:00Z",
            "kind": "venue_daily_close", "trading_venue": "XCNQ",
        }
        venue = {
            "country": "CA", "exchange": "XTSE", "name": "Toronto",
            "listing_count": 3, "priced_count": 2,
            "prices": [price, {**price, "symbol": "STALE", "session_date": "2026-06-30"}],
        }
        market = {
            "status": "partial", "gaps": ["Fixture coverage."],
            "markets": [venue, {**venue, "country": "US", "exchange": "XNYS"}],
        }
        rule = {"status": "calibration", "sources": [], "reasons": ["Fixture rule is inactive."]}
        report = render_brief(cutoff, market, rule)
        self.assertIn("US — no regular session today", report)
        self.assertIn("CA — regular session scheduled today", report)
        self.assertIn("Status: PARTIAL\n", report)
        self.assertIn("Strategy: CALIBRATION\n", report)
        self.assertIn("2 with a price, 1 for the prior session", report)
        self.assertIn("XTSE SAMPLE, CAD 10.25", report)
        self.assertIn("XCNQ trading-venue close", report)
        self.assertNotIn("XNYS SAMPLE", report)
        self.assertNotIn("STALE", report)
        # The desktop omits the closed country on these dates.
        scoped = render_brief(cutoff, market, rule, countries=frozenset({"CA"}))
        self.assertIn("US — no regular session today (XNYS calendar closed).", scoped)
        self.assertIn("XTSE SAMPLE", scoped)
        self.assertNotIn("XNYS SAMPLE", scoped)

    def test_empty_results_cannot_turn_calibration_into_a_no_match(self):
        market = {"status": "complete", "gaps": [], "markets": [
            {"country": "US", "exchange": "TEST", "name": "Fixture venue",
             "listing_count": 1, "priced_count": 0, "prices": []},
        ]}
        report = render_brief(
            cutoff_timestamp("2026-07-01T12:45Z"), market,
            {"status": "calibration", "sources": [], "reasons": []},
        )
        self.assertIn("Status: CALIBRATION\n", report)
        self.assertNotIn("NO MATCH", report)

    def test_brief_dates_entry_conditions_and_keeps_calibration(self):
        market = {"status": "data_failure", "markets": [], "gaps": ["No fixture snapshot."]}
        before = cutoff_timestamp("2026-12-11T01:45:00-05:00")
        after = cutoff_timestamp("2026-12-11T08:45:00-05:00")
        earlier = render_brief(before, market, rule_state(before))
        current = render_brief(after, market, rule_state(after))
        self.assertNotIn("Initial-entry conditions under calibration", earlier)
        self.assertIn("Initial-entry conditions under calibration", current)
        self.assertIn("- P020 —", current)
        self.assertIn("- P048 —", current)
        self.assertIn("Initial entries and additions are inactive", current)

    def test_closed_session_is_reported_without_issuer_observations(self):
        report = render_brief(
            cutoff_timestamp("2026-07-04T08:45-04:00"),
            {"status": "partial", "gaps": [], "markets": []},
            {"status": "calibration", "sources": [], "reasons": []},
            {"status": "partial", "facts": [], "gaps": ["Test-only filing coverage"]},
        )
        self.assertIn("Status: MARKETS CLOSED", report)
        self.assertNotIn("US filing context", report)
        self.assertNotIn("Test-only filing coverage", report)

    def test_desktop_scope_filters_securities_on_a_dual_market_day(self):
        scoped = [
            {"country": "US", "exchange": "XNYS", "message": "XNYS directory NYQ unavailable."},
            {"country": "US", "exchange": None, "message": "US public daily history unavailable."},
            {"country": "CA", "exchange": "XCNQ", "message": "CSE venue close unavailable."},
            {"country": None, "exchange": None, "message": "The directory can omit new listings."},
        ]
        market = {"status": "partial", "gaps": [gap["message"] for gap in scoped],
                  "scoped_gaps": scoped, "markets": []}
        for country, currency, exchange in (("US", "USD", "XNYS"), ("CA", "CAD", "XTSE")):
            market["markets"].append({
                "country": country, "name": exchange, "exchange": exchange,
                "listing_count": 1, "priced_count": 1, "prices": [{
                    "symbol": f"FIX-{country}", "provider_symbol": f"FIX-{country}",
                    "close": "10.00", "currency": currency, "session_date": "2026-07-06",
                    "adjustment": "unadjusted", "source_id": "sample",
                    "available_at": "2026-07-06T21:00:00Z",
                }],
            })
        filings = {"status": "unavailable", "gaps": ["US filing test marker"], "facts": []}
        with TemporaryDirectory() as folder, patch("northline.scan.load_market", return_value=market), \
                patch("northline.scan.load_filings", return_value=filings):
            output = Path(folder) / "brief.txt"
            for env, expected in (("US", {"US"}), ("Canada", {"CA"}), ("US,Canada", {"US", "CA"}),
                                  ("", set())):
                with self.subTest(env=env), patch.dict(os.environ, NORTHLINE_OPEN_MARKETS=env):
                    main(["--as-of", "2026-07-07T08:45:00-04:00", "--output", str(output)])
                    report = output.read_text()
                    for country in ("US", "CA"):
                        self.assertEqual(f"FIX-{country}" in report, country in expected)
                        self.assertEqual(f"{country} — excluded by the desktop open-market list" in report,
                                         country not in expected)
                    self.assertEqual("US filing test marker" in report, "US" in expected)
                    for gap in scoped:
                        self.assertEqual(gap["message"] in report,
                                         gap["country"] is None or gap["country"] in expected)
