"""Validate cross-source identity and temporal boundaries after archive decoding."""

from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

from .providers import CSE, CSE_INDEX, ET, FD, REF, SEP, VENUES, issuer_name, positive, verify_basis


def require(ok, detail):
    if not ok:
        raise ValueError(f"invalid market archive: {detail}")


def required_provenance(record, field, description):
    try:
        return record[field]
    except KeyError:
        raise ValueError(f"missing {description}") from None


def moment(value, latest):
    ts = datetime.fromisoformat(value)
    require(ts.utcoffset() is not None and ts <= latest, "future or naive availability time")
    return ts


def session_day(value, available):
    day = date.fromisoformat(value)
    require(day.isoformat() == value and day.weekday() < 5 and day < available.astimezone(ET).date(),
            "session outside completed daily window")
    return day


def validate(snapshot, stamp):
    markets = snapshot["markets"]
    histories = snapshot["daily_history"]
    require(isinstance(markets, list) and isinstance(histories, list)
            and isinstance(snapshot["sources"], list) and isinstance(snapshot["gaps"], list)
            and all(isinstance(g, str) and g for g in snapshot["gaps"]), "shape")
    if "scoped_gaps" in snapshot:
        require(isinstance(snapshot["scoped_gaps"], list), "scoped gap list")
        for gap in snapshot["scoped_gaps"]:
            require(isinstance(gap, dict) and gap["country"] in (None, "US", "CA")
                    and isinstance(gap["message"], str) and gap["message"].strip(), "gap scope or message")
            mic = gap.get("exchange")
            require(mic is None or (mic in VENUES and VENUES[mic][0] == gap["country"]), "gap listing venue")
    sources = {s["source_id"]: s for s in snapshot["sources"]}
    require(len(sources) == len(snapshot["sources"]), "duplicate source ID")
    times = {}
    for key, source in sources.items():
        times[key] = moment(source["retrieved_at"], stamp)
        require(re.fullmatch(r"[0-9a-f]{64}", source["sha256"]), "source checksum")
        url = source["url"]
        if key == "directory-version":
            require(url == REF, "directory reference URL")
        elif key.startswith("directory-"):
            code = key.removeprefix("directory-")
            version = required_provenance(source, "version", "revision on a listing directory receipt")
            reference = required_provenance(sources, "directory-version", "listing directory reference receipt")
            reference_version = required_provenance(reference, "version",
                                                    "revision on the listing directory reference receipt")
            require(code in {c for row in VENUES.values() for c in row[2]}
                    and re.fullmatch("[0-9a-f]{40}", version)
                    and version == reference_version
                    and url == f"{FD}/{version}/database/equities/{code}.csv", "directory version")
        elif key == "cse-index":
            require(url == CSE_INDEX, "CSE index URL")
        elif key in {"cse-closes", "cse-other"}:
            group = "CSEListed" if key == "cse-closes" else "CSEOther"
            # A malformed report may have been downloaded then rejected during collection.
            match = re.fullmatch(re.escape(f"{CSE}/{group}/Daily/Summary/{group}.Daily.Market.Summary.")
                                 + r"(\d{4}-\d\d-\d\d)\.txt", url)
            require(match and match[1] == source.get("session_date", match[1]), "CSE file date")
            session_day(match[1], times[key])
        else:
            tables = {"us-prices": "stocks", "us-coverage": "stocks",
                      "us-identity": "tickers", "us-actions": "actions"}
            require(key in tables and url.partition("?")[0] == SEP + tables[key], "price source URL")

    by_issue, by_price = {}, {}
    require({m["exchange"] for m in markets} == set(VENUES) and len(markets) == len(VENUES), "venues")
    for market in markets:
        mic = market["exchange"]
        country, name, codes, suffix = VENUES[mic]
        require(market["country"] == country and market["name"] == name
                and isinstance(market["directory_complete"], bool), "venue identity")
        listings, prices = market["listings"], market["prices"]
        require(isinstance(listings, list) and isinstance(prices, list)
                and market["listing_count"] == len(listings) and market["priced_count"] == len(prices),
                "venue coverage counts")
        delisted = set(market["delisted_provider_symbols"])
        if market.get("changes") is not None:
            moment(market["changes"]["since"], stamp)
        if market["directory_complete"]:
            require(all(f"directory-{c}" in sources for c in codes), "missing venue directory")
        for listing in listings:
            key = (mic, listing["symbol"])
            require(key not in by_issue and listing["provider_symbol"] not in delisted
                    and bool(listing["symbol"]) and bool(listing["name"])
                    and listing["provider_symbol"] == listing["symbol"] + suffix
                    and listing["source_id"] in sources
                    and listing["source_id"] in {f"directory-{c}" for c in codes}
                    and isinstance(listing["equity_verified"], bool), "listing identity")
            require(listing["currency"] is None or re.fullmatch("[A-Z]{3}", listing["currency"]),
                    "listing currency")
            by_issue[key] = listing
        for price in prices:
            key = mic, price["symbol"]
            listing = by_issue[key]
            src = price["source_id"]
            available = moment(price["available_at"], stamp)
            require(available >= times[src] and available >= times[listing["source_id"]]
                    and price["country"] == country and price["exchange"] == mic
                    and price["currency"] == listing["currency"] and price["currency"] is not None
                    and price["interval"] == "1d" and price["adjustment"] == "unadjusted"
                    and key not in by_price, "price identity or availability")
            positive(price["close"])
            session_day(price["session_date"], available)
            if country == "CA":
                require(src == ("cse-closes" if mic == "XCNQ" else "cse-other")
                        and price["trading_venue"] == "XCNQ" and price["kind"] == "venue_daily_close"
                        and price["provider_symbol"] == listing["symbol"].replace("-", ".")
                        and price["session_date"] == sources[src]["session_date"], "CSE provenance")
            else:
                require(src == "us-prices" and price["kind"] == "official_daily_close"
                        and price["provider_symbol"] == listing["symbol"], "US close provenance")
            by_price[key] = price
    require(snapshot["status"] == ("partial" if by_issue else "data_failure"), "coverage status")
    verified_issues = set()
    for series in histories:
        key = series["exchange"], series["symbol"]
        listing, last_price = by_issue[key], by_price[key]
        end = moment(series["available_at"], stamp)
        src, meta = series["source_id"], series["identity_source_id"]
        basis = series["basis"]
        actions = basis["actions_source_id"]
        require((src, meta, actions) == ("us-prices", "us-identity", "us-actions")
                and max(times[s] for s in (src, meta, actions, listing["source_id"])) <= end
                and series["country"] == "US" and key not in verified_issues
                and VENUES[key[0]][0] == "US" and series["provider_symbol"] == listing["symbol"]
                and series["currency"] == listing["currency"] == "USD"
                and series["composite_figi"] == listing["composite_figi"] and listing["composite_figi"]
                and listing["equity_verified"] is True and series["equity_verified"] is True
                and required_provenance(series, "issue_type",
                                        "provider issue type for daily history") == "Domestic Common Stock"
                and series["interval"] == "1d" and series["adjustment"] == "split_adjusted",
                "history identity, basis or availability")
        issue = required_provenance(sources[meta], "issue", "provider issue record for daily history")
        require(issue["figi"] == listing["composite_figi"] and issue["currency"] == series["currency"]
                and issue["ticker"] == series["provider_symbol"] and issue["category"] == series["issue_type"]
                and issue["table"] == "stocks" and issue["isdelisted"] == "N"
                and issuer_name(issue["name"]) == issuer_name(listing["name"])
                and {"NASDAQ": "XNAS", "NYSE": "XNYS", "NYSEMKT": "XASE"}.get(issue["exchange"]) == key[0],
                "provider issue metadata")
        for source_id in (src, meta, actions):
            query = parse_qs(urlsplit(sources[source_id]["url"]).query)
            require(query.get("ticker") == [series["provider_symbol"]], "source query ticker")
        bars = series["bars"]
        days = []
        for bar in bars:
            available = moment(bar["available_at"], end)
            require(available == times[src], "bar availability disagrees with its source")
            day = session_day(bar["session_date"], available)
            updated = date.fromisoformat(bar["provider_updated_date"])
            require(day <= updated <= available.astimezone(ET).date(), "future bar revision")
            days.append(day)
        require(days and days == sorted(set(days))
                and bars[-1]["session_date"] == last_price["session_date"]
                and bars[-1]["close_unadjusted"] == last_price["close"]
                and series["available_at"] == last_price["available_at"], "bar sequence or terminal close")
        price_range = parse_qs(urlsplit(sources[src]["url"]).query)
        action_range = parse_qs(urlsplit(sources[actions]["url"]).query)
        require(date.fromisoformat(price_range["from"][0]) <= days[0] <= days[-1]
                <= date.fromisoformat(price_range["to"][0])
                and action_range["from"] == [days[0].isoformat()] and action_range["to"] == [days[-1].isoformat()],
                "provider query date window")
        action_rows = required_provenance(basis, "actions", "corporate-action records for daily history")
        checked = verify_basis(bars, action_rows, series["provider_symbol"])
        require(all(basis[k] == v for k, v in checked.items()), "unreconciled split evidence")
        verified_issues.add(key)
    require(verified_issues == {k for k, v in by_issue.items() if v["equity_verified"]},
            "equity verification lacks issue metadata")
