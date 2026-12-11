"""Offline packet checks. All issuer, security, price and filing inputs are fixtures."""

import copy
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from northline.evidence_packets import build_packets
from northline.filings import CONCEPTS, SCOPE
from northline.market import load_market, refresh
from northline.market import providers
from tests.test_market import CLOCK, sample_download


FIGI = "BBG000000007"
CIK = "0000000017"
ACCESSION = "0000000042-26-000001"  # A filing agent's prefix can differ from the issuer CIK.
SESSIONS = {
    "US": {"open": True, "calendar": "XNYS", "previous_close": "2026-12-10T21:00:00+00:00"},
    "CA": {"open": True, "calendar": "XTSE", "previous_close": "2026-12-10T21:00:00+00:00"},
}


def filings():
    common = {
        "cik": CIK, "ticker": "DEMO", "issuer": "EXAMPLE NMS.", "exchange": "Nasdaq",
        "taxonomy": "us-gaap", "unit": "USD", "form": "10-K", "accession": ACCESSION,
        "source_url": f"https://www.sec.gov/Archives/edgar/data/17/{ACCESSION}-index.html",
        "period_start": "2025-01-01", "period_end": "2025-12-31",
        "accepted_at": "2026-02-27T21:15:00+00:00", "observed_at": CLOCK.isoformat(),
    }
    return {"status": "partial", "gaps": [SCOPE], "facts": [
        dict(common, concept=concept, value=value) for concept, value in zip(CONCEPTS, (-1357, 2468))
    ]}


class EvidencePacketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def download(url, limit):
            return sample_download(url, limit).replace(b"FIGI-NMS", FIGI.encode())

        with tempfile.TemporaryDirectory() as temp, patch.object(providers, "download", download), \
                patch.object(providers, "now", return_value=CLOCK), patch("northline.market.now", return_value=CLOCK):
            refresh(Path(temp))
            cls.market = load_market(CLOCK, Path(temp))
        assert cls.market["status"] == "partial"

    def packets(self, **overrides):
        inputs = dict(as_of=CLOCK, market=self.market, filings=filings(), sessions=SESSIONS,
                      countries={"US", "CA"})
        return build_packets(**dict(inputs, **overrides))

    def test_packet_includes_only_filing_facts_and_separate_traceable_close(self):
        diagnostics = []
        packet, = self.packets(gaps=diagnostics)
        self.assertEqual(packet["identity"], "XNAS DEMO (Example NMS, USD)")
        self.assertEqual(packet["security"]["cik"], CIK)
        self.assertEqual(packet["security"]["composite_figi"], FIGI)
        self.assertEqual(packet["security"]["sec_exchange"], "Nasdaq")
        self.assertEqual(packet["market"]["snapshot_id"], self.market["snapshot_id"])
        self.assertEqual(packet["market"]["session_date"], "2026-12-10")
        self.assertEqual(packet["market"]["close"], "53")
        self.assertEqual(packet["market"]["adjustment"], "unadjusted")
        self.assertIn("ticker=DEMO", packet["market"]["source_url"])
        self.assertEqual(packet["concepts"], {"F1": CONCEPTS[0], "F2": CONCEPTS[1]})
        for key, text in packet["facts"].items():
            for required in [packet["concepts"][key], "USD", "2025-01-01 through 2025-12-31", ACCESSION,
                             "accepted 2026-02-27", "observed 2026-12-11", "https://www.sec.gov/Archives/"]:
                self.assertIn(required, text)
            self.assertNotRegex(packet["descriptions"][key], r"\d|DEMO|Example|free cash flow")
        self.assertIn("-1,357 USD", packet["facts"]["F1"])
        self.assertIn("2,468 USD", packet["facts"]["F2"])
        self.assertEqual([*packet["facts"]], [*packet["descriptions"]])
        self.assertIn("Canadian listings", diagnostics[0])
        reorder = filings()
        reorder["facts"].reverse()
        self.assertEqual([packet], self.packets(filings=reorder, countries={"US"}))

    def test_missing_fact_and_amended_fact_are_distinguishable(self):
        amendment = filings()
        amendment["facts"].pop(0)
        amendment["gaps"].append(f"{CONCEPTS[0]}: HTTP 404 from SEC.")
        amendment["facts"][0]["form"] = "10-K/A"
        diagnostics = []
        packet, = self.packets(filings=amendment, gaps=diagnostics)
        self.assertEqual(packet["concepts"], {"F1": CONCEPTS[1]})
        self.assertIn("10-K/A", packet["facts"]["F1"])
        self.assertTrue(any(CONCEPTS[0] in message for message in diagnostics))

    def test_eligibility_scope_and_status(self):
        for countries, us_open in [({"CA"}, True), (set(), True), ({"US"}, False), ({"US", "CA"}, False)]:
            with self.subTest(countries=countries, us_open=us_open):
                sessions = copy.deepcopy(SESSIONS)
                sessions["US"]["open"] = us_open
                self.assertEqual([], self.packets(sessions=sessions, countries=countries))
        self.assertEqual([], self.packets(filings={"status": "unavailable", "facts": [], "gaps": []}))
        self.assertEqual([], self.packets(filings=None))
        self.assertEqual([], self.packets(sessions={}))
        self.assertEqual([], self.packets(market=dict(self.market, status="data_failure")))
        self.assertEqual([], self.packets(market=dict(self.market, kind="synthetic_replay")))
        self.assertEqual([], self.packets(filings=dict(filings(), synthetic=True)))

    def test_market_requires_directory_issue_metadata_and_independent_coverage(self):
        for change in ["no directory", "no coverage", "seeded", "metadata", "FIGI", "ticker", "exchange",
                       "currency", "delisted", "category", "unverified", "sample only", "symbol reuse",
                       "ambiguous FIGI", "changed CIK", "unknown digest"]:
            with self.subTest(change=change):
                market = copy.deepcopy(self.market)
                nas = next(v for v in market["markets"] if v["exchange"] == "XNAS")
                listing = next(r for r in nas["listings"] if r["symbol"] == "DEMO")
                issue = next(s["issue"] for s in market["sources"] if s["source_id"] == "us-identity")
                coverage = next(s for s in market["sources"] if s["source_id"] == "us-coverage")
                if change == "no directory":
                    nas["directory_complete"] = False
                elif change == "no coverage":
                    market["sources"].remove(coverage)
                elif change == "seeded":
                    coverage["url"] += "&ticker=DEMO"
                elif change in {"metadata", "FIGI", "ticker", "exchange", "currency", "delisted", "category"}:
                    field = {"metadata": "name", "FIGI": "figi", "delisted": "isdelisted"}.get(change, change)
                    issue[field] = "different"
                elif change == "unverified":
                    listing["equity_verified"] = False
                elif change == "sample only":
                    listing["equity_verified"] = False
                    market["daily_history"].clear()
                elif change == "symbol reuse":
                    nas["changes"] = {"since": CLOCK.isoformat(), "changed_identity": ["DEMO"]}
                elif change == "ambiguous FIGI":
                    next(r for r in nas["listings"] if r is not listing)["composite_figi"] = FIGI
                elif change == "changed CIK":
                    issue["cik"] = 18
                else:
                    market["snapshot_id"] = None
                self.assertEqual([], self.packets(market=market))

    def test_market_snapshot_source_and_latest_session_cutoff(self):
        for field, value in [("snapshot_at", (CLOCK + timedelta(seconds=1)).isoformat()),
                             ("snapshot_at", (CLOCK - timedelta(days=3)).isoformat()),
                             ("snapshot_id", "not a digest")]:
            with self.subTest(field=field, value=value):
                self.assertEqual([], self.packets(market=dict(self.market, **{field: value})))
        for previous in ["2026-12-09T21:00:00Z", "2026-12-11T21:00:00Z"]:
            sessions = copy.deepcopy(SESSIONS)
            sessions["US"]["previous_close"] = previous
            self.assertEqual([], self.packets(sessions=sessions))
        market = copy.deepcopy(self.market)
        series, = market["daily_history"]
        series["bars"][-1]["close_unadjusted"] = "123"
        self.assertEqual([], self.packets(market=market))

    def test_verified_filing_selection_tracks_same_issue_across_different_market_captures(self):
        selected = {
            "name": "Example NMS.", "ticker": "DEMO", "mic": "XNAS", "currency": "USD",
            "composite_figi": FIGI, "session_date": "2026-12-09", "close": "52.00",
            "price_available_at": "2026-12-10T12:00:00+00:00", "snapshot_at": "2026-12-10T12:01:00+00:00",
            "snapshot_id": "c" * 64,
        }
        data = dict(filings(), market_issue=selected)
        packet, = self.packets(filings=data)
        self.assertEqual(selected, packet["filing_market"])
        self.assertNotEqual(packet["market"]["snapshot_id"], selected["snapshot_id"])
        for edits in [dict(composite_figi="BBG000000016"), dict(name="Different Issuer"), dict(ticker="OTH"),
                      dict(mic="XNYS"), dict(currency="CAD"), dict(snapshot_id="unavailable"),
                      dict(snapshot_at=(CLOCK + timedelta(seconds=1)).isoformat()),
                      dict(price_available_at=CLOCK.isoformat()), dict(snapshot_id=self.market["snapshot_id"])]:
            with self.subTest(edits=edits):
                self.assertEqual([], self.packets(filings=dict(data, market_issue=dict(selected, **edits))))
        selected.update(snapshot_id=self.market["snapshot_id"], snapshot_at=CLOCK.isoformat(),
                        price_available_at=CLOCK.isoformat(), session_date="2026-12-10", close="53")
        self.assertEqual(selected, self.packets(filings=data)[0]["filing_market"])

    def test_corresponding_but_malformed_provider_identifiers_do_not_verify_an_issue(self):
        market = copy.deepcopy(self.market)
        series, = market["daily_history"]
        venue = next(v for v in market["markets"] if v["exchange"] == series["exchange"])
        listing = next(r for r in venue["listings"] if r["symbol"] == series["symbol"])
        meta = next(s["issue"] for s in market["sources"] if s["source_id"] == "us-identity")
        for invalid in ["000000000000", FIGI[:-1] + "3"]:
            meta["figi"] = listing["composite_figi"] = series["composite_figi"] = invalid
            self.assertEqual([], self.packets(market=market))

    def test_reject_invalid_sec_identity_period_unit_amount_and_provenance(self):
        for field, value in [("issuer", "Example NMS Class B"), ("issuer", "Examplenms"),
                             ("cik", "0" * 10), ("cik", "0000000018"), ("ticker", "DEMB"),
                             ("exchange", "NYSE"), ("source_url", "https://www.sec.gov.example/"),
                             ("unit", "CAD"), ("taxonomy", "ifrs-full"), ("form", "8-K"),
                             ("value", True), ("value", float("nan")), ("concept", "FreeCashFlow"),
                             ("accession", "not-an-accession"), ("period_start", "2025-10-01"),
                             ("accepted_at", "2025-12-01T00:00:00Z"), ("observed_at", "2026-12-05T00:00:00Z"),
                             ("observed_at", (CLOCK + timedelta(microseconds=1)).isoformat()),
                             ("accepted_at", (CLOCK + timedelta(microseconds=1)).isoformat())]:
            with self.subTest(field=field, value=value):
                data = filings()
                data["facts"] = [dict(data["facts"][0], **{field: value})]
                self.assertEqual([], self.packets(filings=data))
        stale = filings()
        for row in stale["facts"]:
            row.update(period_start="2024-01-01", period_end="2024-12-31")
        self.assertEqual([], self.packets(filings=stale))

    def test_reject_duplicate_contradictory_and_mixed_filing_versions(self):
        for changes in [{}, {"value": -1358}, {"form": "10-K/A"}, {"cik": "0000000018"},
                        {"issuer": "Different Corp"}, {"accepted_at": "2026-04-01T12:00:00Z"},
                        {"accession": "0000000042-26-000002"}]:
            with self.subTest(changes=changes):
                data = filings()
                data["facts"][1] = dict(data["facts"][0], **changes)
                diagnostics = []
                self.assertEqual([], self.packets(filings=data, gaps=diagnostics))
                self.assertRegex(diagnostics[-1], "contradictory|disagree")
        too_many = filings()
        too_many["facts"] *= 3
        self.assertEqual([], self.packets(filings=too_many))
        upstream = filings()
        upstream["facts"].pop()
        upstream["gaps"].append(f"{CONCEPTS[1]}: expected one unambiguous annual USD value.")
        self.assertEqual([], self.packets(filings=upstream))


if __name__ == "__main__":
    unittest.main()
