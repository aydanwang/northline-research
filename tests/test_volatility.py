"""Offline VIX capture and replay tests with synthetic CSV rows."""

import fcntl
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from northline import market, volatility as vix
from northline.market import providers


SESSION = "2026-12-10"
MORNING = datetime.fromisoformat("2026-12-11T13:20:00+00:00")
DEADLINE = datetime.fromisoformat("2026-12-11T08:45:00-05:00")
TICK = timedelta(microseconds=1)
HEADER = b"DATE,OPEN,HIGH,LOW,CLOSE\r\n"
ROW = b"12/10/2026,14.00,18.00,12.00,15.250000\r\n"
CSV = HEADER + ROW.replace(b"12/10", b"12/09") + ROW
REVISION = CSV.replace(b"15.250000", b"16.000000")


def receipt(stamp, **changes):
    return {"session_date": SESSION, "url": vix.URL, "observed_at": stamp.isoformat(),
            "sha256": hashlib.sha256(CSV).hexdigest(), "close": "15.250000", **changes}


class VolatilityTests(unittest.TestCase):
    def setUp(self):
        self.archive = Path(self.enterContext(tempfile.TemporaryDirectory())) / "volatility"
        self.clock = MORNING
        self.enterContext(patch.object(market, "now", side_effect=lambda: self.clock))
        self.fetch = self.enterContext(patch.object(vix, "download", return_value=CSV))

    def load(self, at=None, session=SESSION):
        return vix.load_vix(at or self.clock, self.archive, session)

    def save(self, stamp, *, session=SESSION, raw=None, **changes):
        """Create a checksummed but potentially invalid receipt, independent of refresh."""
        if raw is None:
            data = receipt(stamp, **changes)
            raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        self.archive.mkdir(exist_ok=True)
        digest = hashlib.sha256(raw).hexdigest()
        path = self.archive / f"{session}_{stamp.strftime(market.DATE_FORMAT)}-{digest}.json"
        path.write_bytes(raw)
        return path

    def test_one_daily_file_exact_receipt_and_inclusive_replay(self):
        self.assertIsNone(self.load())
        # A later date in the history must not displace the target session.
        data = CSV + ROW.replace(b"12/10", b"12/11").replace(b"15.25", b"17.00")
        self.fetch.return_value = data
        path = vix.refresh(self.archive, publish_before=DEADLINE)
        self.fetch.assert_called_once_with(vix.URL, vix.MAX_CSV)
        expected = receipt(MORNING, sha256=hashlib.sha256(data).hexdigest())
        self.assertEqual(json.loads(path.read_bytes()), expected)
        self.assertTrue(path.name.endswith(hashlib.sha256(path.read_bytes()).hexdigest() + ".json"))
        self.assertEqual(path.stat().st_mode & 0o777, 0o400)
        self.assertIsNone(self.load(MORNING - TICK))
        self.assertEqual(self.load(MORNING.astimezone(providers.ET)), expected)
        self.assertEqual(self.load(DEADLINE), expected)
        for day in ("2026-12-09", "2026-12-11", "20261210", "2026-W50-4", "2026-02-30",
                    "0001-01-01", "9999-12-31", "", None):
            with self.subTest(day=day):
                self.assertIsNone(self.load(session=day))
        self.assertEqual(self.fetch.call_count, 1)

    def test_awareness_required_and_expired_deadline_skips_download(self):
        naive = MORNING.replace(tzinfo=None)
        with self.assertRaises(ValueError):
            self.load(naive)
        with self.assertRaises(ValueError):
            vix.refresh(self.archive, publish_before=naive)
        for deadline in (MORNING - TICK, MORNING):
            with self.assertRaises(RuntimeError):
                vix.refresh(self.archive, publish_before=deadline)
        self.fetch.assert_not_called()
        self.assertFalse(self.archive.exists())

    def test_dst_holiday_and_shortened_session(self):
        for local, session in (("2026-03-09T15:59:59-04:00", "2026-03-06"),
                               ("2026-07-06T08:00:00-04:00", "2026-07-02"),
                               ("2026-11-27T13:15:00-05:00", "2026-11-27")):
            with self.subTest(local=local):
                self.clock = datetime.fromisoformat(local)
                target = date.fromisoformat(session).strftime("%m/%d/%Y").encode()
                self.fetch.return_value = HEADER + ROW.replace(b"12/10/2026", target)
                vix.refresh(self.archive)
                record = self.load(session=session)
                self.assertEqual(record["session_date"], session)
                self.assertEqual(record["observed_at"], self.clock.astimezone(timezone.utc).isoformat())

    def test_wait_for_index_close_and_reject_off_session_or_stale_observations(self):
        cases = (("2026-12-10", "2026-12-10T21:14:59+00:00"),
                 ("2026-11-27", "2026-11-27T18:14:59+00:00"),
                 ("2026-07-03", "2026-07-03T22:00:00+00:00"),
                 ("2026-12-05", "2026-12-06T14:00:00+00:00"),
                 ("2026-12-10", "2026-12-11T21:00:00+00:00"))
        for session, timestamp in cases:
            with self.subTest(session=session, timestamp=timestamp):
                stamp = datetime.fromisoformat(timestamp)
                self.save(stamp, session=session, session_date=session)
                self.clock = MORNING + timedelta(days=1)
                self.assertIsNone(self.load(session=session))
        for _, timestamp in cases[:2]:
            self.clock = datetime.fromisoformat(timestamp)
            with self.assertRaises(RuntimeError):
                vix.refresh(self.archive)
        self.fetch.assert_not_called()

    def test_new_revision_never_changes_earlier_cutoff_or_precedes_wall_clock(self):
        first = vix.refresh(self.archive)
        self.clock += TICK
        self.fetch.return_value = REVISION
        second = vix.refresh(self.archive)
        self.assertNotEqual(first, second)
        self.assertEqual(self.load(MORNING), receipt(MORNING))
        self.assertEqual(self.load()["close"], "16.000000")
        self.clock = MORNING
        self.assertEqual(self.load(DEADLINE), receipt(MORNING))
        with self.assertRaises(RuntimeError):
            vix.refresh(self.archive)
        self.assertEqual(self.fetch.call_count, 2)

    def test_conflicting_valid_captures_at_same_instant_are_ambiguous(self):
        vix.refresh(self.archive)
        self.clock += TICK
        self.save(self.clock)
        self.save(self.clock, close="16", sha256=hashlib.sha256(REVISION).hexdigest())
        self.assertIsNone(self.load())
        self.assertEqual(self.load(MORNING), receipt(MORNING))

    def test_invalid_newer_receipts_do_not_mask_valid_observation(self):
        vix.refresh(self.archive)
        self.clock += TICK
        for changes in ({"close": "0"}, {"close": 15}, {"close": "NaN"}, {"close": "1e300"},
                        {"close": "１５"}, {"sha256": None}, {"sha256": "g" * 64},
                        {"observed_at": DEADLINE.isoformat()}, {"observed_at": "2026-12-11T13:20:00"},
                        {"url": "https://invalid.example"}, {"extra": 0}, {"session_date": "2026-12-09"}):
            self.save(self.clock, **changes)
        self.save(self.clock, raw=b"null")
        self.save(self.clock, raw=b"[" * 1001)
        self.save(self.clock, raw=b"x" * (vix.MAX_FILE + 1))
        self.save(self.clock, raw=b"{}").write_bytes(vix._payload(receipt(self.clock)))
        duplicate = vix._payload(receipt(self.clock)).replace(b"{", b'{"close":"11",')
        self.save(self.clock, raw=duplicate)
        self.assertEqual(self.load(), receipt(MORNING))

    def test_non_regular_files_are_ineligible(self):
        vix.refresh(self.archive)
        self.clock += TICK
        path = self.save(self.clock)
        external = path.rename(self.archive.parent / "copy")
        path.symlink_to(external)
        self.assertEqual(self.load(), receipt(MORNING))
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(self.load(), receipt(MORNING))

    def test_bad_or_missing_target_does_not_publish_or_substitute(self):
        first = vix.refresh(self.archive)
        self.clock += TICK
        bad = (b"", b"<html>", b"\xff", HEADER, CSV.replace(b"CLOSE", b"SETTLE"),
               CSV.replace(b"12/10", b"12/11"), CSV + ROW, CSV + REVISION.splitlines(True)[-1],
               CSV.replace(b"12/10", b"02/31"), CSV + b'"', CSV + b"short,row",
               CSV.replace(b"18.00", b"14.00"), CSV.replace(b"14.00", b"19.00"),
               CSV + b"x" * vix.MAX_CSV)
        for data in bad:
            self.fetch.return_value = data
            with self.assertRaises(ValueError):
                vix.refresh(self.archive)
        for close in (b"0", b"-1", b"NaN", b"Infinity", b"1e10", b"", b"1" * 40, b" 15"):
            with self.assertRaises(ValueError):
                vix._close(CSV.replace(b"15.250000", close), date.fromisoformat(SESSION))
        with patch.object(vix, "MAX_ROWS", 1), self.assertRaises(ValueError):
            vix._close(CSV, date.fromisoformat(SESSION))
        self.assertEqual(list(self.archive.glob("*.json")), [first])
        self.assertEqual(self.load(), receipt(MORNING))

    def test_failed_request_is_bounded_and_publishes_nothing(self):
        for error in (providers.SourceError("HTTP 403"), subprocess.TimeoutExpired("curl", 12)):
            self.fetch.reset_mock()
            self.fetch.side_effect = error
            with self.assertRaises(ValueError):
                vix.refresh(self.archive)
            self.fetch.assert_called_once_with(vix.URL, vix.MAX_CSV)
            self.assertIsNone(self.load())
        self.assertEqual(list(self.archive.glob("*.json")), [])

    def test_redirect_or_partial_http_response_is_not_a_capture(self):
        for status in (b"302", b"206", b"429"):
            response = subprocess.CompletedProcess(["curl"], 0, CSV + b"\n" + status)
            with (patch.object(vix, "download", providers.download),
                  patch.object(subprocess, "run", return_value=response) as run,
                  self.assertRaises(providers.SourceError)):
                vix.refresh(self.archive)
            run.assert_called_once()
            command = run.call_args.args[0]
            self.assertEqual(command[-1], vix.URL)
            self.assertNotIn("--location", command)
            self.assertNotIn("-L", command)
            self.assertEqual(command[command.index("--max-filesize") + 1], str(vix.MAX_CSV))
            self.assertLessEqual(run.call_args.kwargs["timeout"], 12)
        self.assertIsNone(self.load())

    def test_clock_reversal_and_deadline_during_download(self):
        for end in (MORNING - TICK, DEADLINE):
            def settle(url, limit):
                self.clock = end
                return CSV

            self.fetch.side_effect = settle
            self.clock = MORNING
            with self.assertRaises(RuntimeError):
                vix.refresh(self.archive, publish_before=DEADLINE)
            self.assertEqual(list(self.archive.glob("*.json")), [])

    def test_concurrent_writer_and_capacity_stop_before_network(self):
        self.archive.mkdir()
        with (self.archive / ".refresh.lock").open("a") as writer:
            fcntl.flock(writer, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                vix.refresh(self.archive)
        self.fetch.assert_not_called()
        with patch.object(vix, "MAX_RECORDS", 1):
            vix.refresh(self.archive)
            self.clock += TICK
            with self.assertRaises(RuntimeError):
                vix.refresh(self.archive)
            self.assertEqual(self.load(), receipt(MORNING))
        self.assertEqual(self.fetch.call_count, 1)

    def test_late_or_failed_publication_preserves_prior_capture(self):
        first = vix.refresh(self.archive)
        self.fetch.return_value = REVISION
        for operation in ("link", "fsync"):
            original = getattr(os, operation)

            def complete_at_deadline(*args):
                original(*args)
                self.clock = DEADLINE

            for effect, error in ((OSError("write failed"), OSError), (complete_at_deadline, RuntimeError)):
                with self.subTest(operation=operation, error=error):
                    self.clock = DEADLINE - TICK
                    with patch.object(os, operation, side_effect=effect), self.assertRaises(error):
                        vix.refresh(self.archive, publish_before=DEADLINE)
                    self.assertEqual(list(self.archive.glob("*.json")), [first])
                    self.assertEqual(list(self.archive.glob(".capture-*")), [])
                    self.assertEqual(self.load(DEADLINE), receipt(MORNING))

    def test_interrupted_publication_is_ineligible_even_without_explicit_deadline(self):
        vix.refresh(self.archive)
        self.clock += TICK
        self.fetch.return_value = REVISION
        link = os.link

        def stop_after_link(src, dst):
            link(src, dst)
            raise KeyboardInterrupt

        with patch.object(os, "link", side_effect=stop_after_link), self.assertRaises(KeyboardInterrupt):
            vix.refresh(self.archive)
        self.assertEqual(len(list(self.archive.glob("*.json"))), 2)
        self.assertEqual(len(list(self.archive.glob(".capture-*.pending-*"))), 1)
        self.assertEqual(self.load(), receipt(MORNING))


if __name__ == "__main__":
    unittest.main()
