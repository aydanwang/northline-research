"""Dated strategy screens and one-contract paper reviews of archived option quotes."""

from datetime import date
from decimal import Decimal

from .market.providers import ET
from .option_chain import load_chain, SCOPE
from .option_sources import option_sources
from .rules import instant
from .volatility import load_vix


# Each pattern is a human observation. There is no algorithmic chart signal in the lessons.
SETUPS = {
    "long_call": {
        "title": "Long call", "lesson": "P033", "right": "call", "side": "Buy",
        "outlook": "Bullish", "patterns": ["Breakout into a rising channel", "Rising channel",
                                             "Bull flag continuation", "Falling wedge apex"],
        "condition": "Confirm a bullish setup and a premium you can lose in full.",
    },
    "long_put": {
        "title": "Long put", "lesson": "P034", "right": "put", "side": "Buy",
        "outlook": "Bearish", "patterns": ["Support break into a falling channel", "Failed bounce",
                                            "Rising wedge apex", "Broken momentum"],
        "condition": "Confirm a downside setup and a premium you can lose in full.",
    },
    "cash_secured_put": {
        "title": "Cash-secured put", "lesson": "P035", "right": "put", "side": "Sell",
        "outlook": "Neutral to bullish", "patterns": ["Low-level consolidation"],
        "condition": "Confirm a base near a low and reserve the full strike for 100 shares. Net cost must be below the close.",
    },
    "covered_call": {
        "title": "Covered call", "lesson": "P036", "right": "call", "side": "Sell",
        "outlook": "Neutral", "patterns": ["High-level consolidation", "Low-level consolidation"],
        "condition": "Confirm sideways price action, high and falling implied volatility and 100 available shares.",
    },
}


def option_screen(as_of, archive, market, sessions, countries):
    """Use the same point-in-time data for the brief and the local dashboard."""
    sources = option_sources(as_of)
    if not sources:
        return None
    scope = {c for c in countries if sessions.get(c, {}).get("open")}
    gaps = []
    # The last linked transaction report was checked at this instant (docs/options-rationale.md).
    result = {"sources": sources, "gaps": gaps, "strategies": [], "contracts": [],
              "day": as_of.astimezone(ET).date().isoformat(),
              "rationale_available": as_of >= instant("2026-12-11T20:45:37.943405Z"),
              "vix": None, "underlying": None, "market_id": market.get("snapshot_id")}
    if "CA" in scope:
        gaps.append("Canadian option chains are unavailable.")
    if "US" not in scope:
        if not scope:
            gaps.append("No open market in scope.")
        return result
    session = sessions["US"]["previous_close"][:10]
    result["session"] = session
    vix = load_vix(as_of, archive / "volatility", session)
    result["vix"] = vix
    if not vix:
        gaps.append("The prior US session’s VIX close is unavailable.")
    for key, setup in SETUPS.items():
        if setup["lesson"] not in sources:
            continue
        facts = sources[setup["lesson"]]["facts"]
        if facts.get("strategy") != key:
            continue
        threshold = facts["vix"]["value"]
        operator = facts["vix"]["operator"]
        if operator not in ("<", ">"):
            continue
        match = None
        if vix:
            value = Decimal(vix["close"])
            match = value < threshold if operator == "<" else value > threshold
        direction = "Below" if operator == "<" else "Above"
        result["strategies"].append(dict(setup, key=key, matches=match,
                                         guide=f"{direction} {threshold}"))
    if market["status"] == "data_failure":
        gaps.append("No verified underlying market capture.")
        return result
    chain = load_chain(as_of, archive / "options", market)
    for gap in chain["gaps"]:
        if gap == SCOPE:
            gap = "Only a sample of one US listing. Prior-close research quotes do not establish a fill."
        gaps.append(gap)
    if chain["status"] != "partial" or chain["session_date"] != session:
        gaps.append("No matching US option quotes for the prior session.")
        return result
    issue = chain["underlying"]
    spots = [price for venue in market["markets"] if venue["country"] == "US" and venue["exchange"] == issue["mic"]
             for price in venue["prices"] if price["symbol"] == issue["ticker"]
             and price["currency"] == issue["currency"] and price["session_date"] == session]
    if len(spots) != 1 or chain["market_snapshot_id"] != market["snapshot_id"]:
        gaps.append("The chain and underlying close cannot be reconciled.")
        return result
    day = as_of.astimezone(ET).date()
    contracts = [row for row in chain["contracts"] if date.fromisoformat(row["expiry"]) > day
                 and row["standard"] is True and row["multiplier"] == 100 and instant(row["observed_at"]) <= as_of]
    result.update(contracts=contracts, underlying={**issue, "spot": spots[0]["close"]},
                  quote_source=chain["sources"][0]["source_id"],
                  chain_id=chain["snapshot_id"], chain_at=chain["snapshot_at"])
    if not contracts:
        gaps.append("No standard contracts extend beyond the review date.")
    return result


def option_lines(screen):
    if not screen:
        return []
    lines = ["", "Options | Paper research"]
    if screen["vix"]:
        vix = screen["vix"]
        lines.append(f"VIX close {Decimal(vix['close']):.2f} for {vix['session_date']}. "
                     f"Observed {vix['observed_at']}. {vix['url']}")
    if screen["underlying"]:
        issue = screen["underlying"]
        lines.append(f"{issue['mic']} {issue['ticker']} ({issue['currency']}) — "
                     f"{len(screen['contracts'])} standard options at the {screen['session']} close. "
                     f"Captured {screen['chain_at']}. Source {screen['quote_source']}.")
    focus = [item for item in screen["strategies"] if item["matches"]]
    if focus:
        lines.append("Strategies to review based on volatility")
        for setup in focus:
            source = screen["sources"][setup["lesson"]]
            lines.append(f"- {setup['title']} ({setup['lesson']}, VIX {setup['guide'].lower()}). "
                         f"{setup['condition']} {source['url']}")
    lines.extend(f"- {gap}" for gap in screen["gaps"])
    lines.append("No contract selected. A paper recommendation requires a matched quote, "
                 "confirmed setup, exit plan and risk limits in the dashboard.")
    return lines
