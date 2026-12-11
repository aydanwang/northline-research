from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from northline import analysis
from northline.rules import rule_state


CAPTURE = datetime.fromisoformat("2026-12-11T08:20:00-05:00")
CUTOFF = datetime.fromisoformat("2026-12-11T08:45:00-05:00")
MARKET = {"snapshot_id": "1" * 64}
PACKET = {
    "identity": "XNAS DEMO (Example Corporation, USD)",
    "facts": {"F1": "Reported net income of USD 120 (fixture).", "F2": "Operating cash of USD 110 (fixture)."},
    "descriptions": {"F1": "Reported annual net income or loss.", "F2": "Cash from operating activities."},
    "concepts": {"F1": "NetIncomeLoss", "F2": "NetCashProvidedByUsedInOperatingActivities"},
}
OPEN = {"US": {"open": True}, "CA": {"open": True}}


class FrozenAnalysisTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.packets = self.enterContext(patch.object(analysis, "build_packets", return_value=[PACKET]))
        self.enterContext(patch.dict("os.environ", {"NORTHLINE_OPEN_MARKETS": "US,Canada"}))
        self.model = self.enterContext(patch("northline.evidence_model.select_evidence",
                                             return_value={"P048": ["F1"]}))
        self.enterContext(patch("northline.market.now", return_value=CAPTURE))
        self.now = self.enterContext(patch.object(analysis, "_clock", return_value=CAPTURE))

    def capture(self):
        return analysis.annotate_capture(CAPTURE, MARKET, OPEN, self.root / "market", CUTOFF)

    def lines(self, at=CUTOFF, countries=frozenset({"US", "CA"})):
        return "\n".join(analysis.analysis_lines(at, MARKET, rule_state(at), None, OPEN, countries,
                                                self.root / "analysis"))

    def test_frozen_selection_is_id_only_and_preserves_all_facts(self):
        self.assertEqual("archived", self.capture())
        teachings, facts = self.model.call_args.args
        self.assertEqual(set(teachings), {"P020", "P030", "P048"})
        self.assertEqual(facts, PACKET["descriptions"])
        self.assertNotIn("DEMO", str(self.model.call_args))
        self.assertIn("Deterministic filing summary", self.lines(CUTOFF - timedelta(microseconds=1)))
        self.model.side_effect = AssertionError("replay attempted inference")
        report = self.lines()
        self.assertIn("P048 (F1)", report)
        self.assertTrue(all(s in report for s in PACKET["facts"].values()))
        self.assertIn("remain in calibration", report)
        self.assertEqual(report, self.lines())
        self.assertEqual(1, self.model.call_count)
        self.assertNotIn("DEMO", self.lines(countries={"CA"}))
        self.assertNotIn("DEMO", self.lines(countries=set()))
        self.packets.return_value = [{**PACKET, "identity": "XNAS ANOTHER (Different company, USD)"}]
        self.assertNotIn("P048 (F1)", self.lines())

    def test_untrusted_selections_cannot_add_a_ticker_fact_action_or_number(self):
        for result in [None, {"P030": ["BUY"]}, {"P030": ["F1", "F1"]}, {"P020": ["F17"]},
                       {"eligible": True}, {"ranking": ["DEMO"]}, {"P020": {"price": 10}},
                       {"E011": ["F2"]}, {"P030": []}, "buy NEW"]:
            with self.subTest(result=result):
                self.model.return_value = result
                self.assertEqual("deterministic_fallback", self.capture())
                self.assertIn("Deterministic filing summary", self.lines())
                self.assertFalse((self.root / "analysis").exists())

    def test_timing_scope_and_absent_evidence_prevent_inference(self):
        self.packets.return_value = []
        self.assertEqual("no_evidence", self.capture())
        self.assertIn("AI analysis skipped", self.lines())
        self.packets.return_value = [PACKET]
        with patch.dict("os.environ", {"NORTHLINE_OPEN_MARKETS": "Canada"}):
            self.assertEqual("no_evidence", self.capture())
        self.now.return_value = CUTOFF - timedelta(seconds=1)
        self.assertEqual("deadline", self.capture())
        self.model.assert_not_called()
        self.now.side_effect = [CAPTURE, CAPTURE, CUTOFF]
        self.assertEqual("deadline", self.capture())
        self.assertFalse((self.root / "analysis").exists())

    def test_replay_revalidates_frozen_ids_and_ignores_incomplete_writes(self):
        self.assertEqual("archived", self.capture())
        path, = (self.root / "analysis").glob("*.json")
        marker = path.with_name(f".capture-{path.name}.pending-interrupted")
        marker.touch()
        self.assertIn("Deterministic filing summary", self.lines())
        marker.unlink()
        record = json.loads(path.read_bytes())
        record.pop("sha256")
        record["selected"] = {"P048": ["FAKE"]}
        record["sha256"] = hashlib.sha256(analysis._json(record)).hexdigest()
        path.chmod(0o600)
        path.write_bytes(analysis._json(record))
        rendered = self.lines()
        self.assertIn("Deterministic filing summary", rendered)
        self.assertNotIn("FAKE", rendered)

    def test_earnings_reference_cannot_point_to_cash_flow(self):
        self.model.return_value = {"P048": ["F2"]}
        self.assertEqual("archived", self.capture())
        self.assertIn("no applicable reading pointer", self.lines())
        self.assertNotIn("P048 (F2)", self.lines())

    def test_revision_to_facts_or_source_content_changes_binding(self):
        self.assertEqual("archived", self.capture())
        with patch.object(analysis, "source_versions", return_value=[]):
            self.assertIn("Deterministic filing summary", self.lines())
        self.packets.return_value = [{**PACKET, "facts": {**PACKET["facts"], "F1": "Corrected filing value."}}]
        self.assertIn("Deterministic filing summary", self.lines())
