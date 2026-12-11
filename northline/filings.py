"""Explicit, bounded SEC filings sampling and local point-in-time reads."""

import argparse
from datetime import date, datetime, timezone
import fcntl
from http.client import HTTPException
import json
import math
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .market import load_market
from .market.providers import issuer_name, positive
from .market.validation import session_day
from .sessions import session_context


MAPPING = "https://www.sec.gov/files/company_tickers_exchange.json"
DATA = "https://data.sec.gov"
CONCEPTS = ("NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities")
SEC_EXCHANGE = {"XNAS": "Nasdaq", "XNYS": "NYSE", "XASE": "NYSE American"}
EXCHANGES = tuple(SEC_EXCHANGE.values())
FORMS = ("10-K", "10-K/A")
REQUEST_LIMIT = 4
BYTE_LIMIT = 4 * 1024 * 1024
SNAPSHOT_LIMIT = 16
DEFAULT_ARCHIVE = Path("var/filings")
DEFAULT_MARKET_ARCHIVE = Path("var/market")
STAMP_FORMAT = "%Y%m%dT%H%M%S.%fZ"
SCOPE = ("Coverage is limited to one mapped US listing and annual USD facts. Other issuers, Canadian "
         "listings, quarterly and non-USD figures are outside this sample.")


def _utc(value):
    if value.utcoffset() is None:
        raise ValueError("Expected a timezone-aware instant.")
    return value.astimezone(timezone.utc)


def _instant(value):
    return _utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _now():
    return datetime.now(timezone.utc)


def _result(facts, gaps):
    return {"status": "partial" if facts else "unavailable", "facts": facts, "gaps": gaps}


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Capture:
    """Retain exact response bytes, their receipt times and source URLs."""

    def __init__(self, path, contact):
        self.raw = path / "raw"
        self.raw.mkdir()
        self.sources = []
        self.contact = contact
        self.opener = build_opener(_NoRedirects())

    def get(self, name, url):
        if len(self.sources) >= REQUEST_LIMIT:
            raise ValueError("SEC request budget exhausted.")
        time.sleep(1)
        source = {"name": name, "url": url}
        self.sources.append(source)
        req = Request(url, headers={"User-Agent": f"Northline Research/1.0 ({self.contact})",
                                    "Accept": "application/json"})
        try:
            with self.opener.open(req, timeout=15) as response:
                body = response.read(BYTE_LIMIT + 1)
        except HTTPError as exc:
            source["http_status"] = exc.code
            source["received_at"] = _now().isoformat()
            exc.close()
            raise ValueError(f"{name}: HTTP {exc.code} from SEC.") from exc
        except (OSError, HTTPException) as exc:
            raise ValueError(f"{name}: SEC transport error ({exc}).") from exc
        source["received_at"] = _now().isoformat()
        if len(body) > BYTE_LIMIT:
            raise ValueError(f"{name}: SEC response exceeded the byte limit.")
        (self.raw / f"{name}.json").write_bytes(body)
        try:
            data = json.loads(body)
        except (UnicodeError, ValueError) as exc:
            raise ValueError(f"{name}: expected a JSON response from SEC.") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{name}: expected a JSON object from SEC.")
        return data


def _market_issue(archive, cutoff):
    snapshot = load_market(cutoff, archive)
    if snapshot["status"] == "data_failure":
        raise ValueError("Market selection unavailable. " + " ".join(snapshot["gaps"]))
    session = session_context(cutoff)["US"]["previous_close"][:10]
    candidates = []
    for venue in snapshot["markets"]:
        mic = venue["exchange"]
        if mic not in SEC_EXCHANGE:
            continue
        prices = {p["symbol"]: p for p in venue["prices"] if p["session_date"] == session}
        for listing in venue["listings"]:
            ticker = listing["symbol"]
            # The archive validator ties this flag to active USD domestic common-stock
            # metadata, FIGI and the same issue's official unadjusted daily close.
            if listing["equity_verified"] and ticker in prices:
                candidates.append((ticker, mic, listing, prices[ticker]))
    if not candidates:
        raise ValueError(f"No verified US common issue has an official close for {session}.")
    ticker, mic, listing, price = min(candidates, key=lambda item: item[:2])
    return {"snapshot_id": snapshot["snapshot_id"], "snapshot_at": snapshot["snapshot_at"],
            "ticker": ticker, "mic": mic, "name": listing["name"], "composite_figi": listing["composite_figi"],
            "currency": price["currency"], "session_date": session, "close": price["close"],
            "price_available_at": price["available_at"]}


def _issuer(mapping, market_issue=None):
    fields = mapping["fields"]
    if not isinstance(fields, list) or any(fields.count(f) != 1 for f in ("cik", "name", "ticker", "exchange")):
        raise ValueError("SEC issuer mapping has unexpected columns.")
    target = None if market_issue is None else (market_issue["ticker"], SEC_EXCHANGE[market_issue["mic"]])
    candidates = []
    for row in mapping["data"]:
        if not isinstance(row, list) or len(row) != len(fields):
            raise ValueError("Incomplete SEC listing row.")
        item = dict(zip(fields, row))
        if target is not None and (item["ticker"], item["exchange"]) != target:
            continue
        if item.get("exchange") in EXCHANGES:
            cik = str(item["cik"])
            if not (re.fullmatch(r"[0-9]{1,10}", cik) and int(cik) > 0
                    and item["ticker"] and issuer_name(item["name"])):
                raise ValueError("Incomplete SEC listing identity.")
            candidates.append((item["ticker"], int(cik), item["exchange"], item["name"]))
    if market_issue is not None:
        if len(candidates) != 1:
            raise ValueError("Expected exactly one SEC listing for the selected market ticker and exchange.")
        if issuer_name(candidates[0][3]) != issuer_name(market_issue["name"]):
            raise ValueError("Market issuer name disagrees with the SEC listing.")
    if not candidates:
        raise ValueError("No supported listing in the SEC issuer mapping.")
    ticker, cik, exchange, name = min(candidates)
    return {"cik": f"{cik:010d}", "issuer": name, "ticker": ticker, "exchange": exchange}


def _frame_issuer(capture):
    year = _now().year - 1
    url = f"{DATA}/api/xbrl/frames/us-gaap/NetIncomeLoss/USD/CY{year}.json"
    frame = capture.get("annual-frame", url)
    identity = (frame["taxonomy"], frame["tag"], frame["uom"], frame["ccp"])
    if identity != ("us-gaap", "NetIncomeLoss", "USD", f"CY{year}"):
        raise ValueError("Unexpected SEC frame identity.")
    ciks = [int(row["cik"]) for row in frame["data"] if (row.get("loc") or "").startswith("US-")]
    if not ciks or not 0 < min(ciks) < 10**10:
        raise ValueError("No valid US issuer in the SEC frame.")
    cik = f"{min(ciks):010d}"
    submissions = capture.get("submissions", f"{DATA}/submissions/CIK{cik}.json")
    pairs = zip(submissions["tickers"], submissions["exchanges"])
    listings = sorted((ticker, exchange) for ticker, exchange in pairs if ticker and exchange in EXCHANGES)
    if not listings:
        raise ValueError("First US issuer in the SEC frame has no supported mapped listing.")
    ticker, exchange = listings[0]
    return {"cik": cik, "issuer": submissions["name"], "ticker": ticker, "exchange": exchange}, submissions


def _latest_annual(submissions, issuer, received_at):
    if str(submissions["cik"]).zfill(10) != issuer["cik"]:
        raise ValueError("Issuer CIK disagrees with SEC submissions.")
    name = issuer_name(submissions["name"])
    if not name or name != issuer_name(issuer["issuer"]):
        raise ValueError("Issuer name disagrees with SEC submissions.")
    symbols, exchanges = submissions["tickers"], submissions["exchanges"]
    if (not isinstance(symbols, list) or not isinstance(exchanges, list) or len(symbols) != len(exchanges)
            or list(zip(symbols, exchanges)).count((issuer["ticker"], issuer["exchange"])) != 1):
        raise ValueError("Ticker or exchange disagrees with SEC submissions.")
    recent = submissions["filings"]["recent"]
    columns = [recent[key] for key in ("form", "reportDate", "acceptanceDateTime", "accessionNumber")]
    if len({len(column) for column in columns}) != 1:
        raise ValueError("Unequal SEC submissions columns.")
    candidates = []
    for form, end, accepted, accession in zip(*columns):
        if form not in FORMS:
            continue
        accepted_at = _instant(accepted)
        if accepted_at > received_at:
            continue
        if not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession):
            raise ValueError("Invalid annual filing accession.")
        if date.fromisoformat(end) > accepted_at.date():
            raise ValueError("Annual reporting period ends after filing acceptance.")
        candidates.append((end, accepted_at, accession, form))
    if not candidates:
        raise ValueError("No accepted annual report in the recent submissions window.")
    end, accepted_at, accession, form = max(candidates)
    url = f"https://www.sec.gov/Archives/edgar/data/{int(issuer['cik'])}/{accession}-index.html"
    return {"period_end": end, "accepted_at": accepted_at.isoformat(), "accession": accession,
            "form": form, "source_url": url}


def _annual_value(data, issuer, filing, concept):
    if (str(data["cik"]).zfill(10), data["taxonomy"], data["tag"]) != (issuer["cik"], "us-gaap", concept):
        raise ValueError(f"{concept}: SEC concept identity mismatch.")
    values = set()
    for row in data["units"].get("USD", []):
        if (row["accn"], row["form"], row["end"]) != (filing["accession"], filing["form"], filing["period_end"]):
            continue
        start = row.get("start")
        if not start:
            continue
        days = (date.fromisoformat(row["end"]) - date.fromisoformat(start)).days + 1
        if days not in (364, 365, 366, 371):
            continue
        value = row["val"]
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{concept}: invalid numeric value.")
        values.add((start, value))
    if len(values) != 1:
        raise ValueError(f"{concept}: expected one unambiguous annual USD value for {filing['accession']}.")
    start, value = values.pop()
    return {**issuer, **filing, "taxonomy": "us-gaap", "concept": concept,
            "value": value, "unit": "USD", "period_start": start}


def _collect(capture, universe, market_archive):
    facts, gaps = [], [SCOPE]
    market_issue = None
    try:
        if universe == "annual-frame":
            issuer, submissions = _frame_issuer(capture)
        else:
            if universe == "verified-market":
                market_issue = _market_issue(market_archive, _now())
            issuer = _issuer(capture.get("issuer-map", MAPPING), market_issue)
            submissions = capture.get("submissions", f"{DATA}/submissions/CIK{issuer['cik']}.json")
        cik_path = f"CIK{issuer['cik']}"
        filing = _latest_annual(submissions, issuer, _instant(capture.sources[-1]["received_at"]))
        for concept in CONCEPTS:
            url = f"{DATA}/api/xbrl/companyconcept/{cik_path}/us-gaap/{concept}.json"
            try:
                data = capture.get(concept, url)
            except ValueError as exc:
                if capture.sources[-1].get("http_status") == 404:
                    gaps.append(str(exc))
                    continue
                raise
            try:
                facts.append(_annual_value(data, issuer, filing, concept))
            except ValueError as exc:
                gaps.append(str(exc))
    except (ImportError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        gaps.append(f"SEC capture incomplete: {exc}")
    result = _result(facts, gaps)
    if market_issue is not None:
        result["market_issue"] = market_issue
    return result


def refresh(archive: Path, contact: str, universe: str = "listing-map", *,
            market_archive: Path = DEFAULT_MARKET_ARCHIVE) -> dict:
    """Capture one slice now. The caller cannot set an earlier observation time."""
    if not contact or not contact.strip() or not contact.isascii() or not contact.isprintable():
        raise ValueError("Supply a public operator contact for the SEC User-Agent.")
    if universe not in ("listing-map", "annual-frame", "verified-market"):
        raise ValueError("Unknown SEC selection universe.")
    archive = Path(archive)
    archive.mkdir(parents=True, exist_ok=True)
    with (archive / ".refresh.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sum(path.is_dir() for path in archive.iterdir()) >= SNAPSHOT_LIMIT:
            raise ValueError("Archive reached its capture limit. Retain it and select a new archive.")
        with tempfile.TemporaryDirectory(dir=archive, prefix=".stage-") as stage:
            path = Path(stage)
            capture = _Capture(path, contact)
            result = _collect(capture, universe, market_archive)
            observed = _now()
            stamp = observed.isoformat()
            for fact in result["facts"]:
                fact["observed_at"] = stamp
            (path / "raw" / "sources.json").write_text(json.dumps(capture.sources, indent=2))
            normal = path / "normalized"
            normal.mkdir()
            snapshot = {"version": 1, "observed_at": stamp, "universe": universe, **result}
            (normal / "filings.json").write_text(json.dumps(snapshot, indent=2, allow_nan=False))
            path.rename(archive / observed.strftime(STAMP_FORMAT))
    return result


def _check_market_issue(issue, facts, observed):
    price_time = _instant(issue["price_available_at"])
    positive(issue["close"])
    session_day(issue["session_date"], price_time)
    if (not re.fullmatch("[0-9a-f]{64}", issue["snapshot_id"])
            or not price_time <= _instant(issue["snapshot_at"]) <= observed
            or not all(isinstance(issue[k], str) and issue[k].strip() for k in ("ticker", "name", "composite_figi"))
            or issue["mic"] not in SEC_EXCHANGE or issue["currency"] != "USD"):
        raise ValueError("Invalid archived market selection.")
    identity = (issue["ticker"], SEC_EXCHANGE[issue["mic"]], issuer_name(issue["name"]))
    if any((f["ticker"], f["exchange"], issuer_name(f["issuer"])) != identity for f in facts):
        raise ValueError("Archived SEC filing disagrees with the selected market issue.")


def load_filings(as_of: datetime, archive: Path) -> dict:
    """Read the last completed capture known by cutoff, including failed refreshes."""
    cutoff = _utc(as_of)
    latest = None
    try:
        for path in Path(archive).glob("[0-9]*Z"):
            observed = datetime.strptime(path.name, STAMP_FORMAT).replace(tzinfo=timezone.utc)
            if observed <= cutoff and (latest is None or path.name > latest.name):
                latest = path
        if latest is None:
            return _result([], ["No SEC capture was available at this cutoff."])
        snapshot = json.loads((latest / "normalized" / "filings.json").read_bytes())
        observed = _instant(snapshot["observed_at"])
        if snapshot["version"] != 1 or observed.strftime(STAMP_FORMAT) != latest.name:
            raise ValueError("Unexpected capture version or time.")
        facts, gaps = snapshot["facts"], snapshot["gaps"]
        if not isinstance(facts, list) or not isinstance(gaps, list) or not all(isinstance(g, str) for g in gaps):
            raise ValueError("Invalid capture contents.")
        for fact in facts:
            text_fields = ("cik", "issuer", "ticker", "exchange", "taxonomy", "concept", "unit",
                           "period_start", "period_end", "form", "accession", "source_url")
            if not all(isinstance(fact[key], str) and fact[key] for key in text_fields):
                raise ValueError("Incomplete archived fact.")
            if type(fact["value"]) not in (int, float) or not math.isfinite(fact["value"]):
                raise ValueError("Invalid archived numeric value.")
            if _instant(fact["accepted_at"]) > observed or _instant(fact["observed_at"]) != observed:
                raise ValueError("Invalid fact availability time.")
        result = _result(facts, gaps)
        if snapshot.get("universe") == "verified-market" and (facts or "market_issue" in snapshot):
            issue = snapshot["market_issue"]
            _check_market_issue(issue, facts, observed)
            result["market_issue"] = issue
        return result
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        return _result([], [f"SEC capture could not be read: {exc}"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("refresh", help="make one bounded SEC capture")
    fetch.add_argument("--contact", required=True, help="public operator contact for SEC requests")
    fetch.add_argument("--universe", choices=("listing-map", "annual-frame", "verified-market"), default="listing-map")
    fetch.add_argument("--market-archive", type=Path, default=DEFAULT_MARKET_ARCHIVE,
                       help="validated local market archive used by the verified-market universe")
    read = commands.add_parser("show", help="read an archived slice without network access")
    read.add_argument("--as-of", type=_instant, default=None, help="ISO timestamp with time zone")
    for command in (read, fetch):
        command.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    args = parser.parse_args()
    try:
        if args.command == "refresh":
            result = refresh(args.archive, args.contact, args.universe, market_archive=args.market_archive)
        else:
            result = load_filings(args.as_of or _now(), args.archive)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["facts"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
