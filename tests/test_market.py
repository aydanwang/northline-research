"""Offline market coverage and replay checks using wholly synthetic issues."""

import copy
import fcntl
import gzip
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from northline.market import DATE_FORMAT, compare, load_market, refresh
from northline.market import providers as p


CLOCK = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
REVISION = "a" * 40


def sample_download(url, _limit):
    if url == p.REF:
        return json.dumps({"object": {"type": "commit", "sha": REVISION}}).encode()
    if url.startswith(p.FD):
        code = url.split("/")[-1][:-4]
        mic, suffix = next((mic, suffix) for mic, (_, _, codes, suffix) in p.VENUES.items() if code in codes)
        symbol = {"NMS": "DEMO", "CNQ": "CA-U", "TOR": "TOR"}.get(code, code)
        currency = "USD" if mic.startswith("XNAS") or mic == "XCNQ" else "CAD"
        return (f"symbol,name,currency,exchange,mic,delisted,composite_figi\n"
                f"{symbol}{suffix},Example {code},{currency},{code},{mic},False,FIGI-{code}\n"
                f"OLD{suffix},Previous company,{currency},{code},{mic},True,NONE\n").encode()
    if url == p.CSE_INDEX:
        return json.dumps({key: {"contents": [f"{group}.Daily.Market.Summary.2026-12-10.txt"]}
                           for key, group in (("dailyCSE", "CSEListed"), ("dailyOther", "CSEOther"))}).encode()
    if url.startswith(p.CSE + "/"):
        other = "CSEOther" in url
        title, name, symbol = ("Pure Trading", "Example TOR", "TOR") if other else ("CNSX Trading", "Example CNQ", "CA.U")
        return (f"{title} Daily Market Summary December 10 2026 Closing Numbers\n\n"
                f"Stock\tSymbol\tVol(00s)\tHigh\tLow\tClose\tChange\n"
                f"{name}\t{symbol}\t21\t12.00\t10.00\t11.00\t1.00\n"
                "Unknown company\tU\t1\t12.00\t10.00\t11.00\t1.00\n\n"
                "\tTrades:\t2\n\tTotal Volume:\t10\n").encode()
    table = urlsplit(url).path.split("/")[-1]
    if table == "stocks":
        if "closeunadj" not in url:
            return b"ticker,date\nDEMO,2026-12-10\n"
        return (b"ticker,date,close,closeunadj,lastupdated\nDEMO,2026-12-08,50,100,2026-12-10\n"
                b"DEMO,2026-12-10,53,53,2026-12-10\nDEMO,2026-12-09,52,52,2026-12-10\n")
    if table == "tickers":
        return (b"table,ticker,name,exchange,isdelisted,currency,figi,category\n"
                b"stocks,DEMO,EXAMPLE NMS,NASDAQ,N,USD,FIGI-NMS,Domestic Common Stock\n")
    if table == "actions":
        return b"ticker,date,action,value\nDEMO,2026-12-09,split,2\n"
    raise AssertionError(url)


def collect():
    with patch.object(p, "download", side_effect=sample_download), patch.object(p, "now", return_value=CLOCK):
        return p.collect()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.archive = Path(self.temp.name) / "market"

    def capture(self, snapshot):
        with patch("northline.market.collect", return_value=snapshot), patch("northline.market.now", return_value=CLOCK):
            return refresh(self.archive)

    def store_unchecked(self, snapshot):
        self.archive.mkdir(exist_ok=True)
        data = gzip.compress(json.dumps(snapshot).encode())
        stamp = datetime.fromisoformat(snapshot["snapshot_at"])
        path = self.archive / f"{stamp.strftime(DATE_FORMAT)}-{hashlib.sha256(data).hexdigest()}.json.gz"
        path.write_bytes(data)
        return path

    def test_as_of_is_inclusive_and_offline(self):
        first = self.capture(collect())
        self.assertEqual(first, self.capture(collect()))
        with patch.object(p, "download", side_effect=AssertionError("network used in replay")):
            self.assertEqual("data_failure", load_market(CLOCK - timedelta(microseconds=1), self.archive)["status"])
            actual = load_market(CLOCK, self.archive)
            self.assertEqual("partial", actual["status"])
            self.assertEqual(actual, load_market(CLOCK.astimezone(p.ET), self.archive))
            self.assertEqual(actual["snapshot_id"], hashlib.sha256(first.read_bytes()).hexdigest())
            self.assertEqual("data_failure", load_market(CLOCK + timedelta(hours=37), self.archive)["status"])
        with self.assertRaisesRegex(ValueError, "timezone"):
            load_market(datetime(2026, 12, 11), self.archive)

    def test_old_cutoff_excludes_later_revision_and_corruption_fails_closed(self):
        old = collect()
        self.capture(old)
        newer = copy.deepcopy(old)
        later = CLOCK + timedelta(minutes=1)
        newer["snapshot_at"] = later.isoformat()
        path = self.store_unchecked(newer)
        before = load_market(CLOCK, self.archive)
        after = load_market(later, self.archive)
        self.assertNotEqual(before["snapshot_id"], after["snapshot_id"])
        path.write_bytes(b"damaged")
        self.assertEqual("data_failure", load_market(later, self.archive)["status"])
        self.assertEqual(before, load_market(CLOCK, self.archive))

    def test_reports_first_missing_provenance_and_replays_later_valid_capture(self):
        snapshot = collect()
        later = CLOCK + timedelta(minutes=1)
        expected = copy.deepcopy(snapshot)
        expected["snapshot_at"] = later.isoformat()
        valid_path = self.store_unchecked(expected)
        expected["snapshot_id"] = hashlib.sha256(valid_path.read_bytes()).hexdigest()

        sources = {row["source_id"]: row for row in snapshot["sources"]}
        history, = snapshot["daily_history"]
        # Later missing fields must not mask the first missing piece of evidence.
        for record, field, missing in [
            (history["basis"], "actions", "corporate-action records for daily history"),
            (sources["us-identity"], "issue", "provider issue record for daily history"),
            (history, "issue_type", "provider issue type for daily history"),
            (sources["directory-version"], "version", "revision on the listing directory reference receipt"),
            (sources["directory-NMS"], "version", "revision on a listing directory receipt"),
        ]:
            with self.subTest(missing=missing):
                del record[field]
                path = self.store_unchecked(snapshot)
                result = load_market(CLOCK, self.archive)
                message = f"Market archive unavailable (missing {missing})."
                self.assertEqual("data_failure", result["status"])
                self.assertEqual([], result["markets"])
                self.assertEqual([], result["daily_history"])
                self.assertEqual([message], result["gaps"])
                self.assertEqual([{"country": None, "exchange": None, "message": message}], result["scoped_gaps"])
                self.assertEqual(expected, load_market(later, self.archive))
                path.unlink()

    def test_failed_reference_lookup_needs_no_revision_without_directory_receipts(self):
        response = b'{"object":{"type":"tree"}}'
        with patch.object(p, "download", return_value=response), patch.object(p, "now", return_value=CLOCK):
            snapshot = p.collect()
        reference, = snapshot["sources"]
        self.assertEqual("directory-version", reference["source_id"])
        self.assertNotIn("version", reference)
        path = self.store_unchecked(snapshot)
        result = load_market(CLOCK, self.archive)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), result["snapshot_id"])
        self.assertIn("Directory version unavailable (invalid source revision).", result["gaps"])

    def test_invalid_previous_capture_is_retained_and_counted(self):
        old = collect()
        stamp = CLOCK - timedelta(minutes=1)
        old.update(schema_version=0, snapshot_at=stamp.isoformat())
        old_path = self.store_unchecked(old)
        with patch("northline.market.MAX_SNAPSHOTS", 1), self.assertRaisesRegex(RuntimeError, "capacity"):
            self.capture(collect())
        new_path = self.capture(collect())
        self.assertNotEqual(old_path, new_path)
        self.assertTrue(old_path.exists())
        self.assertEqual("data_failure", load_market(stamp, self.archive)["status"])
        self.assertEqual("partial", load_market(CLOCK, self.archive)["status"])

    def test_overlapping_writer_does_not_download_or_publish(self):
        self.archive.mkdir()
        with (self.archive / ".refresh.lock").open("a") as writer:
            fcntl.flock(writer, fcntl.LOCK_EX)
            with patch("northline.market.collect", side_effect=AssertionError("duplicate fetch")):
                with self.assertRaisesRegex(RuntimeError, "active"):
                    refresh(self.archive)
        self.assertEqual([], list(self.archive.glob("*.json.gz")))

    def test_internally_invalid_archive_with_correct_hash(self):
        later = (CLOCK + timedelta(seconds=1)).isoformat()
        cases = {
            "source from future": lambda s: s["sources"][0].update(retrieved_at=later),
            "price from future": lambda s: s["markets"][0]["prices"][0].update(available_at=later),
            "bar from future": lambda s: s["daily_history"][0]["bars"][0].update(available_at=later),
            "bar revision from future": lambda s: s["daily_history"][0]["bars"][0].update(provider_updated_date="2030-01-01"),
            "basis tampering": lambda s: s["daily_history"][0]["basis"].update(splits=[]),
            "directory revision mismatch": lambda s: next(
                x for x in s["sources"] if x["source_id"] == "directory-version"
            ).update(version="b" * 40),
            "issue swap": lambda s: s["daily_history"][0].update(composite_figi="different"),
            "wrong venue": lambda s: s["markets"][0]["prices"][0].update(exchange="XTSE"),
            "unknown source": lambda s: s["markets"][0]["listings"][0].update(source_id="made-up"),
            "price source URL": lambda s: next(x for x in s["sources"] if x["source_id"]=="us-prices").update(url="https://other.example"),
            "duplicate bar": lambda s: s["daily_history"][0]["bars"].append(s["daily_history"][0]["bars"][-1]),
            "terminal close mismatch": lambda s: s["markets"][0]["prices"][0].update(close="81"),
        }
        for label, mutate in cases.items():
            with self.subTest(label=label):
                snapshot = collect()
                mutate(snapshot)
                path = self.store_unchecked(snapshot)
                result = load_market(CLOCK, self.archive)
                self.assertEqual("data_failure", result["status"])
                self.assertEqual([], result["daily_history"])
                path.unlink()

    def test_all_network_sources_fail(self):
        with patch.object(p, "download", side_effect=p.SourceError("HTTP 503")), patch.object(p, "now", return_value=CLOCK):
            snapshot = p.collect()
        self.assertEqual("data_failure", snapshot["status"])
        self.assertTrue(all(m["listing_count"] == 0 for m in snapshot["markets"]))
        self.assertTrue(any("HTTP 503" in gap for gap in snapshot["gaps"]))
        common = {"country": None, "exchange": None, "message": "Directory version unavailable (HTTP 503)."}
        self.assertIn(common, snapshot["scoped_gaps"])
        del snapshot["scoped_gaps"]
        self.store_unchecked(snapshot)
        self.assertIn(common, load_market(CLOCK, self.archive)["scoped_gaps"])

    def test_failed_capture_can_recover_inside_reuse_window(self):
        earlier = CLOCK - timedelta(minutes=1)
        with patch.object(p, "download", side_effect=p.SourceError("HTTP 503")), patch.object(p, "now", return_value=earlier):
            failed = self.capture(p.collect())
        with patch("northline.market.MAX_SNAPSHOTS", 1), self.assertRaisesRegex(RuntimeError, "capacity"):
            self.capture(collect())
        recovered = self.capture(collect())
        self.assertNotEqual(failed, recovered)
        self.assertEqual("data_failure", load_market(earlier, self.archive)["status"])
        self.assertEqual("partial", load_market(CLOCK, self.archive)["status"])
        self.assertEqual(recovered, self.capture(collect()))

    def test_provider_gaps_have_country_and_listing_scope_for_new_and_legacy_captures(self):
        def outages(url, limit):
            if (url.endswith(("/NYQ.csv", "/TOR.csv")) or url.startswith(p.SEP + "stocks?")
                    or url.startswith(p.CSE + "/")):
                raise p.SourceError("HTTP 503")
            return sample_download(url, limit)
        with patch.object(p, "download", side_effect=outages), patch.object(p, "now", return_value=CLOCK):
            captured = p.collect()
        common = {
            (None, "The community equity directories can omit active issues and include stale mappings."),
            (None, "Market archive contains no filing releases or live quotes."),
        }
        us = {
            ("XNYS", "XNYS directory NYQ unavailable (HTTP 503)."),
            (None, "US public daily history unavailable (HTTP 503)."),
            (None, "US venues outside Nasdaq, NYSE, NYSE American, NYSE Arca and Cboe BZX are uncovered."),
            (None, "US prices cover the provider's public sample only."),
        }
        ca = {
            ("XTSE", "XTSE directory TOR unavailable (HTTP 503)."),
            ("XCNQ", "CSEListed venue closes unavailable (HTTP 503)."),
            (None, "CSEOther venue closes unavailable (HTTP 503)."),
            (None, "No Canadian split-verified daily history."),
            (None, "CSE prices for other-listed issues describe only trading on the CSE."),
            (None, "CSE closes cover matched issues with confirmed trading and lack split adjustments."),
        }
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                snapshot = copy.deepcopy(captured)
                if legacy:
                    del snapshot["scoped_gaps"]
                    snapshot["gaps"].append("Unclassified historical detail.")
                file = self.store_unchecked(snapshot)
                original = file.read_bytes()
                result = load_market(CLOCK, self.archive)
                self.assertEqual(snapshot["gaps"], result["gaps"])
                self.assertEqual(hashlib.sha256(original).hexdigest(), result["snapshot_id"])
                self.assertEqual(original, file.read_bytes())
                for country, expected in (("US", common | us), ("CA", common | ca)):
                    scoped = {(gap["exchange"], gap["message"]) for gap in result["scoped_gaps"]
                              if gap["country"] in (None, country)}
                    self.assertEqual(expected, scoped)
                file.unlink()

    def test_common_failure_and_history_basis_scope(self):
        def issues(url, limit):
            if url == p.CSE_INDEX:
                raise p.SourceError("report index unavailable")
            data = sample_download(url, limit)
            return data.replace(b"2026-12-09,split,2", b"2026-12-09,split,3")
        with patch.object(p, "download", side_effect=issues), patch.object(p, "now", return_value=CLOCK):
            snapshot = p.collect()
        for legacy in (False, True):
            if legacy:
                del snapshot["scoped_gaps"]
            file = self.store_unchecked(snapshot)
            rows = load_market(CLOCK, self.archive)["scoped_gaps"]
            self.assertIn({"country": "US", "exchange": "XNAS",
                           "message": "Unreconciled split basis on 2026-12-08."}, rows)
            self.assertIn({"country": "CA", "exchange": None,
                           "message": "CSE venue close unavailable (report index unavailable)."}, rows)
            file.unlink()
        missing = load_market(CLOCK, self.archive)
        self.assertEqual([{"country": None, "exchange": None, "message": missing["gaps"][0]}],
                         missing["scoped_gaps"])

    def test_reject_mismatched_gap_scope(self):
        for invalid in ({"country": "CA", "exchange": "XNYS", "message": "Directory missing."},
                        {"country": None, "exchange": "XTSE", "message": "Directory missing."},
                        {"country": "US", "message": ""}):
            with self.subTest(invalid=invalid):
                snapshot = collect()
                snapshot["scoped_gaps"] = [invalid]
                path = self.store_unchecked(snapshot)
                self.assertEqual("data_failure", load_market(CLOCK, self.archive)["status"])
                path.unlink()

    def test_split_identity_and_venue_observations(self):
        snapshot = collect()
        series, = snapshot["daily_history"]
        self.assertTrue(series["basis"]["verified"])
        self.assertEqual([{"session_date": "2026-12-09", "ratio": "2"}], series["basis"]["splits"])
        self.assertEqual(["50", "52", "53"], [r["close"] for r in series["bars"]])
        markets = {m["exchange"]: m for m in snapshot["markets"]}
        ca, = markets["XCNQ"]["prices"]
        self.assertEqual(("CA-U", "CA.U", "USD"), (ca["symbol"], ca["provider_symbol"], ca["currency"]))
        other, = markets["XTSE"]["prices"]
        self.assertEqual(("XTSE", "XCNQ", "venue_daily_close"), (other["exchange"], other["trading_venue"], other["kind"]))
        self.assertFalse(markets["XTSE"]["listings"][0]["equity_verified"])
        self.assertEqual(["OLD.TO"], markets["XTSE"]["delisted_provider_symbols"])

    def test_price_and_actions_conflict(self):
        def altered(url, limit):
            data = sample_download(url, limit)
            return data.replace(b"2026-12-09,split,2", b"2026-12-09,split,3")
        with patch.object(p, "download", side_effect=altered), patch.object(p, "now", return_value=CLOCK):
            snapshot = p.collect()
        self.assertFalse(snapshot["daily_history"][0]["basis"]["verified"])
        self.assertTrue(any("Unreconciled" in gap for gap in snapshot["gaps"]))

    def test_swapped_issuer_blocks_history(self):
        def swapped(url, limit):
            return sample_download(url, limit).replace(b"EXAMPLE NMS,NASDAQ", b"DIFFERENT ISSUER,NASDAQ")
        with patch.object(p, "download", side_effect=swapped), patch.object(p, "now", return_value=CLOCK):
            snapshot = p.collect()
        self.assertEqual([], snapshot["daily_history"])
        self.assertFalse(any(r["equity_verified"] for m in snapshot["markets"] for r in m["listings"]))

    def test_delisting_vs_missing_or_reused_symbol(self):
        before = collect()
        now = copy.deepcopy(before)
        first = now["markets"][0]
        removed = first["listings"].pop()["provider_symbol"]
        first["listings"][0]["name"] = "New issuer using this symbol"
        compare(before, now)
        self.assertEqual([removed], first["changes"]["missing_unconfirmed"])
        self.assertEqual(1, len(first["changes"]["changed_identity"]))
        first["delisted_provider_symbols"].append(removed)
        compare(before, now)
        self.assertEqual([removed], first["changes"]["provider_marked_delisted"])
        first["directory_complete"] = False
        compare(before, now)
        self.assertIsNone(first["changes"])


if __name__ == "__main__":
    unittest.main()
