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
                return {"draft": {"ref": "gmail:draft:one"}}
            if args[0] == "send":
                raise TimeoutError("ambiguous")
            return {"threads": [{"subject": "Northline Research | Morning brief | 2026-12-11"}]}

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
            return {"ref": "gmail:draft:abc"} if args[0] == "draft" else {"message": "gmail:msg:xyz"}
        fixed = lambda: morning.times(self.day)[1]
        self.assertEqual(morning.deliver(self.day, ["US"], self.account, fixed, gateway), "delivered")
        record = json.loads((morning.STATE / self.day.isoformat() / "delivery.json").read_text())
        self.assertEqual(record["references"], ["gmail:msg:xyz"])
        self.assertEqual(morning.deliver(self.day, ["US"], self.account, fixed, gateway), "already delivered")
