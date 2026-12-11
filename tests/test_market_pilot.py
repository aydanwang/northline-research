"""Exercise the desktop collection command with the real archive and synthetic downloads."""

import fcntl
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from northline.market import load_market, providers
from northline.market.__main__ import main
from tests.test_market import collect, sample_download


MORNING = datetime.fromisoformat("2026-12-11T08:20:00-05:00")
CUTOFF = MORNING.replace(minute=45)
TICK = timedelta(microseconds=1)


class PilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name) / "market"

    def attempt(self, start=MORNING, *, stamp=None, written=None, finished=None,
                download=sample_download, archive_clock=None, completed=None):
        stamp = stamp or start
        written = written or stamp
        finished = finished or written
        with (patch.object(providers, "download", side_effect=download) as fetch,
              patch.object(providers, "now", return_value=stamp),
              patch("northline.market.now", side_effect=archive_clock or (lambda: written)),
              patch("northline.market.pilot.now", side_effect=[start, written, finished,
                                                            completed or finished, completed or finished]),
              redirect_stdout(io.StringIO()) as stdout):
            code = main(["pilot", "--archive", str(self.archive)])
        return code, json.loads(stdout.getvalue()), fetch.call_count

    def test_verified_only_after_exact_archive_can_be_read(self):
        stamp = CUTOFF - 3 * TICK
        code, receipt, requests = self.attempt(stamp=stamp, written=stamp + TICK, finished=stamp + 2 * TICK)
        self.assertEqual((0, "verified"), (code, receipt["status"]))
        self.assertLessEqual(requests, 19)
        self.assertEqual(CUTOFF.isoformat(), receipt["cutoff"])
        self.assertEqual((stamp + TICK).isoformat(), receipt["write_completed_at"])
        self.assertEqual((CUTOFF - TICK).isoformat(), receipt["verified_at"])
        self.assertTrue(Path(receipt["snapshot_file"]).is_file())
        self.assertEqual("data_failure", load_market(stamp - TICK, self.archive)["status"])
        self.assertEqual(receipt["snapshot_id"], load_market(stamp, self.archive)["snapshot_id"])
        self.assertEqual(1, receipt["countries"]["US"]["usable_price_count"])
        self.assertEqual(2, receipt["countries"]["CA"]["usable_price_count"])

    def test_timely_market_verification_with_late_analysis_completion(self):
        code, receipt, _ = self.attempt(completed=CUTOFF)
        self.assertEqual((2, "late"), (code, receipt["status"]))
        self.assertLess(datetime.fromisoformat(receipt["verified_at"]), CUTOFF)
        self.assertEqual(receipt["completed_at"], CUTOFF.isoformat())

    def test_optional_volatility_respects_the_market_deadline(self):
        with (patch("northline.market.pilot.option_sources", return_value={"P033": {}}),
              patch("northline.market.pilot.refresh_vix") as fetch):
            code, receipt, _ = self.attempt()
            self.assertEqual((0, "archived"), (code, receipt["vix"]))
            fetch.assert_called_once_with(self.archive.parent / "volatility", publish_before=CUTOFF)
            fetch.side_effect = RuntimeError("no VIX response")
            code, receipt, _ = self.attempt(stamp=MORNING + TICK)
            self.assertEqual((0, "unavailable"), (code, receipt["vix"]))
            code, receipt, _ = self.attempt(stamp=MORNING + 2 * TICK, finished=CUTOFF - TICK)
            self.assertEqual((0, "deadline"), (code, receipt["vix"]))
            # Market verification left ample time, but optional analysis used it.
            code, receipt, _ = self.attempt(stamp=MORNING + 3 * TICK, completed=CUTOFF - timedelta(seconds=5))
            self.assertEqual((0, "deadline"), (code, receipt["vix"]))
            self.assertEqual(2, fetch.call_count)

    def test_one_country_outage_supersedes_recent_good_capture(self):
        for country in ("CA", "US"):
            with self.subTest(country=country):
                self.archive = self.archive.parent / country
                _, good, _ = self.attempt()

                def unavailable(url, limit):
                    if country == "CA" and url == providers.CSE_INDEX:
                        raise providers.SourceError("Canadian report unavailable")
                    if country == "US" and url.startswith(providers.SEP):
                        raise providers.SourceError("US sample unavailable")
                    return sample_download(url, limit)

                later = MORNING + timedelta(minutes=1)
                code, receipt, _ = self.attempt(later, download=unavailable)
                self.assertEqual((2, "incomplete"), (code, receipt["status"]))
                self.assertNotEqual(good["snapshot_id"], receipt["snapshot_id"])
                self.assertEqual(receipt["snapshot_id"], load_market(later, self.archive)["snapshot_id"])
                row = receipt["countries"][country]
                self.assertGreater(row["listing_count"], 0)
                self.assertEqual(0, row["usable_price_count"])
                self.assertTrue(any("unavailable" in gap for gap in row["gaps"]))
                other = "US" if country == "CA" else "CA"
                self.assertGreater(receipt["countries"][other]["usable_price_count"], 0)

    def test_archive_errors_never_fall_back_to_previous_capture(self):
        _, good, _ = self.attempt()
        with patch("northline.market.MAX_SNAPSHOTS", 1):
            code, receipt, requests = self.attempt(MORNING + TICK)
        self.assertEqual((2, "incomplete", 0), (code, receipt["status"], requests))
        self.assertIsNone(receipt["snapshot_id"])
        self.assertIsNone(receipt["verified_at"])
        self.assertIn("capacity", receipt["gaps"][0])

        with patch("northline.market.pilot.refresh", return_value=Path(good["snapshot_file"])):
            code, receipt, _ = self.attempt(MORNING + timedelta(days=3))
        self.assertEqual((2, "incomplete"), (code, receipt["status"]))
        self.assertIsNone(receipt["snapshot_id"])

        with patch("northline.market.pilot.read_snapshot", side_effect=ValueError("checksum mismatch")):
            code, receipt, _ = self.attempt(MORNING + timedelta(minutes=1))
        self.assertEqual((2, "incomplete"), (code, receipt["status"]))
        self.assertIsNone(receipt["snapshot_id"])
        self.assertIn("checksum", receipt["gaps"][0])

    def test_future_capture_is_never_published(self):
        code, receipt, _ = self.attempt(stamp=MORNING + TICK, written=MORNING)
        self.assertEqual((2, "incomplete"), (code, receipt["status"]))
        self.assertIsNone(receipt["snapshot_id"])
        self.assertEqual([], list(self.archive.glob("*.json.gz")))

    def test_new_snapshot_time_does_not_relabel_old_source_receipts(self):
        snapshot = collect()  # Provider receipts at 07:00 Eastern.
        snapshot["snapshot_at"] = MORNING.isoformat()
        with patch("northline.market.collect", return_value=snapshot):
            code, receipt, _ = self.attempt()
        self.assertEqual((2, "incomplete"), (code, receipt["status"]))
        self.assertIsNone(receipt["verified_at"])
        self.assertIn("predates this collection", receipt["gaps"][0])

    def test_missing_directory_is_reported_for_the_affected_country(self):
        def missing_ca_directories(url, limit):
            if url.endswith(("/TOR.csv", "/VAN.csv", "/CNQ.csv", "/NEO.csv")):
                raise providers.SourceError("directory unavailable")
            return sample_download(url, limit)

        code, receipt, _ = self.attempt(download=missing_ca_directories)
        self.assertEqual((2, "incomplete"), (code, receipt["status"]))
        ca = receipt["countries"]["CA"]
        self.assertEqual((0, 0), (ca["listing_count"], ca["usable_price_count"]))
        self.assertIn("No active listings in this capture.", ca["gaps"])
        self.assertEqual(1, receipt["countries"]["US"]["usable_price_count"])

    def test_exact_cutoff_and_late_start_skip_collection(self):
        self.attempt()
        for start in (CUTOFF, CUTOFF + TICK, CUTOFF + timedelta(hours=9)):
            with self.subTest(start=start):
                code, receipt, requests = self.attempt(start)
                self.assertEqual((2, "late", 0), (code, receipt["status"], requests))
                self.assertEqual(CUTOFF.isoformat(), receipt["cutoff"])
                self.assertIsNone(receipt["snapshot_file"])
        self.assertEqual(1, len(list(self.archive.glob("*.json.gz"))))

    def test_write_reaching_cutoff_preserves_previous_replay_selection(self):
        for operation in ("fsync", "link"):
            with self.subTest(operation=operation):
                self.archive = self.archive.parent / operation
                _, previous, _ = self.attempt()
                clock = CUTOFF - 2 * TICK
                original = getattr(os, operation)

                def complete_at_cutoff(*args):
                    nonlocal clock
                    original(*args)
                    clock = CUTOFF

                with patch.object(os, operation, side_effect=complete_at_cutoff):
                    code, receipt, _ = self.attempt(CUTOFF - 3 * TICK, stamp=clock, written=CUTOFF,
                                                    archive_clock=lambda: clock)
                self.assertEqual((2, "late"), (code, receipt["status"]))
                self.assertIsNone(receipt["snapshot_file"])
                self.assertIsNone(receipt["verified_at"])
                self.assertIn("discarded", receipt["gaps"][0])
                self.assertEqual([], list(self.archive.glob(".capture-*")))
                self.assertEqual([Path(previous["snapshot_file"])], list(self.archive.glob("*.json.gz")))
                self.assertEqual(previous["snapshot_id"], load_market(CUTOFF, self.archive)["snapshot_id"])

    def test_timely_write_with_late_verification(self):
        code, receipt, _ = self.attempt(stamp=CUTOFF - 2 * TICK, written=CUTOFF - TICK, finished=CUTOFF)
        self.assertEqual((2, "late"), (code, receipt["status"]))
        self.assertEqual(CUTOFF.isoformat(), receipt["verified_at"])
        self.assertIn("verification missed", receipt["gaps"][-1])
        self.assertEqual(receipt["snapshot_id"], load_market(CUTOFF, self.archive)["snapshot_id"])

    def test_interrupted_publication_leaves_provisional_capture_ineligible(self):
        _, previous, _ = self.attempt()
        link = os.link

        def interrupt_after_link(src, dst):
            link(src, dst)
            raise KeyboardInterrupt

        with patch.object(os, "link", side_effect=interrupt_after_link), self.assertRaises(KeyboardInterrupt):
            self.attempt(CUTOFF - TICK)
        self.assertEqual(2, len(list(self.archive.glob("*.json.gz"))))
        self.assertEqual(1, len(list(self.archive.glob(".capture-*.pending-*"))))
        self.assertEqual(previous["snapshot_id"], load_market(CUTOFF, self.archive)["snapshot_id"])

    def test_concurrent_cutoff_reader_waits_for_late_publication_rollback(self):
        _, previous, _ = self.attempt()
        clock = CUTOFF - 2 * TICK
        link, flock = os.link, fcntl.flock
        attempted, blocked = threading.Event(), threading.Event()
        results = []
        reader = threading.Thread(target=lambda: results.append(load_market(CUTOFF, self.archive)))

        def observe_lock(fd, mode):
            if threading.current_thread() is reader and mode == fcntl.LOCK_SH:
                try:
                    flock(fd, mode | fcntl.LOCK_NB)
                except BlockingIOError:
                    blocked.set()
                attempted.set()
            return flock(fd, mode)

        def delayed_link(src, dst):
            nonlocal clock
            link(src, dst)
            clock = CUTOFF
            reader.start()
            self.assertTrue(attempted.wait(timeout=3))

        with patch.object(os, "link", side_effect=delayed_link), patch.object(fcntl, "flock", side_effect=observe_lock):
            code, receipt, _ = self.attempt(CUTOFF - 3 * TICK, stamp=clock, written=CUTOFF,
                                            archive_clock=lambda: clock)
            reader.join(timeout=3)
        self.assertEqual((2, "late"), (code, receipt["status"]))
        self.assertTrue(blocked.is_set())
        self.assertFalse(reader.is_alive())
        self.assertEqual(previous["snapshot_id"], results[0]["snapshot_id"])

    def test_country_sessions_on_and_after_a_single_market_holiday(self):
        # July 3 is the US observance of Independence Day. Canada trades that Friday.
        for day, ca_session, us_open in [(3, 2, False), (6, 3, True)]:
            with self.subTest(day=day):
                def july_reports(url, limit):
                    data = sample_download(url, limit)
                    if url == providers.CSE_INDEX or url.startswith(providers.CSE + "/"):
                        session = date(2026, 7, ca_session)
                        return (data.replace(b"2026-12-10", session.isoformat().encode())
                                .replace(b"December 10", session.strftime("%B %d").encode()))
                    return (data.replace(b"2026-12-08", b"2026-06-30")
                            .replace(b"2026-12-09", b"2026-07-01")
                            .replace(b"2026-12-10", b"2026-07-02"))

                start = datetime(2026, 7, day, 8, 20, tzinfo=providers.ET)
                code, receipt, _ = self.attempt(start, download=july_reports)
                self.assertEqual((0, "verified"), (code, receipt["status"]))
                us, ca = receipt["countries"]["US"], receipt["countries"]["CA"]
                self.assertEqual((us_open, "2026-07-02", 1),
                                 (us["open"], us["expected_session_date"], us["usable_price_count"]))
                self.assertEqual((True, date(2026, 7, ca_session).isoformat(), 2),
                                 (ca["open"], ca["expected_session_date"], ca["usable_price_count"]))
                self.assertTrue(receipt["cutoff"].endswith("-04:00"))

    def test_stale_prices_even_with_same_day_retrieval(self):
        monday = MORNING + timedelta(days=3)
        code, receipt, _ = self.attempt(monday)
        self.assertEqual((2, "incomplete"), (code, receipt["status"]))
        for row in receipt["countries"].values():
            self.assertEqual("2026-12-11", row["expected_session_date"])
            self.assertIn("2026-12-10", row["prices_by_session"])
            self.assertEqual(0, row["usable_price_count"])

    def test_both_markets_closed(self):
        code, receipt, requests = self.attempt(MORNING + timedelta(days=1))
        self.assertEqual((2, "markets_closed", 0), (code, receipt["status"], requests))
        self.assertFalse(any(row["open"] for row in receipt["countries"].values()))


if __name__ == "__main__":
    unittest.main()
