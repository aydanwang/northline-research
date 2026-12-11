import json
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from northline import evidence_model as model


TEACHINGS = {"P030": "Review earnings and free cash flow."}
FACTS = {"F1": "Reported annual net income or loss.", "F2": "Reported annual net cash from operating activities."}


class ModelBoundaryTests(unittest.TestCase):
    def test_ids_only_and_abstention(self):
        with patch.object(model.sys, "platform", "darwin"), patch.object(model, "_infer") as infer:
            infer.return_value = b'{"P030":["F2","F1"]}'
            self.assertEqual(model.select_evidence(TEACHINGS, FACTS), {"P030": ["F2", "F1"]})
            payload, _ = infer.call_args.args
            self.assertEqual(json.loads(payload), {"teachings": TEACHINGS, "facts": FACTS, "limit": 2})
            infer.return_value = b'{}'
            self.assertEqual(model.select_evidence(TEACHINGS, FACTS), {})

    def test_rejects_malformed_or_oversized_requests_before_launch(self):
        cases = [
            ({"P099": "Other teaching."}, FACTS), ({"P030": []}, FACTS),
            (TEACHINGS, {"XYZ": "Ticker."}), (TEACHINGS, {"F01": "Noncanonical."}),
            (TEACHINGS, {"F0": "Zero."}), (TEACHINGS, {"F100": "Out of range."}),
            (TEACHINGS, {"F1": {"ticker": "RAW"}}), (TEACHINGS, []), ([], FACTS),
            (TEACHINGS, {"F1": " "}), (TEACHINGS, {"F1": "\x00"}),
            (TEACHINGS, {"F1": "\ud800"}), (TEACHINGS, {"F1": "é" * 513}),
            (TEACHINGS, {f"F{i}": "Annual result." for i in range(1, 18)}),
            (TEACHINGS, {f"F{i}": "a" * 1024 for i in range(1, 9)}),
        ]
        with patch.object(model, "_infer") as infer:
            for teachings, facts in cases:
                with self.subTest(teachings=type(teachings), facts=type(facts)):
                    self.assertIsNone(model.select_evidence(teachings, facts))
            self.assertEqual(model.select_evidence({}, FACTS), {})
            self.assertEqual(model.select_evidence(TEACHINGS, {}), {})
            infer.assert_not_called()

    def test_rejects_entire_malformed_response(self):
        facts = {**FACTS, "F3": "Reported institutional holdings."}
        outputs = [
            b'{"P030":["F1"],"P048":["F2"]}', b'{"P030":["F1"],"P030":["F2"]}',
            b'{"P030":["F1","F9"]}', b'{"P030":["F1","F1"]}', b'{"P030":[]}',
            b'{"P030":["F1","F2","F3"]}', b'{"P030":"F1"}', b'{"P030":[42]}',
            b'{"P030":[{}]}', b'["F1"]', b'null', b'{} trailing', b'\xff',
            b' ' * model._RESPONSE_BYTES + b'{}',
        ]
        with patch.object(model.sys, "platform", "darwin"), patch.object(model, "_infer") as infer:
            for raw in outputs:
                with self.subTest(raw=raw):
                    infer.return_value = raw
                    self.assertIsNone(model.select_evidence(TEACHINGS, facts))
            self.assertEqual(infer.call_count, len(outputs))

    def test_unavailable_backend(self):
        with patch.object(model.sys, "platform", "linux"), patch.object(model, "_infer") as infer:
            self.assertIsNone(model.select_evidence(TEACHINGS, FACTS))
            infer.assert_not_called()
        with patch.object(model.sys, "platform", "darwin"), patch.object(model, "_COMMAND", ("/missing-helper",)):
            self.assertIsNone(model.select_evidence(TEACHINGS, FACTS))

    def test_bounded_stream_and_deadline(self):
        # A valid prefix never escapes a failed, oversized or late response.
        failed = "import sys; sys.stdin.read(); print('{}'); sys.exit(1)"
        oversize = "import sys,time; sys.stdin.read(); print('{}'+' '*1000,flush=True); time.sleep(20)"
        hanging = "import sys,time; sys.stdin.read(); print('{}',flush=True); time.sleep(20)"
        for source, budget in [(failed, 4), (oversize, 4), (hanging, 0.25)]:
            with self.subTest(source=source), patch.object(model.sys, "platform", "darwin"), \
                    patch.object(model, "_COMMAND", (sys.executable, "-I", "-S", "-c", source)), \
                    patch.object(model, "MAX_SECONDS", budget):
                start = time.monotonic()
                self.assertIsNone(model.select_evidence(TEACHINGS, FACTS))
                self.assertLess(time.monotonic() - start, 2)


@unittest.skipUnless(sys.platform == "darwin", "Requires macOS Natural Language")
class InstalledModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Probe the OS separately so a regression in select_evidence fails the test.
        probe = ('ObjC.import("NaturalLanguage"); '
                 'Number($.NLEmbedding.sentenceEmbeddingForLanguageRevision("en", 1).dimension)')
        try:
            result = subprocess.run([*model._COMMAND[:-1], "-e", probe], capture_output=True,
                                    timeout=model.MAX_SECONDS, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise unittest.SkipTest("The offline English model probe is unavailable.") from exc
        if result.stdout.strip() != b"512":
            raise unittest.SkipTest("English sentence embedding revision 1 is unavailable.")

    def test_semantic_selection_tracks_description_when_fact_ids_move(self):
        path = Path(__file__).resolve().parents[1] / "data" / "rules" / "equity.json"
        source = next(row for row in json.loads(path.read_text())["sources"] if row["id"] == "P020")
        teaching = {"P020": source["locators"][-1]["summary"]}
        description = "A fund disclosed increasing ownership in the company across consecutive quarters."
        facts = {**FACTS, "F3": description}
        self.assertEqual(model.select_evidence(teaching, facts), {"P020": ["F3"]})
        facts["F1"], facts["F3"] = facts["F3"], facts["F1"]
        self.assertEqual(model.select_evidence(teaching, facts), {"P020": ["F1"]})

    def test_unrelated_fact_can_produce_an_empty_selection(self):
        teaching = {"P048": "When earnings hold up through a prolonged flat or falling share price, "
                            "the illustrated entry comes as price breaks above a previously tested ceiling."}
        self.assertEqual(model.select_evidence(teaching, {"F1": "The landlord extended an office lease."}), {})
