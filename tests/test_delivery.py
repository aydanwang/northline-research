import json
from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ops import morning


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        change = patch.object(morning, "STATE", Path(self.temp.name))
        change.start()
        self.addCleanup(change.stop)
        self.day = date(2026, 12, 11)
        self.account = "owner@example.invalid"

    def envelope(self, **fields):
        return dict(account=self.account, subject="Northline Research | Morning brief | 2026-12-11",
                    to=[self.account], cc=[], bcc=[], **fields)

    def test_independent_calendars_and_dst(self):
        self.assertEqual(morning.open_markets(date(2026, 7, 1)), ["US"])
        self.assertEqual(morning.open_markets(date(2026, 7, 3)), ["Canada"])
        self.assertEqual(morning.open_markets(date(2026, 12, 25)), [])
        self.assertEqual(morning.times(date(2026, 3, 6))[1].strftime("%H %z"), "09 -0500")
        self.assertEqual(morning.times(date(2026, 3, 9))[1].strftime("%H %z"), "09 -0400")

    def test_missing_scan_is_distinct_from_no_matches(self):
        self.assertIn("SCAN INCOMPLETE", morning.body_at_delivery(self.day, ["US", "Canada"]))

    def test_never_sends_outside_window(self):
        def bad_gateway(_):
            self.fail("contacted mail service")
        for hour, minute in [(8, 59), (9, 15), (10, 0)]:
            current = datetime(2026, 12, 11, hour, minute, tzinfo=morning.ET)
            self.assertEqual(morning.deliver(self.day, ["US"], self.account,
                             lambda: current, bad_gateway), "outside delivery window")

    def test_recovery_reuses_one_draft_and_sends_once(self):
        actions = []
        def gateway(args):
            actions.append(args[0])
            if args[0] == "draft":
                self.assertEqual(args[args.index("--to")+1], self.account)
                return self.envelope(ref="gmail:draft:one")
            if args[0] == "send":
                raise TimeoutError("ambiguous")
            return {"account": self.account, "threads": [{"subject": "Northline Research | Morning brief | 2026-12-11"}]}

        fixed = lambda: morning.times(self.day)[1]
        with self.assertRaises(TimeoutError):
            morning.deliver(self.day, ["Canada"], self.account, fixed, gateway)
        self.assertEqual(morning.deliver(self.day, ["Canada"], self.account, fixed, gateway),
                         "delivery reconciled")
        self.assertEqual(morning.deliver(self.day, ["Canada"], self.account, fixed, gateway),
                         "already delivered")
        self.assertEqual(actions, ["draft", "send", "search"])

    def test_confirmed_send_is_deduplicated(self):
        def gateway(args):
            return self.envelope(ref="gmail:draft:abc") if args[0] == "draft" else self.envelope(messageRef="gmail:msg:xyz")
        fixed = lambda: morning.times(self.day)[1]
        self.assertEqual(morning.deliver(self.day, ["US"], self.account, fixed, gateway), "delivered")
        record = json.loads((morning.STATE / self.day.isoformat() / "delivery.json").read_text())
        self.assertEqual(record["references"], ["gmail:msg:xyz"])
        self.assertEqual(morning.deliver(self.day, ["US"], self.account, fixed, gateway), "already delivered")

    def test_invalid_sender_confirmation_is_not_recorded_as_sent(self):
        def gateway(args):
            if args[0] == "draft":
                return self.envelope(ref="gmail:draft:one")
            return {"messageRef": "gmail:msg:incomplete"}

        fixed = lambda: morning.times(self.day)[1]
        with self.assertRaises(RuntimeError):
            morning.deliver(self.day, ["Canada"], self.account, fixed, gateway)
        record = json.loads((morning.STATE / self.day.isoformat() / "delivery.json").read_text())
        self.assertTrue(record["attempted"])
        self.assertNotIn("sent", record)

    def test_staged_draft_is_updated_in_place_and_checks_recipients(self):
        actions = []
        def gateway(args):
            actions.append(args)
            response = self.envelope(ref="gmail:draft:managed")
            if "--draft" in args:
                response["cc"] = ["other@example.invalid"]
            return response
        morning.stage_draft(self.day, ["US"], self.account, gateway)
        with self.assertRaisesRegex(RuntimeError, "draft receipt"):
            morning.deliver(self.day, ["US"], self.account, lambda: morning.times(self.day)[1], gateway)
        self.assertEqual(actions[1][-2:], ["--draft", "gmail:draft:managed"])
        self.assertEqual([args[0] for args in actions], ["draft", "draft"])

    def test_only_read_only_reconciliation_after_deadline(self):
        receipt = morning.STATE / self.day.isoformat() / "delivery.json"
        morning.atomic_write(receipt, json.dumps({"account": self.account, "draft": "gmail:draft:one", "attempted": True}))
        actions = []
        def gateway(args):
            actions.append(args[0])
            return {"account": self.account, "threads": [{"subject": self.envelope()["subject"]}]}
        self.assertEqual(morning.deliver(self.day, ["US"], self.account, lambda: morning.times(self.day)[2], gateway),
                         "delivery reconciled")
        self.assertEqual(actions, ["search"])

    def test_missing_observation_is_labeled_after_owner_decision(self):
        report = morning.body_at_delivery(date(2026, 12, 14), ["US"])
        self.assertIn("Paper observation | Standard 14-day RSI", report)
        self.assertNotIn("14-day RSI", morning.body_at_delivery(date(2026, 12, 10), ["US"]))
