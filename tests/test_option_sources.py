import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from northline.option_sources import option_sources
from northline.rules import instant


ROOT = Path(__file__).resolve().parents[1]
BOOK = json.loads((ROOT / "data/rules/options.json").read_text(encoding="utf-8"))
COMPLETE = instant("2026-12-11T20:36:58.994816Z")
TICK = timedelta(microseconds=1)


class OptionSourceTests(unittest.TestCase):
    def test_no_backdating_to_original_commentary_or_equity_audit(self):
        for stamp in ("2024-07-22T23:59:59Z", "2026-11-04T23:59:59Z",
                      "2026-12-11T08:55:00-05:00", "2026-12-11T20:36:22.021699Z"):
            with self.subTest(stamp=stamp):
                self.assertEqual(option_sources(instant(stamp)), {})

    def test_each_publication_appears_at_its_own_verification(self):
        expected = {}
        for row in sorted(BOOK["sources"], key=lambda s: instant(s["verified_at"])):
            known = instant(row["verified_at"])
            with self.subTest(lesson=row["id"]):
                self.assertLess(instant(row["published_at"]), known)
                self.assertEqual(option_sources(known - TICK), expected)
                expected[row["id"]] = row
                self.assertEqual(option_sources(known.astimezone(ZoneInfo("America/New_York"))), expected)
        self.assertEqual(option_sources(COMPLETE), expected)
        self.assertEqual(set(expected), {f"P0{i}" for i in range(30, 37)})
        self.assertEqual(option_sources(COMPLETE + timedelta(days=1)), expected)

    def test_publication_gate_revisions_and_late_discovery_in_any_file_order(self):
        first = dict(id="P031", published_at="2026-12-01T14:00:00Z",
                     verified_at="2026-12-01T09:01:00-05:00", summary="Initial")
        update = dict(first, verified_at="2026-12-02T14:00:00Z", summary="Revised")
        later = dict(first, published_at="2026-12-03T14:00:00Z", summary="Later")
        old = dict(first, verified_at="2026-12-04T14:00:00Z", summary="Older publication")
        for rows in ([later, first, old, update], [update, old, first, later]):
            with patch("northline.option_sources._RULEBOOK") as path:
                path.read_text.return_value = json.dumps({"sources": rows})
                revision = instant(update["verified_at"])
                publication = instant(later["published_at"])
                self.assertEqual(option_sources(revision - TICK), {"P031": first})
                self.assertEqual(option_sources(revision), {"P031": update})
                self.assertEqual(option_sources(publication - TICK), {"P031": update})
                self.assertEqual(option_sources(publication), {"P031": later})
                self.assertEqual(option_sources(instant(old["verified_at"])), {"P031": later})

    def test_equal_version_conflicts_stop_at_disclosure(self):
        first = BOOK["sources"][0]
        instant_known = instant(first["verified_at"])
        with patch("northline.option_sources._RULEBOOK") as path:
            path.read_text.return_value = json.dumps({
                "sources": [first, dict(first, summary="Contradictory revision")]
            })
            self.assertEqual(option_sources(instant_known - TICK), {})
            with self.assertRaisesRegex(ValueError, first["id"]):
                option_sources(instant_known)

    def test_require_aware_instants_and_isolate_returned_values(self):
        for value in (None, "2026-12-11", datetime(2026, 11, 1, 1, 30)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                option_sources(value)
        result = option_sources(COMPLETE)
        result["P033"]["locators"].clear()
        result["P035"]["facts"]["vix"]["value"] = 0
        again = option_sources(COMPLETE)
        self.assertTrue(again["P033"]["locators"])
        self.assertEqual(again["P035"]["facts"]["vix"]["value"], 20)

    def test_provenance_and_neutral_attribution(self):
        inventory = json.loads((ROOT / "references/reading-index.json").read_text(encoding="utf-8"))
        ids = {entry["id"] for entry in inventory["entries"]}
        for row in BOOK["sources"] + BOOK["cross_checks"]:
            with self.subTest(lesson=row["id"], version=row["version"]):
                self.assertIn(row["id"], ids)
                self.assertRegex(row["url"], r"^https://www\.blossomsocial\.com/posts/POST-\d+-[\w-]+$")
                for field in ("redirect_target_sha256", "text_sha256"):
                    self.assertRegex(row[field], r"^[a-f0-9]{64}$")
                self.assertTrue(row["locators"])
                for locator in row["locators"]:
                    self.assertRegex(locator["section"], r"¶\d+")
                    self.assertTrue(locator["summary"])
        selected = option_sources(COMPLETE)
        for row in selected.values():
            for field in ("title", "summary", "facts", "missing"):
                self.assertTrue(row[field])
        equity = json.loads((ROOT / "data/rules/equity.json").read_text(encoding="utf-8"))
        previous = next(row for row in equity["sources"] if row["index_id"] == "P030")
        for field in ("url", "published_at", "text_sha256", "redirect_target_sha256"):
            self.assertEqual(selected["P030"][field], previous[field])
        self.assertGreater(instant(selected["P030"]["verified_at"]), instant(previous["verified_at"]))

    def test_distinct_entry_preferences_and_position_constraints(self):
        facts = {key: row["facts"] for key, row in option_sources(COMPLETE).items()}
        for key, op, side in (("P033", "<", "pay"), ("P034", "<", "pay"),
                              ("P035", ">", "receive"), ("P036", ">", "receive")):
            self.assertEqual(facts[key]["vix"], {"operator": op, "value": 20})
            self.assertEqual(facts[key]["premium"], side)
            self.assertTrue(facts[key]["patterns"])
        self.assertFalse(facts["P031"]["uncovered_calls_allowed"])
        self.assertEqual(facts["P031"]["initial_max_contracts"], 2)
        self.assertEqual(facts["P031"]["minimum_completed_observations"], 20)
        guidance = facts["P031"]["profit_taking_guidance"]
        self.assertEqual(guidance["approximate_gain_percent"], [15, 20])
        self.assertEqual(guidance["alternative"], "recover_outlay_if_thesis_intact")
        self.assertEqual(facts["P032"]["standard_shares_per_contract"], 100)
        self.assertEqual(facts["P033"]["paper_trades"], 20)
        self.assertTrue(facts["P034"]["hedge_requires_existing_shares"])
        self.assertEqual(facts["P035"]["cash_required"], "strike × 100 × contracts")
        self.assertEqual(facts["P036"]["continuous_shares_per_contract"], 100)
        self.assertFalse(facts["P036"]["uncovered_calls_allowed"])
        self.assertEqual(facts["P036"]["implied_volatility_preference"], "high_and_turning_down")
