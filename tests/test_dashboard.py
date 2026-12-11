"""Integrated offline checks. All market observations here are synthetic."""

from datetime import datetime, timedelta
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import unittest
from unittest.mock import patch

from northline import dashboard, market, option_chain, volatility
from northline.option_review import ReviewError
from northline.scan import read_scan, render_brief
from northline.sessions import session_context
from tests.test_option_chain import local, market_capture
from tests.test_volatility import CSV


AT = datetime.fromisoformat("2026-12-11T15:49:00-05:00")
MORNING = AT.replace(hour=8, minute=45)
BOTH = frozenset({"US", "CA"})


class DashboardTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is only needed for the browser syntax check")
    def test_client_syntax(self):
        subprocess.run(["node", "--check", str(dashboard.WEB / "app.js")], check=True, timeout=10)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.archive = self.root / "market"
        self.market = market_capture(self.archive)
        sample = self.root / "fixture.json"
        sample.write_text(json.dumps(local()), encoding="utf-8")
        with patch.object(option_chain, "now", return_value=AT):
            option_chain.refresh(self.root / "options", self.market, import_path=sample)
        with patch.object(market, "now", return_value=MORNING), patch.object(volatility, "download", return_value=CSV):
            volatility.refresh(self.root / "volatility")
        self.enterContext(patch.dict(os.environ, {"NORTHLINE_OPEN_MARKETS": "US,Canada"}))
        self.enterContext(patch.object(market, "now", return_value=AT))

    def view(self, at=AT, countries=BOTH):
        scan = read_scan(at, self.archive, countries)
        payload = dashboard.dashboard_data(scan, dashboard.available_scans(self.archive, at, countries))
        self.assertEqual(render_brief(**scan), payload["brief"])
        return payload

    def test_available_cutoffs_do_not_move_evidence_into_morning_or_past_close(self):
        earlier = self.view(MORNING)
        self.assertIsNone(earlier["options"])
        self.assertNotIn("Options | Paper research", earlier["brief"])
        early = self.view(AT - timedelta(microseconds=1))
        self.assertFalse(early["options"]["contracts"])
        view = self.view()
        self.assertEqual(["Research", "Morning brief"], [c["label"] for c in view["scans"]])
        self.assertEqual(MORNING.isoformat(), view["scans"][1]["at"])
        self.assertEqual(2, len(view["options"]["contracts"]))
        self.assertIn("XNAS DEMO (USD)", view["brief"])
        self.assertIn("No contract selected", view["brief"])
        self.assertEqual([], view["charts"])  # short price history
        self.assertEqual({"long_call", "long_put"},
                         {s["key"] for s in view["options"]["strategies"] if s["matches"]})
        after = self.view(AT.replace(hour=16))
        self.assertFalse(after["options"]["contracts"])
        self.assertEqual("Archived research", after["scans"][0]["label"])
        cutoff = datetime.fromisoformat(after["scans"][0]["at"])
        self.assertEqual(AT.replace(hour=16, minute=0) - timedelta(microseconds=1), cutoff)
        self.assertEqual(2, len(self.view(cutoff)["options"]["contracts"]))

    def test_options_and_directory_are_scoped_to_the_open_country(self):
        ca = self.view(countries={"CA"})
        self.assertFalse(ca["options"]["strategies"])
        self.assertFalse(ca["options"]["vix"])
        self.assertFalse(ca["options"]["contracts"])
        self.assertNotIn("DEMO", json.dumps(ca))
        self.assertEqual({"CA"}, {item["country"] for item in ca["venues"]})
        us = self.view(countries={"US"})
        self.assertEqual(2, len(us["options"]["contracts"]))
        self.assertNotIn("Canada", " ".join(us["options"]["gaps"]))
        self.assertNotIn("CA-U", json.dumps(us["assets"]))

    def test_vix_at_boundary_or_missing_does_not_match_a_strategy(self):
        for vix in ({"close": "20", "observed_at": MORNING.isoformat(),
                     "session_date": "2026-12-10", "url": volatility.URL}, None):
            with patch("northline.options.load_vix", return_value=vix):
                scan = self.view()
                self.assertEqual(4, len(scan["options"]["strategies"]))
                self.assertFalse(any(item["matches"] for item in scan["options"]["strategies"]))
                self.assertNotIn("Strategies to review", scan["brief"])

    def test_empty_and_closed_markets(self):
        empty = read_scan(AT, self.root / "empty", BOTH)
        self.assertEqual([], dashboard.dashboard_data(empty, [])["assets"])
        self.assertIn("DATA FAILURE", render_brief(**empty))
        closed = self.view(countries=set())
        self.assertFalse(closed["assets"])
        self.assertFalse(closed["options"]["contracts"])
        self.assertIn("MARKETS CLOSED", closed["brief"])
        christmas = datetime.fromisoformat("2026-12-25T08:45:00-05:00")
        self.assertFalse(any(row["open"] for row in session_context(christmas).values()))
        monday = session_context(christmas + timedelta(days=3))
        self.assertTrue(monday["US"]["open"])
        self.assertFalse(monday["CA"]["open"])
        self.assertTrue(monday["CA"]["previous_close"].startswith("2026-12-24T18:00"))

    def start(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.Dashboard)
        self.server.archive = self.archive
        self.server.collection_lock = Lock()
        self.server.next_attempt = 0
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)
        clock = self.enterContext(patch.object(dashboard, "datetime", wraps=datetime))
        clock.now.return_value = AT

    def request(self, path, body=None, headers=None, status=200):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            data = json.dumps(body) if body is not None else None
            conn.request("GET" if data is None else "POST", path, data, {
                "Content-Type": "application/json", "Origin": self.origin, **(headers or {}),
            })
            response = conn.getresponse()
            payload = response.read()
            self.assertEqual(status, response.status, str(payload[:200]))
            if status == 200:
                self.assertEqual("no-store", response.getheader("Cache-Control"))
                self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
            return json.loads(payload) if response.getheader("Content-Type") == "application/json" else payload
        finally:
            conn.close()

    def test_local_surface_and_scoped_conditional_review(self):
        self.start()
        with patch.object(option_chain, "_download", side_effect=AssertionError("Unexpected download")):
            for path in dashboard.FILES:
                self.assertTrue(self.request(path))
            self.request("/api/scan", headers={"Host": "unrelated.invalid"}, status=403)
            self.request("/api/scan", headers={"Origin": "https://unrelated.invalid"}, status=403)
            self.request("/../var/options", status=404)
            self.request("/api/scan?view=-1", status=400)
            self.request("/api/review", {"at": "2099-12-11T12:00:00Z"}, status=400)
            self.request("/api/review", {"at": "2026-12-11T12:00:00"}, status=400)
            self.request("/api/review", {"at": MORNING.isoformat()}, status=422)
            payload = self.request("/api/scan")
            self.assertFalse(payload["can_collect"])
            self.assertIsNone(self.request("/api/scan?view=1")["options"])
            o = payload["options"]
            inputs = dict(at=payload["at"], strategy="long_call", chain_id=o["chain_id"],
                          vix_at=o["vix"]["observed_at"], pattern="Rising channel", confirmed=True,
                          exit="Exit before expiry", entry_fee="1", loss_limit="236",
                          target="60", horizon="2027-02-01")
            plan = self.request("/api/review", inputs)
            self.assertEqual("DEMO270319C00052500", plan["option_symbol"])
            self.assertEqual("236.00", plan["max_loss"])
            self.assertEqual("54.86", plan["breakeven"])
            for change in ({"chain_id": "other"}, {"loss_limit": "235.99"}, {"confirmed": False},
                           {"strategy": "covered_call"}, {"at": "2026-12-11T20:45:00Z"}):
                self.request("/api/review", {**inputs, **change}, status=422)
            with patch.dict(os.environ, {"NORTHLINE_OPEN_MARKETS": "Canada"}):
                self.request("/api/review", inputs, status=422)
                self.assertFalse(self.request("/api/scan")["options"]["contracts"])

    def test_manual_capture_requires_release_scope_and_matching_snapshot(self):
        self.start()
        market_id = self.market["snapshot_id"]
        with patch.object(dashboard, "collect_chain") as collect:
            with self.assertRaises(ReviewError):
                dashboard.request_quotes(self.server, market_id, MORNING)
            self.assertIsNone(dashboard._collection_window(AT, {"CA"}))
            self.assertIsNone(dashboard._collection_window(AT.replace(hour=16), BOTH))
            self.request("/api/collect", {"market_id": "changed"}, status=422)
            self.request("/api/collect", {"market_id": market_id, "ticker": "OTHER"}, status=400)
            self.request("/api/collect", {"market_id": market_id}, headers={"Origin": "null"}, status=403)
            collect.assert_not_called()
            self.request("/api/collect", {"market_id": market_id})
            self.request("/api/collect", {"market_id": market_id}, status=422)
            collect.assert_called_once()
            self.assertEqual(AT.replace(hour=16, minute=0), collect.call_args.kwargs["publish_before"])
