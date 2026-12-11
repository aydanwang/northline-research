"""One private US prior-close option sample. Only explicit refresh can use the network."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import fcntl
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from urllib.parse import urlencode

from .evidence_packets import _market_evidence
from .market import DATE_FORMAT, load_market, publication_lock, publish_immutable
from .market.providers import ET, now
from .rules import instant, utc


DEFAULT_ARCHIVE = Path("var/options")
MAX_INPUT = 256 * 1024
MAX_FILE = 512 * 1024
MAX_FILES = 256
MAX_BYTES = 32 * 1024 * 1024
MAX_CONTRACTS = 256
STRIKES = 8
DTE_TARGETS = (45, 90, 180, 365)
NAME = re.compile(r"(\d{8}T\d{12}Z)-([a-f0-9]{64})\.json")
NETWORK = "marketdata-historical"
LOCAL = "local-import"
ENDPOINT = "https://api.marketdata.app/v1/options/chain/"
COLUMNS = ("optionSymbol", "underlying", "expiration", "side", "strike", "bid", "ask", "updated", "delta")
SCOPE = ("Prior-close research only. One US listing and a limited sample of standard equity options. "
         "Other listings and Canada are uncovered. Historical quotes do not establish execution prices.")
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError,
          StopIteration, RecursionError, ImportError, subprocess.TimeoutExpired)


class _Gap(RuntimeError):
    """Only fixed, safe diagnostic text may be included in a report."""


def _check(condition, message):
    if not condition:
        raise _Gap(message)


def _unique(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs), "Duplicate JSON property in option data.")
    return obj


def _float(value):
    _check(re.fullmatch(r"-?[0-9]{1,8}\.[0-9]{1,16}", value), "Invalid numeric option field.")
    return Decimal(value)


def _json(raw):
    obj = json.loads(raw, object_pairs_hook=_unique, parse_float=_float, parse_constant=_float)
    _check(isinstance(obj, dict), "Expected an option data object.")
    return obj


def _timestamp(value):
    _check(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-5][0-9])", value),
           "Expected a dated option timestamp with timezone.")
    return instant(value)


def _prior_close(as_of):
    # Match the market's US completed-session rule independently of Canadian closures.
    day = as_of.astimezone(ET).date()
    calendar = _calendar(day)
    _check(calendar.is_session(day), "US option research requires a US session on the cutoff date.")
    prior = day if calendar.session_close(day) <= as_of else calendar.previous_session(day)
    return utc(calendar.session_close(prior).to_pydatetime())


@lru_cache(maxsize=2)
def _calendar(day):
    from exchange_calendars import get_calendar

    return get_calendar("XNYS", start=day - timedelta(days=30), end=day + timedelta(days=1461))


def _context(as_of, market):
    """Share the listing, independent enumeration and source checks with equity evidence."""
    close = _prior_close(as_of)
    try:
        _check(not market.get("synthetic") and "kind" not in market
               and type(market["schema_version"]) is int, "Invalid market provenance.")
        security, price, _ = _market_evidence(as_of, market, close)
        _check(market["daily_history"][0]["basis"]["verified"] is True
               and re.fullmatch("[A-Z]{1,6}", security["ticker"]),
               "An unambiguous standard option root and verified price basis are required.")
    except ERRORS as exc:
        raise _Gap("No current, independently enumerated and corroborated US common equity.") from exc
    underlying = {k: security[k] for k in ("ticker", "mic", "composite_figi", "country", "currency")}
    binding = dict(underlying=underlying, session_date=price["session_date"],
                   market_snapshot_id=price["snapshot_id"], market_snapshot_at=price["snapshot_at"])
    return binding, close, _calendar(as_of.astimezone(ET).date())


def _url(binding):
    # The provider decides demo availability. Never substitute a demo ticker for the selected issue.
    query = urlencode({"date": binding["session_date"], "dte": ",".join(map(str, DTE_TARGETS)), "strikeLimit": STRIKES,
                       "nonstandard": "false", "minBid": "0.01", "columns": ",".join(COLUMNS)})
    return ENDPOINT + binding["underlying"]["ticker"] + "/?" + query


def _released(close, calendar, at):
    first = calendar.session_open(calendar.next_session(close.date())) + timedelta(seconds=1)
    _check(at >= first, "The no-key prior close is unavailable before the next US open plus one second "
                        "(09:30:01 Eastern). A licensed local observation is required earlier.")


def _download(url):
    # No curlrc, tokens, redirects or retries. This API also uses 203 for cached success.
    result = subprocess.run(
        ["curl", "-q", "--silent", "--max-time", "10", "--connect-timeout", "4",
         "--max-filesize", str(MAX_INPUT), "--proto", "=https", "--write-out", "\n%{http_code}", url],
        capture_output=True, timeout=12, check=False,
    )
    body, _, status = result.stdout.rpartition(b"\n")
    _check(not result.returncode and len(body) <= MAX_INPUT, "Option request failed or exceeded its limit.")
    _check(status != b"429", "Option provider rate limit. No retry attempted.")
    _check(status in (b"200", b"203"), "No successful no-key option response for this listing.")
    return body


def _read(path, limit):
    with open(Path(path), "rb", opener=_open_local) as file:
        info = os.fstat(file.fileno())
        _check(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit, "Invalid option file or size.")
        raw = file.read(limit + 1)
        _check(len(raw) == info.st_size, "Option file changed while reading.")
        return raw


def _open_local(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)


def _number(value):
    _check(type(value) in (int, Decimal), "Expected a provider number.")
    return format(value, "f") if isinstance(value, Decimal) else str(value)


def _epoch(value):
    _check(type(value) is int, "Invalid option timestamp.")
    return datetime.fromtimestamp(value, timezone.utc)


def _provider_rows(obj, binding, close, calendar):
    _check(obj.pop("s", "ok") == "ok" and set(obj) in (set(COLUMNS), set(COLUMNS) - {"delta"}),
           "Missing or unexpected option provider columns.")
    count = len(obj["optionSymbol"])
    _check(0 < count <= len(DTE_TARGETS) * STRIKES * 2
           and all(isinstance(column, list) and len(column) == count for column in obj.values()),
           "Empty, oversized or uneven option provider response.")
    strikes = {}
    for i in range(count):
        row = {key: column[i] for key, column in obj.items()}
        expiry = _epoch(row["expiration"])
        quote = _epoch(row["updated"])
        _check(row["underlying"] == binding["underlying"]["ticker"] and quote == close,
               "Option underlying or provider close timestamp does not match.")
        _check(calendar.session_close(expiry.date()) == expiry, "Unexpected equity option settlement time.")
        strikes.setdefault(expiry, set()).add(row["strike"])
        _check(len(strikes) <= len(DTE_TARGETS) and len(strikes[expiry]) <= STRIKES,
               "Option provider exceeded the requested expiry or strike limits.")
        # nonstandard=false, the exact OCC root, and standard US equity specifications.
        yield dict(option_symbol=row["optionSymbol"], right=row["side"], expiry=expiry.date().isoformat(),
                   strike=_number(row["strike"]), bid=_number(row["bid"]), ask=_number(row["ask"]),
                   delta=None if row.get("delta") is None else _number(row["delta"]),
                   standard=True, multiplier=100, quote_at=quote.isoformat())


def _import_rows(obj, binding, close, observed):
    _check(set(obj) == {"schema_version", "underlying", "observed_at", "source_url", "contracts"}
           and type(obj["schema_version"]) is int and obj["schema_version"] == 1
           and obj["underlying"] == binding["underlying"], "Local option schema or listing mismatch.")
    url = obj["source_url"]
    _check(len(url) <= 256 and re.fullmatch(r"https://(?:[a-z0-9-]+\.)+[a-z]{2,63}(?:/[A-Za-z0-9._/-]*)?", url),
           "Use a public HTTPS provenance link without credentials or query parameters.")
    source_at = _timestamp(obj["observed_at"])
    _check(close <= source_at <= observed, "Local option source observation is stale or in the future.")
    rows = obj["contracts"]
    _check(isinstance(rows, list) and 0 < len(rows) <= MAX_CONTRACTS, "Invalid local option contract count.")
    return url, source_at, rows


def _price(value, scale):
    _check(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.[0-9]{1,16})?", value),
           "Invalid option price.")
    amount = Decimal(value)
    _check(amount > 0 and (amount * scale) % 1 == 0, "Non-positive or over-precise option price.")
    return amount


def _contract(row, underlying, close, calendar, as_of):
    required = {"option_symbol", "right", "expiry", "strike", "bid", "ask", "standard", "multiplier", "quote_at"}
    _check(isinstance(row, dict) and set(row) in (required, required | {"delta"})
           and row["right"] in ("call", "put") and row["standard"] is True
           and type(row["multiplier"]) is int and row["multiplier"] == 100,
           "Invalid or nonstandard option contract.")
    expiry = date.fromisoformat(row["expiry"])
    _check(expiry.isoformat() == row["expiry"] and expiry > as_of.astimezone(ET).date()
           and calendar.is_session(expiry), "Expired, same-day or invalid option expiry.")
    strike = _price(row["strike"], 1000)
    symbol = f"{underlying['ticker']}{expiry:%y%m%d}{row['right'][0].upper()}{int(strike * 1000):08d}"
    _check(row["option_symbol"] == symbol, "Option symbol conflicts with listing, expiry, right or strike.")
    _check(_price(row["bid"], 100) <= _price(row["ask"], 100), "Crossed option quote.")
    delta = row.get("delta")
    if delta is not None:
        _check(isinstance(delta, str) and re.fullmatch(r"-?[01](?:\.[0-9]{1,16})?", delta)
               and (0 <= Decimal(delta) <= 1 if row["right"] == "call" else -1 <= Decimal(delta) <= 0),
               "Invalid or contradictory signed option delta.")
    quote = _timestamp(row["quote_at"])
    _check(close - timedelta(minutes=1) <= quote <= close, "Option quote outside the prior closing minute.")
    return dict(row, **underlying, delta=delta, quote_at=quote.isoformat())


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _decode(record, context, stamp, as_of):
    """Derive results anew from the exact archived input on every read."""
    binding, close, calendar = context
    _check(set(record) == set(binding) | {"schema_version", "snapshot_at", "observed_at", "source_id",
                                          "source_sha256", "url", "raw"}
           and type(record["schema_version"]) is int and record["schema_version"] == 1
           and all(record[k] == v for k, v in binding.items()), "Option archive or market snapshot mismatch.")
    observed = _timestamp(record["observed_at"])
    _check(_timestamp(record["snapshot_at"]) == stamp <= as_of
           and instant(binding["market_snapshot_at"]) <= observed <= stamp,
           "Invalid option observation or capture time.")
    raw = record["raw"].encode("utf-8")
    _check(len(raw) <= MAX_INPUT and _digest(raw) == record["source_sha256"], "Invalid option source digest.")
    obj = _json(raw)
    source_id = record["source_id"]
    gaps = [SCOPE]
    if source_id == NETWORK:
        _released(close, calendar, observed)
        url, source_at = _url(binding), observed
        rows = _provider_rows(obj, binding, close, calendar)
    else:
        _check(source_id == LOCAL, "Unknown option source.")
        url, source_at, rows = _import_rows(obj, binding, close, observed)
        gaps.append("Local import. Provider attribution, licensing and original receipt time are operator-supplied.")
    _check(url == record["url"], "Invalid option source URL.")
    contracts = []
    for row in rows:
        contract = _contract(row, binding["underlying"], close, calendar, as_of)
        contracts.append(dict(contract, observed_at=observed.isoformat(), source_id=source_id))
    _check(len({c["option_symbol"] for c in contracts}) == len(contracts), "Duplicate option contract.")
    if any(c["quote_at"] != close.isoformat() for c in contracts):
        gaps.append("Some imported quotes precede the official close by up to 60 seconds.")
    if any(c["delta"] is None for c in contracts):
        gaps.append("One or more option deltas are unavailable.")
    source = dict(source_id=source_id, url=url, sha256=record["source_sha256"],
                  retrieved_at=observed.isoformat(), source_observed_at=source_at.isoformat())
    return dict(binding, schema_version=1, status="partial", snapshot_at=stamp.isoformat(),
                observed_at=observed.isoformat(), quote_kind="prior_close", contracts=contracts,
                sources=[source], gaps=gaps)


def _files(archive):
    files, total = [], 0
    _check(not archive.is_symlink(), "Use a dedicated local option directory.")
    with publication_lock(archive, fcntl.LOCK_SH | fcntl.LOCK_NB), os.scandir(archive) as entries:
        for index, item in enumerate(entries):
            _check(index < MAX_FILES + 2, "Too many entries in option archive.")
            if item.name == ".refresh.lock" or (item.name.startswith(".capture-") and ".pending-" not in item.name):
                continue
            match = NAME.fullmatch(item.name)
            _check(match and item.is_file(follow_symlinks=False), "Unexpected or pending option archive entry.")
            stamp = datetime.strptime(match[1], DATE_FORMAT).replace(tzinfo=timezone.utc)
            files.append((stamp, Path(item.path), match[2]))
            total += item.stat(follow_symlinks=False).st_size
    _check(len(files) <= MAX_FILES and total <= MAX_BYTES, "Option archive exceeds capacity.")
    return sorted(files), total


def _current(files, as_of, context):
    """One immutable observation per exact market capture. Never fall back from a bad version."""
    market_at = instant(context[0]["market_snapshot_at"])
    eligible = [entry for entry in files if market_at <= entry[0] <= as_of]
    if not eligible:
        return None, None
    _check(len(eligible) == 1, "Conflicting option versions in the market observation window.")
    stamp, path, digest = eligible[0]
    payload = _read(path, MAX_FILE)
    _check(_digest(payload) == digest, "Invalid option archive checksum.")
    result = _decode(_json(payload.decode("utf-8")), context, stamp, as_of)
    return path, dict(result, snapshot_id=digest)


def load_chain(as_of: datetime, archive: Path, market: dict) -> dict:
    """Offline replay against the validated load_market result at this same cutoff."""
    cutoff = utc(as_of)
    try:
        context = _context(cutoff, market)
        files, _ = _files(Path(archive))
        _, result = _current(files, cutoff, context)
        _check(result, "No option capture for this market snapshot by the requested cutoff.")
        return result
    except _Gap as exc:
        message = str(exc)
    except FileNotFoundError:
        message = "Option archive or capture is missing."
    except ERRORS:
        message = "Option capture is unreadable or invalid."
    return dict(schema_version=1, status="data_failure", contracts=[], sources=[], gaps=[message],
                snapshot_at=None, snapshot_id=None, observed_at=None, market_snapshot_id=None,
                market_snapshot_at=None, session_date=None, underlying=None, quote_kind=None)


def refresh(archive: Path, market: dict, *, import_path: Path | None = None,
            publish_before: datetime | None = None) -> Path:
    """Capture one bounded response or local input. No retries, scheduling or paid path."""
    archive = Path(archive)
    try:
        started = now()
        deadline = utc(publish_before) if publish_before is not None else None
        _check(deadline is None or started < deadline, "Option capture deadline reached.")
        context = _context(started, market)
        binding, close, calendar = context
        archive.mkdir(mode=0o700, parents=True, exist_ok=True)
        _check(not archive.is_symlink(), "Use a dedicated local option directory.")
        with open(archive / ".refresh.lock", "a", opener=_open_local) as lock:
            _check(stat.S_ISREG(os.fstat(lock.fileno()).st_mode), "Invalid option archive lock.")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            files, total = _files(archive)
            _check(not files or files[-1][0] <= started, "Future option capture. Check the clock.")
            path, current = _current(files, started, context)
            if path:
                if import_path is not None:
                    source = current["sources"][0]
                    _check(source["source_id"] == LOCAL and _digest(_read(import_path, MAX_INPUT)) == source["sha256"],
                           "A different option capture already exists for this market snapshot.")
                return path
            _check(len(files) < MAX_FILES and total < MAX_BYTES, "Option archive at capacity.")
            if import_path is None:
                _released(close, calendar, started)
                _check(deadline is None or now() + timedelta(seconds=12) < deadline,
                       "Insufficient time for option capture before cutoff.")
                source_id, url = NETWORK, _url(binding)
                raw = _download(url)
            else:
                source_id = LOCAL
                raw = _read(import_path, MAX_INPUT)
                url = _json(raw.decode("utf-8"))["source_url"]
            observed = now()
            _check(started <= observed, "Clock moved backward during option capture.")
            record = dict(binding, schema_version=1, source_id=source_id, source_sha256=_digest(raw),
                          url=url, observed_at=observed.isoformat(), raw=raw.decode("utf-8"),
                          snapshot_at=observed.isoformat())
            _decode(record, context, observed, observed)
            stamp = utc(now())
            _check(observed <= stamp and _prior_close(stamp) == close,
                   "Market session or clock changed during option capture.")
            record["snapshot_at"] = stamp.isoformat()
            payload = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            _check(len(payload) <= MAX_FILE and total + len(payload) <= MAX_BYTES, "Option archive at capacity.")
            path = archive / f"{stamp.strftime(DATE_FORMAT)}-{_digest(payload)}.json"
            publish_immutable(path, payload, stamp, deadline)
            return path
    except ERRORS as exc:
        raise RuntimeError("Could not capture option data. Check the input, archive, connection and clock.") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description="Capture or inspect a private prior-close option sample.")
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("refresh", help="capture once or reuse this market snapshot's observation")
    capture.add_argument("--import-json", type=Path, help="read a licensed local JSON file without network access")
    inspect = commands.add_parser("inspect", help="verify historical coverage offline")
    inspect.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    for command in (capture, inspect):
        command.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
        command.add_argument("--market-archive", type=Path, default=Path("var/market"))
    args = parser.parse_args(argv)
    try:
        cutoff = utc(args.as_of) if args.command == "inspect" else now()
        if args.command == "inspect" and cutoff > now():
            parser.exit(2, "Option replay cutoff is in the future.\n")
        market = load_market(cutoff, args.market_archive)
        if args.command == "refresh":
            refresh(args.archive, market, import_path=args.import_json)
            cutoff = now()
            market = load_market(cutoff, args.market_archive)
        result = load_chain(cutoff, args.archive, market)
    except (RuntimeError, ValueError) as exc:
        parser.exit(2, f"option capture failed ({exc})\n")
    result["contract_count"] = len(result.pop("contracts"))
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "partial" else 2


if __name__ == "__main__":
    raise SystemExit(main())
