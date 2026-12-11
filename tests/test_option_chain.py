"""Synthetic option contracts. Neither the collector nor replay uses a real network here."""

from contextlib import redirect_stdout
import copy
from datetime import datetime, timedelta, timezone
import fcntl
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from northline import market, option_chain as chain
from northline.market import providers
from tests.test_market import CLOCK, sample_download


CLOSE = datetime(2026, 12, 10, 21, tzinfo=timezone.utc)
RELEASE = datetime(2026, 12, 11, 14, 30, 1, tzinfo=timezone.utc)
EXPIRY = datetime(2027, 3, 19, 20, tzinfo=timezone.utc)
IDENTITY = dict(ticker="DEMO", country="US", mic="XNAS", currency="USD", composite_figi="BBG000000007")


def local():
    row = dict(option_symbol="DEMO270319C00052500", right="call", expiry="2027-03-19",
               strike="52.5", bid="2.30", ask="2.35", multiplier=100, standard=True,
               quote_at="2026-12-10T15:59:59-05:00", delta="0.57")
    return dict(schema_version=1, source_url="https://quotes.example.org/options",
                observed_at="2026-12-10T21:05:00Z", underlying=IDENTITY.copy(),
                contracts=[row, dict(row, option_symbol="DEMO270319P00052500", right="put", delta="-0.43")])


def provider(symbol="DEMO"):
    return dict(optionSymbol=[symbol + "270319C00052500", symbol + "270319P00052500"],
                underlying=[symbol] * 2, expiration=[int(EXPIRY.timestamp())] * 2, side=["call", "put"],
                strike=[52.5, 52.5], updated=[int(CLOSE.timestamp())] * 2,
                bid=[2.30, 2], ask=[2.35, 2.05], delta=[0.57, -0.43])


def market_capture(archive, symbol="DEMO"):
    def fixture(url, limit):
        return (sample_download(url, limit).replace(b"FIGI-NMS", IDENTITY["composite_figi"].encode())
                .replace(b"DEMO", symbol.encode()))

    with patch.object(providers, "download", fixture), patch.object(providers, "now", return_value=CLOCK), \
            patch.object(market, "now", return_value=CLOCK):
        market.refresh(archive)
        return market.load_market(CLOCK, archive)


class OptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as root:
            cls.market = market_capture(Path(root))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = Path(temp.name) / "options"
        self.import_path = Path(temp.name) / "export.json"
        self.clock = self.enterContext(patch.object(chain, "now", return_value=CLOCK))
        self.http = self.enterContext(patch.object(subprocess, "run", side_effect=AssertionError("network")))

    def respond(self, obj, code=203):
        self.clock.return_value = RELEASE
        self.http.side_effect = None
        self.http.return_value = subprocess.CompletedProcess([], 0, json.dumps(obj).encode() + f"\n{code}".encode())

    def capture(self, obj):
        self.import_path.write_text(json.dumps(obj), encoding="utf-8")
        return chain.refresh(self.archive, self.market, import_path=self.import_path)

    def read(self, at=CLOCK, snapshot=None):
        return chain.load_chain(at, self.archive, self.market if snapshot is None else snapshot)

    def withheld(self, result):
        self.assertEqual("data_failure", result["status"])
        self.assertEqual([], result["contracts"])
        self.assertTrue(result["gaps"])

    def store_unchecked(self, record):
        payload = json.dumps(record).encode()
        stamp = datetime.fromisoformat(record["snapshot_at"]).strftime(chain.DATE_FORMAT)
        path = self.archive / f"{stamp}-{sha256(payload).hexdigest()}.json"
        path.write_bytes(payload)
        return path

    def test_market_enumeration_drives_request_and_no_network_replay(self):
        other = market_capture(self.archive.parent / "market", symbol="OTHER")
        self.respond(provider("OTHER"))
        path = chain.refresh(self.archive, other)
        self.assertEqual(path, chain.refresh(self.archive, other))
        self.http.assert_called_once()
        command = self.http.call_args.args[0]
        url = urlsplit(command[-1])
        self.assertEqual(("https", "api.marketdata.app", "/v1/options/chain/OTHER/"),
                         (url.scheme, url.netloc, url.path))
        params = parse_qs(url.query)
        self.assertEqual(["2026-12-10"], params["date"])
        self.assertEqual(["false"], params["nonstandard"])
        self.assertEqual(["8"], params["strikeLimit"])
        self.assertNotIn("token", params)
        self.assertNotIn("--location", command)
        self.assertEqual(12, self.http.call_args.kwargs["timeout"])
        self.http.side_effect = AssertionError("network used in replay")
        view = self.read(RELEASE, other)
        self.assertEqual("partial", view["status"])
        self.assertEqual("prior_close", view["quote_kind"])
        self.assertEqual(other["snapshot_id"], view["market_snapshot_id"])
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), view["snapshot_id"])
        self.assertEqual(0o400, path.stat().st_mode & 0o777)
        self.assertEqual(command[-1], view["sources"][0]["url"])
        call, put = view["contracts"]
        self.assertEqual(("OTHER", "XNAS", "BBG000000007", "USD"),
                         tuple(call[k] for k in ("ticker", "mic", "composite_figi", "currency")))
        self.assertEqual(("call", "52.5", "2.3", "2.35", "0.57", 100, True),
                         tuple(call[k] for k in ("right", "strike", "bid", "ask", "delta", "multiplier", "standard")))
        self.assertEqual("-0.43", put["delta"])
        self.assertEqual(CLOSE.isoformat(), call["quote_at"])
        self.assertEqual(RELEASE.isoformat(), put["observed_at"])
        self.assertEqual("2027-03-19", put["expiry"])
        self.withheld(self.read(RELEASE, self.market))

    def test_historical_release_no_premature_fetch_or_retry(self):
        self.clock.return_value = RELEASE - timedelta(microseconds=1)
        with self.assertRaisesRegex(RuntimeError, "09:30:01"):
            chain.refresh(self.archive, self.market)
        self.http.assert_not_called()
        for code in (204, 302, 401, 429, 503):
            with self.subTest(code=code):
                self.respond(provider(), code)
                with self.assertRaises(RuntimeError):
                    chain.refresh(self.archive, self.market)
        self.assertEqual(5, self.http.call_count)
        self.withheld(self.read(RELEASE))

    def test_early_close_weekend_and_dst_release_gate(self):
        for previous, next_release in (("2026-11-27T18:00:00Z", "2026-11-30T14:30:01Z"),
                                       ("2026-03-06T21:00:00Z", "2026-03-09T13:30:01Z")):
            close, first = map(datetime.fromisoformat, (previous, next_release))
            self.assertEqual(close, chain._prior_close(first))
            calendar = chain._calendar(close.date())
            with self.assertRaises(RuntimeError):
                chain._released(close, calendar, first - timedelta(microseconds=1))
            chain._released(close, calendar, first)
        closed = self.read(datetime.fromisoformat("2026-12-25T15:00:00Z"))
        self.withheld(closed)
        self.assertIn("US session", closed["gaps"][0])

    def test_transport_limit_and_session_rollover_do_not_publish(self):
        self.respond(provider())
        self.http.return_value.stdout = b" " * (chain.MAX_INPUT + 1) + b"\n200"
        with self.assertRaisesRegex(RuntimeError, "limit"):
            chain.refresh(self.archive, self.market)
        self.respond(provider())
        self.clock.side_effect = [RELEASE, RELEASE, CLOSE + timedelta(days=1)]
        with self.assertRaisesRegex(RuntimeError, "session"):
            chain.refresh(self.archive, self.market)
        self.withheld(self.read(RELEASE))

    def test_response_cannot_expand_strike_budget(self):
        n = chain.STRIKES + 1
        rows = {key: [column[0]] * n for key, column in provider().items()}
        rows["strike"] = list(range(50, 50 + n))
        rows["optionSymbol"] = [f"DEMO270319C{strike * 1000:08d}" for strike in rows["strike"]]
        self.respond(rows)
        with self.assertRaisesRegex(RuntimeError, "strike limits"):
            chain.refresh(self.archive, self.market)
        self.withheld(self.read(RELEASE))

    def test_provider_malformed_partial_and_misdated_responses_fail_whole_capture(self):
        for changes in (dict(s="no_data"), dict(ask=[2]), dict(ask=[2.4, True]), dict(bid=[None, 1]),
                        dict(underlying=["DEMO", "OTHER"]), dict(nonstandard=[False, True]),
                        dict(underlying=["DEMO"] * 65), dict(updated=[0, 1]), dict(delta=[0.5, 0.5]),
                        dict(expiration=[int(EXPIRY.timestamp()) + 3600] * 2),
                        dict(updated=[int(CLOSE.timestamp()) + 1] * 2)):
            with self.subTest(changes=changes):
                self.respond(dict(provider(), **changes), code=200)
                with self.assertRaises(RuntimeError):
                    chain.refresh(self.archive, self.market)
        data = provider()
        del data["delta"]
        self.respond(data, code=200)
        chain.refresh(self.archive, self.market)
        self.assertIsNone(self.read(RELEASE)["contracts"][0]["delta"])

    def test_import_cannot_backdate_availability_and_reuses_identical_bytes(self):
        obj = local()
        del obj["contracts"][1]["delta"]
        received = CLOCK + timedelta(seconds=2)
        stamp = received + timedelta(microseconds=20)
        with patch.object(chain, "now", side_effect=[CLOCK, received, stamp]):
            path = self.capture(obj)
        self.withheld(self.read(stamp - timedelta(microseconds=1)))
        view = self.read(stamp)
        self.assertEqual(view, self.read(stamp.astimezone(providers.ET)))
        self.assertEqual(stamp.isoformat(), view["snapshot_at"])
        self.assertEqual(received.isoformat(), view["observed_at"])
        source, = view["sources"]
        self.assertEqual("2026-12-10T21:05:00+00:00", source["source_observed_at"])
        self.assertEqual(sha256(self.import_path.read_bytes()).hexdigest(), source["sha256"])
        call, put = view["contracts"]
        self.assertEqual("2026-12-10T20:59:59+00:00", call["quote_at"])
        self.assertEqual(received.isoformat(), call["observed_at"])
        self.assertIsNone(put["delta"])
        self.assertIn("delta", " ".join(view["gaps"]))
        self.clock.return_value = stamp
        self.assertEqual(path, self.capture(obj))
        with self.assertRaisesRegex(RuntimeError, "different"):
            self.capture(local())
        self.assertEqual(view, self.read(stamp))
        self.withheld(self.read(datetime(2026, 12, 11, 21, tzinfo=timezone.utc)))
        with self.assertRaisesRegex(ValueError, "timezone"):
            self.read(stamp.replace(tzinfo=None))

    def test_no_match_synthetic_stale_future_or_seeded_market(self):
        self.withheld(self.read())
        self.capture(local())
        poisoned = copy.deepcopy(self.market)
        coverage = next(s for s in poisoned["sources"] if s["source_id"] == "us-coverage")
        coverage["url"] += "&ticker=DEMO"
        history = self.market["daily_history"][0]
        for snapshot in (poisoned, dict(self.market, synthetic=True), dict(self.market, daily_history=[]),
                         dict(self.market, daily_history=[history, history]), dict(self.market, snapshot_id="b" * 64),
                         dict(self.market, daily_history=[dict(history, composite_figi="BBG000000016")]),
                         dict(self.market, daily_history=[dict(history, exchange="XNYS")]),
                         dict(self.market, snapshot_at=(CLOCK - timedelta(days=3)).isoformat()),
                         dict(self.market, snapshot_at=(CLOCK + timedelta(seconds=1)).isoformat())):
            self.withheld(self.read(CLOCK, snapshot))
            with self.assertRaises(RuntimeError):
                chain.refresh(self.archive, snapshot)
        self.http.assert_not_called()

    def test_reject_invalid_listing_terms_quotes_and_deltas(self):
        for edits in (dict(ticker="ELSE"), dict(mic="XNYS"), dict(composite_figi="BBG000000016"),
                      dict(currency="CAD"), dict(country="CA")):
            with self.subTest(edits=edits), self.assertRaises(RuntimeError):
                self.capture(dict(local(), underlying=dict(IDENTITY, **edits)))
        for edits in (dict(right="put"), dict(standard=1), dict(multiplier=100.0), dict(multiplier=10),
                      dict(standard=False), dict(synthetic=True), dict(currency="CAD"), dict(strike="52.5011"),
                      dict(strike="50"), dict(bid="0"), dict(ask="1.2"), dict(ask="2.357"), dict(ask=True),
                      dict(ask="NaN"), dict(bid="1e-2"), dict(delta="-0.5"), dict(delta="1.1"),
                      dict(delta=0.5), dict(delta="Infinity"), dict(option_symbol="DEMO1270319C00052500"),
                      dict(expiry="2026-12-11", option_symbol="DEMO261211C00052500"),
                      dict(expiry="2026-12-25", option_symbol="DEMO261225C00052500"),
                      dict(quote_at="2026-12-10T21:00:00"), dict(quote_at="2026-12-09T21:00:00Z"),
                      dict(quote_at="2026-12-10T20:58:59Z"), dict(quote_at="2026-12-10T21:00:01Z")):
            obj = local()
            obj["contracts"][0].update(edits)
            with self.subTest(edits=edits), self.assertRaises(RuntimeError):
                self.capture(obj)
        self.withheld(self.read())

    def test_reject_bad_local_provenance_duplicates_and_excess_input(self):
        row = local()["contracts"][0]
        for edits in (dict(schema_version=True), dict(synthetic=True), dict(contracts=[]),
                      dict(contracts=[row, row]), dict(contracts=[row] * (chain.MAX_CONTRACTS + 1)),
                      dict(observed_at="2026-12-10T20:59:59Z"), dict(observed_at="2026-12-11T12:00:01Z"),
                      dict(source_url="https://quotes.example.org/export?token=secret"),
                      dict(source_url="https://user:pass@quotes.example.org"), dict(source_url="file:///tmp/x")):
            with self.subTest(edits=edits), self.assertRaises(RuntimeError):
                self.capture(dict(local(), **edits))
        for payload in (b" " * (chain.MAX_INPUT + 1), b"[", b'{"bid": 2, "bid": 1}', b'{"a":NaN}'):
            self.import_path.write_bytes(payload)
            with self.assertRaises(RuntimeError):
                chain.refresh(self.archive, self.market, import_path=self.import_path)
        link = self.import_path.with_suffix(".link")
        link.symlink_to(self.import_path)
        with self.assertRaises(RuntimeError):
            chain.refresh(self.archive, self.market, import_path=link)
        self.withheld(self.read())

    def test_archive_checksum_tampering_and_revalidation_after_rehash(self):
        path = self.capture(local())
        record = json.loads(path.read_text())
        path.chmod(0o600)
        path.write_bytes(b"{}")
        self.withheld(self.read())
        path.unlink()
        bad_import = local()
        bad_import["contracts"][1]["delta"] = "0.5"
        raw = json.dumps(bad_import)
        for edits in (dict(raw=raw, source_sha256=sha256(raw.encode()).hexdigest()), dict(source_sha256="z" * 64),
                      dict(underlying=dict(IDENTITY, mic="XNYS")), dict(market_snapshot_id="f" * 64),
                      dict(source_id="forged"), dict(url="https://example.org/"), dict(schema_version=False),
                      dict(observed_at=(CLOCK + timedelta(seconds=1)).isoformat())):
            with self.subTest(edits=edits):
                corrupt = self.store_unchecked(dict(record, **edits))
                self.withheld(self.read())
                corrupt.unlink()

    def test_frozen_cutoff_future_conflicts_and_no_fallback(self):
        path = self.capture(local())
        original = self.read()
        record = json.loads(path.read_text())
        future = CLOCK + timedelta(seconds=1)
        second = self.store_unchecked(dict(record, snapshot_at=future.isoformat()))
        self.assertEqual(original, self.read())
        with self.assertRaisesRegex(RuntimeError, "Future"):
            chain.refresh(self.archive, self.market)
        self.withheld(self.read(future))
        second.unlink()
        self.store_unchecked(record)  # same capture time with a distinct file digest
        self.withheld(self.read())

    def test_limits_locks_and_publication_deadline(self):
        self.archive.mkdir()
        with (self.archive / ".refresh.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(RuntimeError):
                self.capture(local())
        with patch.object(chain, "MAX_FILES", 0), self.assertRaisesRegex(RuntimeError, "capacity"):
            self.capture(local())
        with patch.object(chain, "MAX_BYTES", 10), self.assertRaisesRegex(RuntimeError, "capacity"):
            self.capture(local())
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            chain.refresh(self.archive, self.market, publish_before=CLOCK)
        deadline = CLOCK + timedelta(seconds=30)
        with patch.object(market, "now", side_effect=[CLOCK, deadline]), self.assertRaises(RuntimeError):
            chain.refresh(self.archive, self.market, import_path=self.import_path, publish_before=deadline)
        self.withheld(self.read())
        self.assertEqual([], list(self.archive.glob("*.json")))

    def test_cli_uses_archived_market_and_inspects_offline(self):
        market_path = self.archive.parent / "market"
        market_capture(market_path)
        self.import_path.write_text(json.dumps(local()))
        options = ["--archive", str(self.archive), "--market-archive", str(market_path)]
        for command in (["refresh", "--import-json", str(self.import_path)], ["inspect", "--as-of", CLOCK.isoformat()]):
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, chain.main(command + options))
            summary = json.loads(output.getvalue())
            self.assertEqual(2, summary["contract_count"])
            self.assertNotIn("contracts", summary)
