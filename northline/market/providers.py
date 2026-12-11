"""Bounded public inputs for one private market observation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from zoneinfo import ZoneInfo


ET = ZoneInfo("America/New_York")
FD = "https://raw.githubusercontent.com/JerBouma/FinanceDatabase"
REF = "https://api.github.com/repos/JerBouma/FinanceDatabase/git/ref/heads/main"
CSE = "https://market-reports-primary.thecse.com"
CSE_INDEX = "https://thecse.com/api/activity-summaries/"
SEP = "https://api.sharadar.com/v1.0/data/"
VENUES = {
    "XNAS": ("US", "Nasdaq", ("NMS", "NGM", "NCM"), ""),
    "XNYS": ("US", "New York Stock Exchange", ("NYQ",), ""),
    "XASE": ("US", "NYSE American", ("ASE",), ""),
    "ARCX": ("US", "NYSE Arca", ("PCX",), ""),
    "BATS": ("US", "Cboe BZX", ("BTS",), ""),
    "XTSE": ("CA", "Toronto Stock Exchange", ("TOR",), ".TO"),
    "XTSX": ("CA", "TSX Venture Exchange", ("VAN",), ".V"),
    "XCNQ": ("CA", "Canadian Securities Exchange", ("CNQ",), ".CN"),
    "NEOE": ("CA", "Cboe Canada", ("NEO",), ".NE"),
}


def now():
    return datetime.now(timezone.utc)


class SourceError(ValueError):
    pass


def download(url, limit):
    # Use the platform CA store. -q disables personal curlrc and its retry/auth options.
    result = subprocess.run(
        ["curl", "-q", "--silent", "--show-error", "--max-time", "10", "--connect-timeout",
         "5", "--max-filesize", str(limit), "--proto", "=https", "--write-out",
         "\n%{http_code}", url],
        capture_output=True, timeout=12, check=False,
    )
    if result.returncode:
        raise SourceError(f"download failed (curl {result.returncode})")
    data, _, status = result.stdout.rpartition(b"\n")
    if status != b"200" or len(data) > limit:
        raise SourceError(f"invalid response (HTTP {status.decode('ascii', 'replace')})")
    return data


def csv_rows(data, required):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if not set(required).issubset(reader.fieldnames or ()):
        raise SourceError("required CSV columns missing")
    return reader


def positive(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,16}(?:\.\d{1,16})?", value):
        raise SourceError("invalid decimal price or ratio")
    try:
        number = Decimal(value)
    except (TypeError, InvalidOperation) as exc:
        raise SourceError("invalid price or ratio") from exc
    if not number.is_finite() or number <= 0:
        raise SourceError("non-positive or non-finite price or ratio")
    return number


def parse_directory(data, mic, code, suffix):
    fields = ("symbol", "name", "currency", "exchange", "mic", "delisted", "composite_figi")
    listings = []
    delisted = []
    for row in csv_rows(data, fields):
        symbol = row["symbol"]
        if (row["exchange"] != code or row["mic"] != mic or not symbol
                or not symbol.endswith(suffix) or not row["name"]
                or row["delisted"] not in ("True", "False")):
            raise SourceError("directory identity, suffix or listing status mismatch")
        if row["delisted"] == "True":
            delisted.append(symbol)
            continue
        currency = row["currency"] or None
        if currency is not None and not re.fullmatch("[A-Z]{3}", currency):
            raise SourceError("invalid listing currency")
        listings.append({
            "symbol": symbol[:-len(suffix)] if suffix else symbol, "provider_symbol": symbol,
            "name": row["name"], "currency": currency, "source_id": f"directory-{code}",
            "composite_figi": row["composite_figi"] or None, "equity_verified": False,
        })
    if not listings and not delisted:
        raise SourceError("empty directory")
    return listings, delisted


def issuer_name(name):
    # Only whitespace, letter case and punctuation vary across these two publishers.
    return "".join(c for c in name.casefold() if c.isalnum())


def cse_prices(data, session, markets, source, other=False):
    lines = data.decode("latin-1").splitlines()
    stamp = session.strftime("%B %d %Y")
    title = "Pure Trading" if other else "CNSX Trading"
    if not lines or lines[0].strip() != f"{title} Daily Market Summary {stamp} Closing Numbers":
        raise SourceError("wrong exchange, date or report type")
    table = [line for line in lines[2:] if line.strip()]
    header = [field.strip() for field in table[0].split("\t")] if table else []
    if header[:6] != ["Stock", "Symbol", "Vol(00s)", "High", "Low", "Close"]:
        raise SourceError("unexpected CSE header")
    if not any("Total Volume:" in line for line in lines):
        raise SourceError("incomplete CSE report")
    by_name = defaultdict(list)
    for mic, market in markets.items():
        if market["country"] == "CA" and (mic != "XCNQ") == other:
            for row in market["listings"]:
                by_name[(row["symbol"].replace("-", "."), issuer_name(row["name"]))].append((mic, row))
    prices = []
    omitted = Counter()
    seen = set()
    for line in table[1:]:
        row = [value.strip() for value in line.split("\t")]
        if row[:3] == ["Stock", "Symbol", "Bid"] or row[:2] == ["", "Trades:"]:
            break  # subsequent rows contain bids/asks and aggregate statistics
        if len(row) != len(header):
            raise SourceError("invalid CSE closing row")
        name, symbol, volume, high, low, close = row[:6]
        if symbol in seen:
            raise SourceError("duplicate CSE symbol in the same session")
        seen.add(symbol)
        matches = by_name[(symbol, issuer_name(name))]
        if len(matches) != 1 or not matches[0][1]["currency"]:
            omitted["unmatched issue or currency"] += 1
            continue
        # A carried closing value can be present without a valid regular-lot range.
        if not high or not low or not close or not re.fullmatch(r"z?[\d,]+", volume, re.I):
            omitted["no confirmed trading range or volume"] += 1
            continue
        try:
            lo, price, hi = (positive(v) for v in (low, close, high))
        except SourceError:
            omitted["non-positive or invalid price"] += 1
            continue
        if not lo <= price <= hi or int(volume.lower().lstrip("z").replace(",", "")) == 0:
            omitted["close outside range or no volume"] += 1
            continue
        mic, listing = matches[0]
        prices.append({
            "country": "CA", "exchange": mic, "trading_venue": "XCNQ", "symbol": listing["symbol"],
            "provider_symbol": symbol, "currency": listing["currency"],
            "session_date": session.isoformat(), "close": str(price),
            "adjustment": "unadjusted", "kind": "venue_daily_close", "interval": "1d",
            "source_id": source["source_id"], "available_at": source["retrieved_at"],
        })
    return sorted(prices, key=lambda p: p["symbol"]), dict(omitted)


def get_canadian_prices(markets, fetch, end, gaps):
    blob, _ = fetch("cse-index", CSE_INDEX, 2_000_000)
    index = json.loads(blob)
    for key, group, other in (("dailyCSE", "CSEListed", False), ("dailyOther", "CSEOther", True)):
        try:
            prefix = f"{group}.Daily.Market.Summary."
            sessions = [date.fromisoformat(name[len(prefix):-4]) for name in index[key]["contents"]
                        if re.fullmatch(re.escape(prefix) + r"\d{4}-\d{2}-\d{2}\.txt", name)]
            eligible = [s for s in sessions if end - timedelta(days=6) <= s <= end and s.weekday() < 5]
            if not eligible:
                raise SourceError("no published session in seven calendar days")
            session = max(eligible)
            url = f"{CSE}/{group}/Daily/Summary/{prefix}{session}.txt"
            blob, source = fetch("cse-other" if other else "cse-closes", url, 2_000_000)
            prices, omissions = cse_prices(blob, session, markets, source, other=other)
            for price in prices:
                markets[price["exchange"]]["prices"].append(price)
            source.update(session_date=session.isoformat(), excluded=omissions)
        except SOURCE_ERRORS as exc:
            gaps.append(f"{group} venue closes unavailable ({exc}).")


def verify_basis(bars, action_rows, ticker):
    """Compare the same session's as-traded and adjusted close across effective splits."""
    gaps = []
    splits = []
    dates = {bar["session_date"] for bar in bars}
    if len(dates) != len(bars) or not dates:
        raise SourceError("missing or duplicate daily session")
    for action in action_rows:
        if action["ticker"] != ticker or not min(dates) <= action["date"] <= max(dates):
            raise SourceError("action ticker or date outside query window")
        if action["action"] == "split":
            if action["date"] not in dates:
                gaps.append("No close on the effective split session.")
            splits.append({"session_date": action["date"], "ratio": str(positive(action["value"]))})
        elif action["action"] != "dividend":
            gaps.append(f"Unverified corporate action {action['action']} on {action['date']}.")
    for bar in bars:
        factor = Decimal(1)
        for event in splits:
            if event["session_date"] > bar["session_date"]:
                factor *= Decimal(event["ratio"])
        expected = positive(bar["close_unadjusted"]) / factor
        # Allow provider rounding while preserving sensitivity to low-priced splits.
        tolerance = min(Decimal("0.005"), expected * Decimal("0.0001")) if factor != 1 else 0
        if abs(positive(bar["close"]) - expected) > tolerance:
            gaps.append(f"Unreconciled split basis on {bar['session_date']}.")
            break
    return {
        "verified": not gaps, "method": "provider split-adjusted close reconciled to same-session raw close and effective splits",
        "source_url": "https://sharadar.com/docs/stocks", "actions_source_id": "us-actions",
        "splits": sorted(splits, key=lambda s: s["session_date"]), "gaps": gaps,
    }


def get_series(markets, fetch, end):
    # Query all accessible symbols, independently of the listing directory or teaching sources.
    start = end - timedelta(days=100)
    def table(table_name, source_id, fields, params, limit):
        query = urlencode(dict(format="csv", fields=",".join(fields), limit=limit, **params))
        url = SEP + table_name + "?" + query
        data, source = fetch(source_id, url + "&api_key=test-api-key", 320_000, public_url=url)
        rows = list(csv_rows(data, fields))
        if len(rows) >= limit:
            raise SourceError("bounded table response reached its row cap")
        return rows, source

    coverage, _ = table("stocks", "us-coverage", ("ticker", "date"),
                        {"from": (end - timedelta(days=6)).isoformat(), "to": end.isoformat()}, 512)
    symbols = {r["ticker"] for r in coverage if end - timedelta(days=6) <= date.fromisoformat(r["date"]) <= end}
    eligible = sorted({r["symbol"] for m in markets.values() if m["country"] == "US"
                       for r in m["listings"] if r["composite_figi"] and r["symbol"] in symbols})
    if not eligible:
        raise SourceError("no overlap between the public price sample and US directory")
    ticker = eligible[0]
    fields = ("ticker", "date", "close", "closeunadj", "lastupdated")
    rows, price_source = table("stocks", "us-prices", fields,
                               {"from": start.isoformat(), "to": end.isoformat(), "ticker": ticker}, 128)
    if not rows or any(row["ticker"] != ticker for row in rows):
        raise SourceError("missing or conflicting price identity")
    meta_fields = ("table", "ticker", "name", "exchange", "isdelisted", "currency", "figi", "category")
    metadata, meta_source = table("tickers", "us-identity", meta_fields, {"ticker": ticker}, 32)
    active = [r for r in metadata if r["table"] == "stocks" and r["ticker"] == ticker
              and r["isdelisted"] == "N" and r["category"] == "Domestic Common Stock"
              and r["currency"] == "USD" and r["figi"]]
    if len(active) != 1:
        raise SourceError("public sample lacks unambiguous common-stock identity")
    meta = active[0]
    meta_source["issue"] = meta
    mic = {"NASDAQ": "XNAS", "NYSE": "XNYS", "NYSEMKT": "XASE"}.get(meta["exchange"])
    market = markets.get(mic)
    matches = [r for r in (market["listings"] if market else []) if r["symbol"] == ticker
               and r["currency"] == meta["currency"] and r["composite_figi"] == meta["figi"]
               and issuer_name(r["name"]) == issuer_name(meta["name"])]
    if len(matches) != 1:
        raise SourceError("ticker, issuer, exchange, currency and issue FIGI did not match the directory")
    listing = matches[0]
    bars = []
    for row in rows:
        session = date.fromisoformat(row["date"])
        updated = date.fromisoformat(row["lastupdated"])
        observed_date = datetime.fromisoformat(price_source["retrieved_at"]).astimezone(ET).date()
        if not start <= session <= end or not session <= updated <= observed_date or session.weekday() > 4:
            raise SourceError("price session or revision date outside observation window")
        bars.append({
            "session_date": session.isoformat(), "close": str(positive(row["close"])),
            "close_unadjusted": str(positive(row["closeunadj"])),
            "provider_updated_date": updated.isoformat(), "available_at": price_source["retrieved_at"],
        })
    bars.sort(key=lambda r: r["session_date"])
    actions, action_source = table("actions", "us-actions", ("ticker", "date", "action", "value"),
                                   {"ticker": ticker, "from": bars[0]["session_date"],
                                    "to": bars[-1]["session_date"]}, 128)
    basis = verify_basis(bars, actions, ticker)
    basis["actions"] = actions
    listing["equity_verified"] = True
    series = {
        "country": "US", "exchange": mic, "symbol": ticker, "provider_symbol": ticker,
        "currency": meta["currency"], "source_id": "us-prices", "identity_source_id": "us-identity",
        "composite_figi": meta["figi"], "equity_verified": True, "interval": "1d",
        "issue_type": meta["category"],
        "adjustment": "split_adjusted", "basis": basis, "bars": bars,
        "available_at": max(s["retrieved_at"] for s in (price_source, meta_source, action_source)),
    }
    market["prices"].append({
        "country": "US", "exchange": mic, "symbol": ticker, "provider_symbol": ticker,
        "currency": meta["currency"], "source_id": "us-prices", "interval": "1d",
        "session_date": bars[-1]["session_date"], "close": bars[-1]["close_unadjusted"],
        "kind": "official_daily_close", "adjustment": "unadjusted", "available_at": series["available_at"],
    })
    return series


SOURCE_ERRORS = (ValueError, KeyError, IndexError, TypeError, AttributeError, csv.Error, OSError, subprocess.TimeoutExpired)


def collect():
    sources = []
    gaps = []
    markets = {}
    def fetch(source_id, url, limit, public_url=None):
        blob = download(url, limit)
        info = {"source_id": source_id, "url": public_url or url, "retrieved_at": now().isoformat(),
                "sha256": hashlib.sha256(blob).hexdigest()}
        sources.append(info)
        return blob, info

    revision = None
    try:
        blob, ref_source = fetch("directory-version", REF, 16_384)
        ref = json.loads(blob)["object"]
        if ref["type"] != "commit" or not re.fullmatch(r"[0-9a-f]{40}", ref["sha"]):
            raise SourceError("invalid source revision")
        revision = ref["sha"]
        ref_source["version"] = revision
    except SOURCE_ERRORS as exc:
        gaps.append(f"Directory version unavailable ({exc}).")
    for mic, (country, name, codes, suffix) in VENUES.items():
        market = {"country": country, "exchange": mic, "name": name, "listings": [], "prices": [],
                  "directory_complete": bool(revision), "delisted_provider_symbols": []}
        markets[mic] = market
        for code in codes if revision else ():
            try:
                url = f"{FD}/{revision}/database/equities/{code}.csv"
                blob, src = fetch(f"directory-{code}", url, 9_000_000)
                src["version"] = revision
                listings, delisted = parse_directory(blob, mic, code, suffix)
                market["listings"].extend(listings)
                market["delisted_provider_symbols"].extend(delisted)
            except SOURCE_ERRORS as exc:
                market["directory_complete"] = False
                gaps.append(f"{mic} directory {code} unavailable ({exc}).")
        counts = Counter(r["symbol"] for r in market["listings"])
        delisted = set(market["delisted_provider_symbols"])
        duplicates = {r["symbol"] for r in market["listings"]
                      if counts[r["symbol"]] > 1 or r["provider_symbol"] in delisted}
        if duplicates:
            gaps.append(f"{mic} withheld {len(duplicates)} ambiguous directory symbols.")
            market["directory_complete"] = False
            market["listings"] = [r for r in market["listings"] if r["symbol"] not in duplicates]
        market["listings"].sort(key=lambda r: r["symbol"])
        market["delisted_provider_symbols"].sort()

    end = now().astimezone(ET).date() - timedelta(days=1)
    gap_ca = "No Canadian split-verified daily history. CSE prices for other-listed issues describe only trading on the CSE."
    gaps.append(gap_ca)
    if any(m["country"] == "CA" and m["listings"] for m in markets.values()):
        try:
            get_canadian_prices(markets, fetch, end, gaps)
        except SOURCE_ERRORS as exc:
            gaps.append(f"CSE venue close unavailable ({exc}).")
    histories = []
    if any(r["country"] == "US" and r["listings"] for r in markets.values()):
        try:
            series = get_series(markets, fetch, end)
            histories.append(series)
            gaps.extend(series["basis"]["gaps"])
        except SOURCE_ERRORS as exc:
            gaps.append(f"US public daily history unavailable ({exc}).")
    for market in markets.values():
        market["listing_count"] = len(market["listings"])
        market["priced_count"] = len(market["prices"])
    gaps.extend([
        "The community equity directories can omit active issues and include stale mappings. US venues outside Nasdaq, NYSE, NYSE American, NYSE Arca and Cboe BZX are uncovered.",
        "US prices cover the provider's public sample only. CSE closes cover matched issues with confirmed trading and lack split adjustments.",
        "Market archive contains no filing releases or live quotes.",
    ])
    return {"schema_version": 1, "snapshot_at": now().isoformat(), "markets": list(markets.values()),
            "status": "partial" if any(m["listing_count"] for m in markets.values()) else "data_failure",
            "sources": sources, "gaps": gaps, "daily_history": histories}
