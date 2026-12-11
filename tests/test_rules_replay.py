import hashlib
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from northline.replay import replay, replay_synthetic
from northline.rules import _rulebook, eligibility, instant, oversold_exit, rule_state, source_versions


MORNING = instant("2026-12-10T08:55:00-05:00")
ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "rules" / "morning.json"


class RuleStateTests(unittest.TestCase):
    def test_observation_cutoff_is_inclusive_and_never_backdates_a_repost(self):
        sources = _rulebook()["sources"]
        self.assertGreaterEqual(len({s["id"] for s in sources}), 3)
        tick = timedelta(microseconds=1)
        for source in sources:
            known = max(instant(source["verified_at"]), instant(source["published_at"]))
            with self.subTest(source=source["id"]):
                before = {s["text_sha256"] for s in source_versions(known - tick)}
                after = {s["text_sha256"] for s in source_versions(known)}
                self.assertNotIn(source["text_sha256"], before)
                self.assertIn(source["text_sha256"], after)
                self.assertIn(source["url"], rule_state(known)["sources"])
                self.assertEqual(rule_state(known)["status"], "calibration")

    def test_context_only_source_is_cited_without_adding_eligibility_conditions(self):
        context = next(s for s in _rulebook()["sources"] if s["id"] == "business-and-trend-context")
        known = instant(context["verified_at"])
        before = rule_state(known - timedelta(microseconds=1))
        after = rule_state(known)
        self.assertEqual(set(after["sources"]) - set(before["sources"]), {context["url"]})
        self.assertEqual(after["reasons"], before["reasons"])
        with patch("northline.rules._rulebook", return_value={"sources": [context]}):
            self.assertEqual(rule_state(known)["sources"], [context["url"]])
            self.assertIn("context", rule_state(known)["reasons"][0])
            for action in ("entry", "add"):
                self.assertFalse(eligibility(known, action)["eligible"])

    def test_each_entry_setup_first_appears_at_its_own_verification(self):
        commissioning = instant("2026-12-11T01:45:00-05:00")
        self.assertNotIn("entry_conditions", rule_state(commissioning))
        for decision in replay(commissioning)["decisions"]:
            self.assertNotIn("entry_conditions", decision)

        pages = _rulebook()["sources"]
        for source_id, evidence in [("P020", "Form 13F"), ("P048", "resistance")]:
            with self.subTest(source_id=source_id):
                source = next(s for s in pages if s["id"] == source_id)
                known = instant(source["verified_at"])
                before = rule_state(known - timedelta(microseconds=1))
                after = rule_state(known)
                added = set(after["entry_conditions"]) - set(before.get("entry_conditions", []))
                self.assertEqual(len(added), 1)
                condition = added.pop()
                self.assertTrue(condition.startswith(f"{source_id} — "))
                self.assertIn(evidence, condition)
                self.assertIn("cutoff", condition)
                self.assertNotIn(source["url"], before["sources"])
                self.assertIn(source["url"], after["sources"])
                entry, add = replay(known)["decisions"]
                self.assertEqual(entry["entry_conditions"], after["entry_conditions"])
                self.assertNotIn("entry_conditions", add)
                self.assertFalse(entry["eligible"])
                self.assertFalse(add["eligible"])

    def test_commissioning_and_pilot_rule_replays_retain_their_bytes(self):
        # Digests of the CLI output at the two brief cutoffs before E011 verification.
        for cutoff, expected in [
            ("2026-12-11T01:45:00-05:00", "bf19f5c87b9533430cff00643e028fe8298716929125500aa2178a375073401d"),
            ("2026-12-11T02:10:21-05:00", "d9b81f4085b3d6e4fb567da105c8cad1d69bb0d800e2867c570e54b17db600fb"),
        ]:
            with self.subTest(cutoff=cutoff):
                output = subprocess.check_output(
                    [sys.executable, "-m", "northline.replay", "--as-of", cutoff], cwd=ROOT
                )
                self.assertEqual(hashlib.sha256(output).hexdigest(), expected)

    def test_five_teachings_and_addition_first_appear_at_e011_verification(self):
        known = instant("2026-12-11T07:18:05.981373Z")
        before = rule_state(known - timedelta(microseconds=1))
        self.assertTrue({"teaching_sources", "teaching_urls", "add_conditions"}.isdisjoint(before))
        after = rule_state(known)
        index = json.loads((ROOT / "references" / "reading-index.json").read_text(encoding="utf-8"))
        urls = index["verified_public_pages"]
        ids = {"P009", "P020", "P030", "P048", "E011"}
        self.assertEqual(after["teaching_urls"], {i: urls[i] for i in ids})
        summaries = after["teaching_sources"]
        self.assertEqual(summaries.keys(), ids)
        for source_id, term in [
            ("P009", "RSI"), ("P020", "13F"), ("P030", "free cash flow"),
            ("P048", "earnings"), ("E011", "existing position"),
        ]:
            self.assertIn(term, summaries[source_id])
        self.assertEqual(set(after["sources"]) - set(before["sources"]), {urls["E011"]})
        self.assertEqual(after["entry_conditions"], before["entry_conditions"])
        self.assertEqual(len(after["add_conditions"]), 1)
        self.assertTrue(after["add_conditions"][0].startswith("E011 — "))
        entry, add = replay(known)["decisions"]
        self.assertEqual(entry["entry_conditions"], after["entry_conditions"])
        self.assertNotIn("add_conditions", entry)
        self.assertEqual(add["add_conditions"], after["add_conditions"])
        self.assertNotIn("entry_conditions", add)
        add_questions = {question for question in after["reasons"] if "E011" in question}
        self.assertTrue(add_questions)
        self.assertTrue(add_questions.issubset(add["reasons"]))
        self.assertTrue(add_questions.isdisjoint(entry["reasons"]))
        for decision in (entry, add):
            self.assertEqual(decision["status"], "calibration")
            self.assertFalse(decision["eligible"])

    def test_supplemental_context_cannot_substitute_for_an_index_teaching(self):
        pages = _rulebook()["sources"]
        cutoff = instant("2026-12-12T00:00:00Z")
        for missing in ("P009", "P020", "P030", "P048", "E011", "P037"):
            retained = [source for source in pages if source["index_id"] != missing]
            with self.subTest(missing=missing):
                with patch("northline.rules._rulebook", return_value={"sources": retained}):
                    state = rule_state(cutoff)
                self.assertEqual("teaching_sources" in state, missing == "P037")
                self.assertEqual("teaching_urls" in state, missing == "P037")

    def test_new_source_version_and_its_question_start_at_verification(self):
        first = next(s for s in _rulebook()["sources"] if s["id"] == "P020")
        others = [s for s in _rulebook()["sources"] if s["id"] != first["id"]]
        changed = dict(first, verified_at="2026-12-14T16:00:00Z", text_sha256="a" * 64,
                       questions=[{"question": "Fictional revision?"}],
                       teaching_summary="Fictional revised summary.", url="https://example.org/revision",
                       entry_conditions=["Fictional revised condition."])
        with patch("northline.rules._rulebook", return_value={"sources": [changed, *others, first]}):
            before, after = (instant(s) for s in ("2026-12-14T15:59:59Z", changed["verified_at"]))
            self.assertNotIn("Fictional revision?", rule_state(before)["reasons"])
            revised_condition = "P020 — Fictional revised condition."
            self.assertNotIn(revised_condition, rule_state(before)["entry_conditions"])
            before_conditions = set(rule_state(before)["entry_conditions"])
            after_conditions = set(rule_state(after)["entry_conditions"])
            self.assertEqual(after_conditions - before_conditions, {revised_condition})
            self.assertEqual(before_conditions - after_conditions,
                             {f"P020 — {condition}" for condition in first["entry_conditions"]})
            unchanged = {s["id"]: s["text_sha256"] for s in others}
            for cutoff, version in [(before, first), (after, changed)]:
                hashes = {s["id"]: s["text_sha256"] for s in source_versions(cutoff)}
                self.assertEqual(hashes, {**unchanged, first["id"]: version["text_sha256"]})
                state = rule_state(cutoff)
                self.assertEqual(state["teaching_sources"]["P020"], version["teaching_summary"])
                self.assertEqual(state["teaching_urls"]["P020"], version["url"])
            remaining = [q["question"] for s in others for q in s["questions"]]
            self.assertCountEqual(rule_state(after)["reasons"], [*remaining, "Fictional revision?"])
            self.assertFalse(eligibility(after, "entry")["eligible"])

    def test_live_entry_and_add_remain_in_calibration(self):
        for cutoff in (MORNING, instant("2026-12-11T08:55:00-05:00")):
            snapshot = replay(cutoff)
            self.assertEqual(snapshot["kind"], "rule_replay")
            self.assertEqual([d["action"] for d in snapshot["decisions"]], ["entry", "add"])
            for decision in snapshot["decisions"]:
                self.assertFalse(decision["eligible"])
                self.assertEqual(decision["status"], "calibration")
                self.assertTrue(decision["reasons"])
        with self.assertRaises(ValueError):
            eligibility(MORNING, "unknown")
        with self.assertRaises(ValueError):
            replay(datetime(2026, 11, 1, 1, 30))

    def test_chart_exercise_only_recognizes_unambiguous_direction(self):
        for previous, current, expected in [
            (29, 31, "support"), (31, 29, "oppose"), (28, 29, "oppose"),
            (31, 40, "oppose"), (30, 31, "unknown"), (29, 30, "unknown"),
            (None, 46, "unknown"), (True, 32, "unknown"), (29, "34", "unknown"),
            (-1, 43, "unknown"), (5, 105, "unknown"), (20, float("nan"), "unknown"),
        ]:
            with self.subTest(previous=previous, current=current):
                self.assertEqual(oversold_exit(previous, current), expected)


class SyntheticReplayTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def results(self, cutoff=MORNING):
        return {
            (c["listing_id"], c["action"]): c
            for c in replay_synthetic(cutoff, self.fixture)["cases"]
        }

    def entry(self, cutoff=MORNING):
        return self.results(cutoff)["FICT-01", "entry"]

    def test_morning_qualifier_near_miss_and_add(self):
        cases = self.results()
        self.assertEqual(cases["FICT-01", "entry"]["fixture_outcome"], "qualifies")
        self.assertEqual(cases["FICT-02", "entry"]["fixture_outcome"], "blocked")
        self.assertEqual(cases["FICT-02", "entry"]["checks"]["chart_exercise"]["status"], "oppose")
        self.assertEqual(cases["FICT-01", "add"]["checks"]["add_review"]["status"], "missing")
        self.assertEqual(cases["FICT-01", "add"]["fixture_outcome"], "blocked")
        entry_review = next(r for r in self.fixture["evidence"] if r["check"] == "entry_review")
        self.fixture["evidence"].append(dict(entry_review, check="add_review",
                                            origin="fixture-paper-register", locator="position/01"))
        self.assertEqual(self.results()["FICT-01", "add"]["fixture_outcome"], "qualifies")
        self.assertFalse(eligibility(MORNING, "add")["eligible"])

    def test_revision_between_cutoffs_and_delayed_receipt(self):
        revision = self.fixture["evidence"][-1]
        self.assertEqual(self.entry()["fixture_outcome"], "qualifies")
        sent = instant(revision["released_at"])
        self.assertEqual(self.entry(sent)["fixture_outcome"], "qualifies")
        corrected = self.entry(instant(revision["recorded_at"]))
        assessment = corrected["checks"]["earnings_review"]
        self.assertEqual(assessment["status"], "oppose")
        self.assertEqual(assessment["evidence"][0]["locator"], revision["locator"])
        self.assertEqual(corrected["fixture_outcome"], "blocked")
        self.assertNotIn(revision["locator"], json.dumps(self.entry()))

    def test_a_late_revision_of_an_older_period_does_not_replace_the_current_period(self):
        older = dict(self.fixture["evidence"][0], period_end="2026-06-30T23:59:59Z",
                     released_at="2026-12-09T13:00:00Z", recorded_at="2026-12-09T13:01:00Z",
                     finding="oppose")
        self.fixture["evidence"].append(older)
        self.assertEqual(self.entry()["fixture_outcome"], "qualifies")

    def test_conflict_blocks_for_independent_and_tied_versions(self):
        row = self.fixture["evidence"][0]
        for origin in ("fixture-second-filing", row["origin"]):
            with self.subTest(origin=origin):
                self.fixture["evidence"].append(dict(row, origin=origin, finding="oppose"))
                case = self.entry()
                self.assertEqual(case["checks"]["earnings_review"]["status"], "contradictory")
                self.assertEqual(case["fixture_outcome"], "blocked")
                self.fixture["evidence"].pop()

    def test_stale_or_unavailable_data_blocks_without_fallback(self):
        row = self.fixture["evidence"][0]
        row["expires_at"] = MORNING.isoformat()
        self.assertEqual(self.entry()["checks"]["earnings_review"]["status"], "stale")
        row["recorded_at"] = (MORNING + timedelta(seconds=1)).isoformat()
        missing = self.entry()
        self.assertEqual(missing["fixture_outcome"], "blocked")
        self.assertEqual(missing["checks"]["earnings_review"], {"status": "missing", "evidence": []})

    def test_newer_expired_revision_blocks_even_when_original_would_pass(self):
        revision = self.fixture["evidence"][-1]
        revision["expires_at"] = revision["recorded_at"]
        revised = self.entry(instant(revision["recorded_at"]))
        self.assertEqual(revised["checks"]["earnings_review"]["status"], "stale")
        self.assertEqual(revised["fixture_outcome"], "blocked")

    def test_chart_pair_requires_dated_prior_reading(self):
        row = next(r for r in self.fixture["evidence"] if r["check"] == "chart_exercise")
        row["previous_period_end"] = row["period_end"]
        self.assertEqual(self.entry()["checks"]["chart_exercise"]["status"], "unknown")
        self.assertEqual(self.entry()["fixture_outcome"], "blocked")

    def test_distinct_support_for_each_check(self):
        first, second = self.fixture["evidence"][:2]
        second["origin"], second["locator"] = first["origin"], first["locator"]
        case = self.entry()
        self.assertEqual(case["reused_evidence"], [[first["origin"], first["locator"]]])
        self.assertEqual(case["fixture_outcome"], "blocked")

    def test_display_name_order_and_duplicate_evidence_do_not_change_outcomes(self):
        expected = self.results()
        for row in self.fixture["cases"]:
            alternate = row["listing_id"] == "FICT-02"
            row.update(name="Fixture One" if alternate else "Fixture Two",
                       symbol="EXAMPLE-A" if alternate else "EXAMPLE-B")
        self.fixture["cases"].reverse()
        self.fixture["evidence"].append(deepcopy(self.fixture["evidence"][0]))
        self.fixture["evidence"].reverse()
        self.assertEqual(self.results(), expected)

    def test_replay_rejects_ambiguous_times_and_respects_listing_visibility(self):
        self.fixture["cases"][0]["known_at"] = "2026-12-10T14:00:00Z"
        self.assertNotIn(("FICT-01", "entry"), self.results())
        row = self.fixture["evidence"][0]
        row["recorded_at"] = "2026-11-10T10:00:00Z"
        with self.assertRaises(ValueError):
            self.results()
        row["recorded_at"] = "2026-11-23T11:35:00"
        with self.assertRaises(ValueError):
            self.results()
        with self.assertRaises(ValueError):
            replay_synthetic(MORNING, {"kind": "live"})

    def test_repeated_eastern_hour_selects_the_correct_instant(self):
        self.fixture["cases"][0]["known_at"] = "2026-11-01T06:00:00Z"
        first = datetime(2026, 11, 1, 1, 30, tzinfo=ZoneInfo("America/New_York"), fold=0)
        second = first.replace(fold=1)
        self.assertNotIn(("FICT-01", "entry"), self.results(first))
        self.assertIn(("FICT-01", "entry"), self.results(second))


if __name__ == "__main__":
    unittest.main()
