from copy import deepcopy
from datetime import datetime
import unittest

from northline.observations import paper_lines
from northline.sessions import session_context
from paper.timing import LABEL


class PaperInputTests(unittest.TestCase):
    def setUp(self):
        self.cutoff = datetime.fromisoformat("2026-12-11T08:45:00-05:00")
        self.sessions = session_context(self.cutoff)
        dates = [
            "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25",
            "2026-11-27", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03",
            "2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10",
        ]
        captured = "2026-12-11T06:36:00Z"
        listing = {
            "composite_figi": "TEST-FIGI", "symbol": "FIX", "currency": "USD",
            "provider_symbol": "FIX", "equity_verified": True,
        }
        self.market = {
            "markets": [{"country": "US", "exchange": "XNYS", "listings": [listing]}],
            "daily_history": [{
                **listing, "country": "US", "exchange": "XNYS", "interval": "1d",
                "adjustment": "split_adjusted", "source_id": "test-series",
                "available_at": captured, "basis": {"verified": True, "gaps": []},
                "bars": [{"session_date": day, "close": str(i + 10), "available_at": captured}
                         for i, day in enumerate(dates)],
            }],
        }

    def lines(self, market):
        return "\n".join(paper_lines(self.cutoff, market, self.sessions))

    def test_approved_observation_uses_fifteen_completed_sessions(self):
        content = self.lines(self.market)
        self.assertIn(LABEL, content)
        self.assertIn("XNYS FIX (USD): 100.00", content)
        self.assertIn("15 consecutive split-adjusted daily closes", content)
        self.assertIn("CA: history unavailable", content)
        self.assertIn("Buy eligibility remains in calibration", content)

    def test_identity_currency_and_basis_are_required(self):
        for key, value in (("currency", "CAD"), ("composite_figi", "OTHER"),
                           ("equity_verified", False), ("interval", "1wk"),
                           ("adjustment", "unadjusted"), ("basis", {"verified": False, "gaps": []}),
                           ("basis", {"verified": True, "gaps": ["unverified split"]})):
            with self.subTest(key=key):
                market = deepcopy(self.market)
                market["daily_history"][0][key] = value
                report = self.lines(market)
                self.assertIn("US: history unavailable", report)
                self.assertNotIn("XNYS FIX", report)

    def test_short_stale_repeated_missing_or_late_bars_suppress_value(self):
        for case in ("short", "stale", "duplicate", "missing", "late", "invalid"):
            with self.subTest(case=case):
                market = deepcopy(self.market)
                bars = market["daily_history"][0]["bars"]
                if case == "short":
                    bars.pop(0)
                elif case == "stale":
                    bars[-1]["session_date"] = "2026-11-18"
                elif case == "duplicate":
                    bars.append(bars[-1])
                elif case == "missing":
                    bars[5]["session_date"] = "2026-11-18"
                elif case == "late":
                    bars[-1]["available_at"] = "2026-12-11T13:45:00.000001Z"
                else:
                    bars[-1]["close"] = None
                self.assertNotIn("XNYS FIX", self.lines(market))

    def test_decision_does_not_appear_in_earlier_replays_or_outside_scope(self):
        before = datetime.fromisoformat("2026-12-11T06:32:00Z")
        self.assertEqual(paper_lines(before, self.market, self.sessions), [])
        scoped = {"CA": self.sessions["CA"]}
        self.assertNotIn("FIX", "\n".join(paper_lines(self.cutoff, self.market, scoped)))
