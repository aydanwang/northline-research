"""Synthetic, offline EDGAR payloads. Values here are fixture data only."""

import contextlib
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from northline import filings


ORIGINAL = "0000000079-25-000011"
AMENDMENT = "0000000079-25-000019"
FIRST = datetime(2025, 3, 10, 12, tzinfo=timezone.utc)
SECOND = FIRST + timedelta(days=11)
END = "2024-12-31"
CIK = "0000000079"


def observation(accession, form, value, start="2024-01-01", end=END):
    return {"accn": accession, "form": form, "start": start, "end": end, "val": value}


def payloads():
    mapping = {"fields": ["cik", "name", "ticker", "exchange"], "data": [
        [1, "Other listed", "YY", "Nasdaq"], [2, "Unlisted", "A", "OTC"],
        [79, "Fixture Corp", "BX", "NYSE"]]}
    submissions = {"cik": CIK, "name": "Fixture Corp", "tickers": ["BX"],
                   "exchanges": ["NYSE"], "filings": {"recent": {
                       "form": ["10-K/A", "10-K"], "reportDate": [END, END],
                       "accessionNumber": [AMENDMENT, ORIGINAL],
                       "acceptanceDateTime": [SECOND.isoformat(), FIRST.isoformat()]}}}
    frame = {"taxonomy": "us-gaap", "tag": "NetIncomeLoss", "uom": "USD", "ccp": "CY2024",
             "data": [{"cik": 1, "loc": "CA-ON", "val": 1},
                      {"cik": 80, "loc": "US-NY", "val": 100},
                      {"cik": 79, "loc": "US-NY", "val": -250}]}
    data = {filings.MAPPING: mapping,
            f"{filings.DATA}/submissions/CIK{CIK}.json": submissions,
            f"{filings.DATA}/api/xbrl/frames/us-gaap/NetIncomeLoss/USD/CY2024.json": frame}
    for concept, initial, revised in zip(filings.CONCEPTS, (100, -40), (95, -38)):
        annual = observation(ORIGINAL, "10-K", initial)
        entries = [annual, annual, observation(AMENDMENT, "10-K/A", revised),
                   observation(ORIGINAL, "10-K", 1234, start="2024-10-01"),
                   observation(ORIGINAL, "10-K", 1111, start="2023-01-01", end="2023-12-31"),
                   observation("0000000079-24-000018", "10-K", 2222)]
        url = f"{filings.DATA}/api/xbrl/companyconcept/CIK{CIK}/us-gaap/{concept}.json"
        data[url] = {"cik": 79, "taxonomy": "us-gaap", "tag": concept, "units": {
            "USD": entries, "CAD": [observation(ORIGINAL, "10-K", 9675)]}}
    return data


class FilingArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.archive = Path(folder.name)
        self.responses = payloads()
        self.requests = []

    def capture(self, at, universe="listing-map"):
        def serve(request, timeout):
            self.assertEqual(timeout, 15)
            self.assertIn("contact.example", request.get_header("User-agent"))
            self.requests.append(request.full_url)
            response = self.responses[request.full_url]
            if isinstance(response, Exception):
                raise response
            if isinstance(response, bytes):
                return BytesIO(response)
            return BytesIO(json.dumps(response).encode())

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(filings, "_now", return_value=at))
            sleep = stack.enter_context(patch.object(filings.time, "sleep"))
            opener = stack.enter_context(patch.object(filings, "build_opener"))
            opener.return_value.open.side_effect = serve
            self.requests.clear()
            result = filings.refresh(self.archive, "https://contact.example", universe)
            self.assertLessEqual(len(self.requests), filings.REQUEST_LIMIT)
            self.assertEqual(sleep.call_count, len(self.requests))
        return result

    def test_annual_facts_and_independent_identity_with_raw_provenance(self):
        result = self.capture(FIRST)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(self.requests), 4)
        income, operating_cash = result["facts"]
        self.assertEqual(income, {
            "cik": CIK, "issuer": "Fixture Corp", "ticker": "BX", "exchange": "NYSE",
            "taxonomy": "us-gaap", "concept": "NetIncomeLoss", "unit": "USD", "value": 100,
            "period_start": "2024-01-01", "period_end": END, "form": "10-K",
            "accession": ORIGINAL, "accepted_at": FIRST.isoformat(), "observed_at": FIRST.isoformat(),
            "source_url": f"https://www.sec.gov/Archives/edgar/data/79/{ORIGINAL}-index.html"})
        self.assertEqual((operating_cash["concept"], operating_cash["value"]), (filings.CONCEPTS[1], -40))
        path = self.archive / FIRST.strftime(filings.STAMP_FORMAT)
        raw = path / "raw"
        sources = json.loads((raw / "sources.json").read_text())
        self.assertEqual([s["url"] for s in sources], self.requests)
        self.assertTrue(all(s["received_at"] == FIRST.isoformat() for s in sources))
        for source in sources:
            self.assertEqual((raw / (source["name"] + ".json")).read_bytes(),
                             json.dumps(self.responses[source["url"]]).encode())
        self.assertTrue((path / "normalized" / "filings.json").is_file())
        self.assertEqual(filings.load_filings(FIRST, self.archive), result)

    def test_late_report_and_amendment_available_only_after_actual_capture(self):
        pre_report = FIRST - timedelta(hours=1)
        self.assertEqual(self.capture(pre_report)["status"], "unavailable")
        first_seen = FIRST + timedelta(days=3)
        revised_seen = SECOND + timedelta(days=2)
        self.capture(first_seen)
        revised = self.capture(revised_seen)
        for cutoff in (datetime(2024, 12, 31, tzinfo=timezone.utc), pre_report, FIRST,
                       first_seen - timedelta(microseconds=1)):
            self.assertFalse(filings.load_filings(cutoff, self.archive)["facts"])
        for cutoff in (first_seen, SECOND, revised_seen - timedelta(microseconds=1)):
            original = filings.load_filings(cutoff, self.archive)["facts"][0]
            self.assertEqual((original["value"], original["accession"]), (100, ORIGINAL))
        self.assertEqual(filings.load_filings(revised_seen, self.archive), revised)
        self.assertEqual((revised["facts"][0]["value"], revised["facts"][0]["accession"]), (95, AMENDMENT))
        self.assertEqual(revised["facts"][0]["observed_at"], revised_seen.isoformat())

    def test_same_accession_provider_revision_preserves_both_vintages(self):
        self.capture(FIRST)
        url = self.requests[2]
        self.responses[url]["units"]["USD"] = [observation(ORIGINAL, "10-K", 87)]
        self.capture(FIRST + timedelta(days=1))
        self.assertEqual(filings.load_filings(FIRST, self.archive)["facts"][0]["value"], 100)
        self.assertEqual(filings.load_filings(FIRST + timedelta(days=1), self.archive)["facts"][0]["value"], 87)

    def test_frame_uses_lowest_us_cik_and_official_submissions_mapping(self):
        result = self.capture(FIRST, "annual-frame")
        self.assertTrue(self.requests[0].endswith("/CY2024.json"))
        self.assertEqual(result["facts"][0]["cik"], CIK)
        self.assertEqual(result["facts"][0]["ticker"], "BX")

    def test_later_amendment_to_older_year_does_not_replace_newer_annual(self):
        recent = self.responses[f"{filings.DATA}/submissions/CIK{CIK}.json"]["filings"]["recent"]
        recent["reportDate"][0] = "2023-12-31"
        self.assertEqual(self.capture(SECOND)["facts"][0]["accession"], ORIGINAL)

    def test_conflicts_wrong_currency_and_amendment_with_no_facts_are_gaps(self):
        self.capture(FIRST)
        first, second = self.requests[-2:]
        self.responses[first]["units"]["USD"].append(observation(ORIGINAL, "10-K", 99))
        del self.responses[second]["units"]["USD"]
        bad = self.capture(FIRST + timedelta(hours=1))
        self.assertEqual((bad["status"], bad["facts"]), ("unavailable", []))
        self.assertIn("unambiguous annual USD", " ".join(bad["gaps"]))
        self.responses[first]["units"]["USD"] = [observation(ORIGINAL, "10-K", 100)]
        self.assertFalse(self.capture(SECOND)["facts"])

    def test_provider_denial_stops_requests_and_does_not_substitute_old_success(self):
        self.capture(FIRST)
        self.responses[filings.MAPPING] = HTTPError(filings.MAPPING, 403, "Forbidden", {}, BytesIO())
        failure = self.capture(SECOND)
        self.assertEqual(self.requests, [filings.MAPPING])
        self.assertIn("HTTP 403", " ".join(failure["gaps"]))
        self.assertEqual(filings.load_filings(SECOND, self.archive), failure)
        self.assertTrue(filings.load_filings(FIRST, self.archive)["facts"])

    def test_one_missing_concept_allows_the_other_and_limit_stops_before_request(self):
        self.capture(FIRST)
        url = self.requests[2]
        self.responses[url] = HTTPError(url, 404, "Missing", {}, BytesIO())
        result = self.capture(SECOND)
        self.assertEqual([f["concept"] for f in result["facts"]], [filings.CONCEPTS[1]])
        self.assertIn("HTTP 404", " ".join(result["gaps"]))
        with patch.object(filings, "SNAPSHOT_LIMIT", 2), self.assertRaisesRegex(ValueError, "limit"):
            self.capture(SECOND + timedelta(days=1))
        self.assertEqual(self.requests, [])

    def test_remapped_symbol_and_oversize_response_fail_closed(self):
        self.responses[f"{filings.DATA}/submissions/CIK{CIK}.json"]["tickers"] = ["XX"]
        self.assertFalse(self.capture(FIRST)["facts"])
        self.assertEqual(len(self.requests), 2)
        self.responses[filings.MAPPING] = b"X" * 65
        with patch.object(filings, "BYTE_LIMIT", 64):
            self.assertIn("byte limit", " ".join(self.capture(SECOND)["gaps"]))
        self.assertEqual(self.requests, [filings.MAPPING])

    def test_missing_or_corrupt_archive_and_naive_cutoff(self):
        self.assertEqual(filings.load_filings(FIRST, self.archive / "missing")["status"], "unavailable")
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            filings.load_filings(FIRST.replace(tzinfo=None), self.archive)
        self.capture(FIRST)
        path = next(self.archive.glob("*/normalized/filings.json"))
        snapshot = json.loads(path.read_text())
        snapshot["facts"][0]["accepted_at"] = SECOND.isoformat()
        path.write_text(json.dumps(snapshot))
        self.assertFalse(filings.load_filings(SECOND, self.archive)["facts"])


if __name__ == "__main__":
    unittest.main()
