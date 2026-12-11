"""Join one enumerated US common equity to the archived SEC annual sample.

Inputs are the local load_market/load_filings results and session_context at the
same aware cutoff. The loaders establish archive provenance. The market reader
verifies the compressed file digest. The SEC collector checks submissions CIK,
ticker and exchange, then concept CIK, accession and reporting period. Neither
market provider supplies a CIK in v1. The bridge is exact ticker and mapped MIC
plus issuer names that agree after case, whitespace and ordinary punctuation
normalization. Both market providers must identify the same active issue FIGI.
A verified-market filing capture also pins its original market snapshot and
issue. Later prices may come from another snapshot of that same security.

Each SEC capture describes one selected original or amended annual filing.
Mixed versions or conflicting observations withhold the entire packet. For a
current research brief we require a capture inside the archive's 36-hour
freshness window and a fiscal end within one supported annual cycle (up to
53 weeks). These are conservative data availability limits for observation.
"""

from datetime import date, timedelta
import math
import re
from urllib.parse import parse_qs, urlsplit

from .filings import CONCEPTS, FORMS, SCOPE
from .market import STALE_AFTER
from .market.providers import ET, positive
from .market.validation import session_day, validate
from .rules import instant, utc


_MIC = {"Nasdaq": "XNAS", "NYSE": "XNYS", "NYSE American": "XASE"}
_DESCRIPTIONS = {
    "NetIncomeLoss": "Reported annual net income or loss.",
    "NetCashProvidedByUsedInOperatingActivities": "Reported annual net cash provided by or used in operating activities.",
}
_ANNUAL_DAYS = (364, 365, 366, 371)
_COVERAGE_NOTES = {
    SCOPE,
    # Original v1 archives used this wording before the SEC scope note changed.
    "One mapped US listing, annual USD facts only. Other issuers, Canadian listings, "
    "quarterly and non-USD figures are outside this sample.",
    *(c + ": HTTP 404 from SEC." for c in CONCEPTS),
}


class _EvidenceGap(ValueError):
    """A safe, displayable explanation for withholding the packet."""


def _require(condition, detail):
    if not condition:
        raise _EvidenceGap(detail)


def _name(value):
    # Preserve words, qualifiers, ampersands and share-class distinctions.
    _require(isinstance(value, str) and 0 < len(value) <= 200 and value.isprintable()
             and any(c.isalnum() for c in value), "Missing or invalid issuer name.")
    return " ".join(value.casefold().replace(".", " ").replace(",", " ").split())


def _valid_figi(figi):
    """Check the issue identifier as specified at https://www.openfigi.com/about/faq."""
    if not re.fullmatch(r"[B-DF-HJ-NP-TV-Z]{2}G[0-9B-DF-HJ-NP-TV-Z]{8}[0-9]", figi):
        return False
    total = 0
    for index, char in enumerate(figi[:-1]):
        weighted = int(char, 36) * (1 + index % 2)
        total += weighted // 10 + weighted % 10
    return (-total) % 10 == int(figi[-1])


def _market_evidence(as_of, market, previous_close):
    _require(market["status"] == "partial" and market["schema_version"] == 1
             and re.fullmatch(r"[0-9a-f]{64}", market["snapshot_id"]),
             "A validated, archived market snapshot is unavailable.")
    stamp = instant(market["snapshot_at"])
    _require(previous_close <= stamp <= as_of and as_of - stamp <= STALE_AFTER,
             "Market snapshot is outside the completed-session observation window.")
    _require(len(market["daily_history"]) == 1, "Expected one corroborated US common equity.")
    series, = market["daily_history"]
    _require(0 < len(series["bars"]) < 128 and len(series["basis"]["actions"]) < 128,
             "Price history exceeds the public provider sample bounds.")
    validate(market, stamp)
    mic, ticker, figi = series["exchange"], series["symbol"], series["composite_figi"]
    _require(re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,31}", ticker)
             and _valid_figi(figi),
             "Missing or invalid security identifier.")
    venue = next(v for v in market["markets"] if v["exchange"] == mic)
    _require(venue["directory_complete"]
             and ticker not in (venue.get("changes") or {}).get("changed_identity", []),
             "Listing directory is incomplete or records a changed security identity.")
    matches = [row for v in market["markets"] if v["country"] == "US"
               for row in v["listings"] if row["symbol"] == ticker or row["composite_figi"] == figi]
    _require(len(matches) == 1, "Ticker or composite FIGI is ambiguous in the US directory.")
    listing, = matches
    price = next(p for p in venue["prices"] if p["symbol"] == ticker)
    session_day = previous_close.astimezone(ET).date()
    _require(price["session_date"] == session_day.isoformat()
             and previous_close <= instant(price["available_at"]) <= stamp,
             "Verified issue has no official close for the latest completed session.")

    sources = {source["source_id"]: source for source in market["sources"]}
    issue = sources["us-identity"]["issue"]
    used_sources = ("directory-version", listing["source_id"], "us-coverage", "us-prices", "us-identity", "us-actions")
    _require(not any(row.get("synthetic") for row in (venue, listing, price, series, issue))
             and not any(sources[k].get("synthetic") for k in used_sources),
             "Synthetic market observations cannot supply packet evidence.")
    _require(_name(listing["name"]) == _name(issue["name"]), "Market issuer names disagree.")
    # The coverage request enumerates all public symbols over a bounded window.
    # A ticker-restricted source cannot establish independent enumeration.
    coverage = parse_qs(urlsplit(sources["us-coverage"]["url"]).query,
                        keep_blank_values=True, strict_parsing=True)
    first_text, = coverage.pop("from")
    last_text, = coverage.pop("to")
    first, last = date.fromisoformat(first_text), date.fromisoformat(last_text)
    _require(coverage == {"format": ["csv"], "fields": ["ticker,date"], "limit": ["512"]}
             and last - first == timedelta(days=6) and first <= session_day <= last
             and last <= stamp.astimezone(ET).date(),
             "Independent provider coverage enumeration is unavailable.")
    source = sources[price["source_id"]]
    url = urlsplit(source["url"])
    query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True)
    _require(len(source["url"]) <= 1024 and source["url"].isascii() and source["url"].isprintable()
             and not url.fragment and set(query) == {"format", "fields", "limit", "from", "to", "ticker"}
             and all(len(v) == 1 for v in query.values())
             and query["format"] == ["csv"] and query["limit"] == ["128"]
             and query["fields"] == ["ticker,date,close,closeunadj,lastupdated"]
             and previous_close <= instant(source["retrieved_at"]),
             "Official close lacks its dated public price source.")
    security = {
        "country": "US", "mic": mic, "ticker": ticker, "composite_figi": figi,
        "issuer": listing["name"], "currency": price["currency"], "issue_type": series["issue_type"],
        "directory_source_id": listing["source_id"], "identity_source_id": series["identity_source_id"],
    }
    observation = {key: price[key] for key in
                   ("session_date", "close", "currency", "adjustment", "kind", "source_id")}
    observation.update(source_url=source["url"], snapshot_at=stamp.isoformat(),
                       available_at=instant(price["available_at"]).isoformat(), snapshot_id=market["snapshot_id"])
    # A later archive that supplies an explicit CIK must also pass that join.
    ciks = {str(row["cik"]).zfill(10) for row in (listing, issue, series) if row.get("cik") is not None}
    return security, observation, ciks


def _filing_evidence(as_of, filings, security, ciks):
    _require(filings and filings["status"] == "partial", "No available US SEC filing observation.")
    rows = filings["facts"]
    _require(isinstance(rows, list) and 1 <= len(rows) <= len(CONCEPTS),
             "Expected one annual filing with unique, bounded concepts.")
    # The collector may retain one concept if another is missing or ambiguous.
    # An explicit 404 is just missing coverage. A failed or ambiguous extraction
    # cannot substantiate a packet, even when the other concept survived.
    _require(isinstance(filings["gaps"], list) and all(gap in _COVERAGE_NOTES for gap in filings["gaps"]),
             "SEC capture reports incomplete or ambiguous filing evidence.")

    first = rows[0]
    cik, issuer, exchange = first["cik"], first["issuer"], first["exchange"]
    _require(re.fullmatch(r"[0-9]{10}", cik) and int(cik) > 0 and not ciks.difference({cik})
             and first["ticker"] == security["ticker"] and _MIC.get(exchange) == security["mic"]
             and _name(issuer) == _name(security["issuer"]),
             "SEC issuer, CIK, ticker or listing exchange does not match the verified issue.")
    accession = first["accession"]
    _require(first["form"] in FORMS and re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession)
             and first["source_url"] == f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession}-index.html",
             "SEC filing lacks its official CIK and accession citation.")
    start, end = (date.fromisoformat(first[k]) for k in ("period_start", "period_end"))
    accepted, observed = (instant(first[k]) for k in ("accepted_at", "observed_at"))
    _require(start.isoformat() == first["period_start"] and end.isoformat() == first["period_end"]
             and (end - start).days + 1 in _ANNUAL_DAYS and end <= accepted.date()
             and accepted <= observed <= as_of, "SEC annual period or availability dates are invalid at cutoff.")
    _require(as_of - observed <= STALE_AFTER
             and (as_of.astimezone(ET).date() - end).days <= max(_ANNUAL_DAYS),
             "SEC observation or annual reporting period is stale at cutoff.")
    same_filing = ("cik", "issuer", "ticker", "exchange", "form", "accession", "source_url",
                   "period_start", "period_end", "accepted_at", "observed_at")
    values = {}
    for row in rows:
        _require("kind" not in row and not row.get("synthetic"),
                 "Expected normalized SEC facts from the filing archive.")
        _require(all(row[k] == first[k] for k in same_filing),
                 "SEC facts disagree on the issuer, filing version, period or observation time.")
        concept, value = row["concept"], row["value"]
        _require(concept in CONCEPTS and row["taxonomy"] == "us-gaap" and row["unit"] == "USD"
                 and type(value) in (float, int) and math.isfinite(value),
                 "SEC observation lacks an allowed annual USD concept and finite number.")
        _require(concept not in values, "Duplicate or contradictory SEC concept observations.")
        _require(concept + ": HTTP 404 from SEC." not in filings["gaps"],
                 "SEC capture reports a missing source for an observed concept.")
        values[concept] = value
    security.update(cik=cik, sec_issuer=issuer, sec_exchange=exchange)
    facts, descriptions, concepts = {}, {}, {}
    for concept in CONCEPTS:
        if concept in values:
            key = f"F{len(facts) + 1}"
            descriptions[key] = _DESCRIPTIONS[concept]
            concepts[key] = concept
            facts[key] = (f"{_DESCRIPTIONS[concept].rstrip('.')} (us-gaap/{concept}) "
                          f"{values[concept]:,} USD, fiscal year {start} through {end}. "
                          f"SEC {first['form']} {accession}, accepted {accepted.isoformat()}, "
                          f"observed {observed.isoformat()}. {first['source_url']}")
    return facts, descriptions, concepts


def _filing_market(issue, security, current, observed):
    """Retain the historical security selected when collecting the SEC filing."""
    keys = ("mic", "ticker", "currency", "composite_figi")
    _require(not issue.get("synthetic") and all(issue[k] == security[k] for k in keys)
             and _name(issue["name"]) == _name(security["issuer"]),
             "Filing capture selected a different market security.")
    captured, available = instant(issue["snapshot_at"]), instant(issue["price_available_at"])
    day = session_day(issue["session_date"], available)
    _require(re.fullmatch(r"[0-9a-f]{64}", issue["snapshot_id"]) and available <= captured <= observed
             and day <= date.fromisoformat(current["session_date"]),
             "Filing selection market snapshot is unavailable at the filing observation.")
    close = positive(issue["close"])
    if issue["snapshot_id"] == current["snapshot_id"]:
        _require(captured == instant(current["snapshot_at"]) and available == instant(current["available_at"])
                 and issue["session_date"] == current["session_date"] and close == positive(current["close"]),
                 "Filing selection disagrees with its cited market snapshot.")
    return {**{k: issue[k] for k in (*keys, "name", "close", "session_date", "snapshot_id")},
            "snapshot_at": captured.isoformat(), "price_available_at": available.isoformat()}


def build_packets(as_of, market, filings, sessions, countries, *, gaps=None) -> list[dict]:
    """Return zero or one observational packet. Optional gaps receives scope/withholding reasons.

    Only facts/descriptions/concepts share F IDs. Price is separate market
    provenance and the display identity is separate from the model descriptions.
    """
    as_of = utc(as_of)
    diagnostics = gaps if gaps is not None else []
    try:
        if "CA" in countries and sessions.get("CA", {}).get("open") is True:
            diagnostics.append("Canadian listings lack matched filing and common-equity coverage.")
        if "US" not in countries:
            return []
        _require("US" in sessions and isinstance(sessions["US"].get("open"), bool),
                 "US session calendar is unavailable.")
        if not sessions["US"]["open"]:
            return []
        _require(all("kind" not in obj and not obj.get("synthetic") for obj in (market, filings or {})),
                 "Expected archived observations for the evidence packet.")
        session = sessions["US"]
        previous_close = instant(session["previous_close"])
        _require(session["calendar"] == "XNYS" and previous_close <= as_of,
                 "US completed-session calendar is unavailable at cutoff.")
        security, observation, ciks = _market_evidence(as_of, market, previous_close)
        facts, descriptions, concepts = _filing_evidence(as_of, filings, security, ciks)
        for missing in sorted(set(CONCEPTS).difference(concepts.values())):
            diagnostics.append(f"No annual SEC {missing} observation in this capture.")
        packet = {
            "identity": f"{security['mic']} {security['ticker']} ({security['issuer']}, {security['currency']})",
            "security": security, "market": observation, "facts": facts,
            "descriptions": descriptions, "concepts": concepts,
        }
        if "market_issue" in filings:
            observed = instant(filings["facts"][0]["observed_at"])
            packet["filing_market"] = _filing_market(filings["market_issue"], security, observation, observed)
        return [packet]
    except _EvidenceGap as exc:
        diagnostics.append(str(exc))
    except (AttributeError, IndexError, KeyError, OverflowError, StopIteration, TypeError, ValueError):
        diagnostics.append("Archived evidence is malformed or failed source validation.")
    return []
