"""Render the brief for a fixed cutoff using local, point-in-time observations."""

import argparse
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from .analysis import analysis_lines
from .filings import load_filings
from .market import load_market
from .observations import paper_lines
from .options import option_lines, option_screen
from .rules import rule_state
from .sessions import market_scope, session_context


def market_lines(market: dict, sessions: dict, countries: frozenset[str]) -> list[str]:
    """Summarize directory breadth and show one traceable price per open venue."""
    lines = []
    for country, session in sessions.items():
        if not session["open"]:
            lines.append(f"{country} — no regular session today ({session['calendar']} calendar closed).")
            continue
        if country not in countries:
            lines.append(f"{country} — excluded by the desktop open-market list "
                         f"(regular session on the {session['calendar']} calendar).")
            continue
        prior = session["previous_close"]
        lines.append(f"{country} — regular session scheduled today. Latest completed close {prior}.")
        venues = [venue for venue in market["markets"] if venue["country"] == country]
        if not venues:
            lines.append("  No directory observation for this market.")
        for venue in sorted(venues, key=lambda row: row["exchange"]):
            prices = venue["prices"]
            matching = sorted(
                (price for price in prices if price["session_date"] == prior[:10]),
                key=lambda row: (row["symbol"], row["provider_symbol"]),
            )
            count = venue["listing_count"]
            noun = "listing" if count == 1 else "listings"
            lines.append(
                f"  {venue['exchange']} ({venue['name']}) — {count:,} {noun}, "
                f"{venue['priced_count']:,} with a price, {len(matching):,} for the prior session."
            )
            if matching:
                price = matching[0]
                listing = next((row for row in venue.get("listings", [])
                                if row["symbol"] == price["symbol"] and row["currency"] == price["currency"]), {})
                name = f" ({listing['name']})" if listing.get("name") else ""
                basis = price["adjustment"]
                if price.get("kind") == "venue_daily_close":
                    basis += f", {price.get('trading_venue') or 'unspecified'} trading-venue close"
                lines.append(
                    f"    Prior close sample (symbol order): {venue['exchange']} {price['symbol']}{name}, "
                    f"{price['currency']} {price['close']} on {price['session_date']} "
                    f"({basis}). Source {price['source_id']}, "
                    f"available {price['available_at']}."
                )
            elif prices:
                lines.append("    Available prices are outside the prior session.")
    return lines


def market_references(market: dict, open_countries: set[str]) -> list[str]:
    if not open_countries:
        return []
    used = {"directory-version"}
    for venue in market["markets"]:
        if venue["country"] in open_countries:
            used.update(price["source_id"] for price in venue["prices"])
    for series in market.get("daily_history", []):
        if series["country"] in open_countries:
            used.update([series["source_id"], series.get("identity_source_id"),
                         series.get("basis", {}).get("actions_source_id")])
    return [
        f"- {source['source_id']}: {source['url']} (captured {source['retrieved_at']})"
        for source in market.get("sources", []) if source["source_id"] in used
    ]


def filing_lines(filings: dict) -> list[str]:
    lines = ["", f"US filing context: {filings['status'].upper()}"]
    for fact in filings["facts"]:
        lines.extend([
            f"- {fact['exchange']} {fact['ticker']} (CIK {fact['cik']}) — "
            f"{fact['taxonomy']}/{fact['concept']} {fact['value']:,} {fact['unit']}, "
            f"{fact['period_start']} through {fact['period_end']}.",
            f"  {fact['form']} {fact['accession']}, accepted {fact['accepted_at']}, "
            f"observed {fact['observed_at']}. {fact['source_url']}",
        ])
    lines.extend(f"- {gap}" for gap in filings["gaps"])
    return lines


def render_brief(
    as_of: datetime, market: dict, strategy: dict, filings: dict | None = None,
    countries: frozenset[str] = frozenset(("US", "CA")), analysis_archive: Path | None = None,
    options: dict | None = None,
) -> str:
    coverage = {"complete": "COMPLETE", "partial": "PARTIAL", "data_failure": "DATA FAILURE"}[
        market["status"]
    ]
    gaps = []
    try:
        sessions = session_context(as_of)
    except (ImportError, ValueError, OverflowError) as exc:
        sessions = {}
        if coverage == "COMPLETE":
            coverage = "PARTIAL"
        gaps.append(f"Session calendars unavailable ({type(exc).__name__}).")
    scoped_sessions = {country: details for country, details in sessions.items() if country in countries}
    open_countries = {country for country, details in scoped_sessions.items() if details["open"]}
    if open_countries == {"US", "CA"}:
        gaps.extend(market["gaps"])
    elif "scoped_gaps" in market:
        gaps.extend(gap["message"] for gap in market["scoped_gaps"]
                    if gap["country"] is None or gap["country"] in open_countries)
    elif market["status"] == "data_failure":
        gaps.extend(market["gaps"])
    if open_countries and not any(
        venue["country"] in open_countries and venue["listing_count"] > 0
        for venue in market["markets"]
    ):
        coverage = "DATA FAILURE"
    # This slice has no calibrated live entry or add rule. An empty candidate
    # set during calibration cannot establish a healthy no-match result.
    if strategy["status"] != "calibration":
        raise ValueError("An active setup requires a listing-level evaluation before rendering")
    status = "CALIBRATION" if coverage == "COMPLETE" else coverage
    if not countries or (sessions and not open_countries):
        status = "MARKETS CLOSED"
    lines = [
        "Northline Research", f"Evidence cutoff: {as_of.isoformat()}", f"Status: {status}",
        f"Coverage: {coverage}", "Strategy: CALIBRATION",
        "Initial entries and additions are inactive. No buy proposals were evaluated.",
        "", "Market observations",
    ]
    if market.get("snapshot_at"):
        lines.append(f"Archive snapshot: {market['snapshot_at']}")
    if market.get("snapshot_id"):
        lines.append(f"Snapshot SHA-256: {market['snapshot_id']}")
    lines.extend(market_lines(market, sessions, countries))
    lines.append("Current quotes: unavailable in this scan.")
    lines.extend(paper_lines(as_of, market, scoped_sessions))
    lines.extend(option_lines(options))
    if gaps:
        lines.extend(["", "Coverage gaps", *[f"- {item}" for item in gaps]])
    if filings is not None and "US" in open_countries:
        lines.extend(filing_lines(filings))
    lines.extend(analysis_lines(as_of, market, strategy, filings, sessions, open_countries, analysis_archive))
    if strategy.get("entry_conditions"):
        lines.extend(["", "Initial-entry conditions under calibration"])
        lines.extend(f"- {condition}" for condition in strategy["entry_conditions"])
    if strategy.get("add_conditions"):
        lines.extend(["", "Addition conditions under calibration"])
        lines.extend(f"- {condition}" for condition in strategy["add_conditions"])
    lines.extend(["", "Calibration", *[f"- {item}" for item in strategy["reasons"]]])
    if strategy.get("teaching_urls"):
        urls = strategy["teaching_urls"]
        lines.extend(["", "Verified teaching references"])
        lines.extend(f"- {key}: {strategy['teaching_sources'][key]} {url}" for key, url in urls.items())
        supplemental = [url for url in strategy["sources"] if url not in urls.values()]
        if supplemental:
            lines.extend(["Supplemental strategy references", *supplemental])
    elif strategy["sources"]:
        lines.extend(["", "Strategy references", *strategy["sources"]])
    references = market_references(market, open_countries)
    if references:
        lines.extend(["", "Market references", *references])
    return "\n".join(lines) + "\n"


def cutoff_timestamp(text: str) -> datetime:
    """Require an explicit wall time and offset, including Z for UTC."""
    if not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?"
        r"(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
        text,
    ):
        raise argparse.ArgumentTypeError("supply an ISO timestamp with an explicit UTC offset")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def write_brief(output: Path, content: str) -> None:
    """Publish one complete UTF-8 brief, including on a concurrent retry."""
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", prefix=".northline-",
            dir=output.parent, delete=False,
        ) as staged:
            temp = Path(staged.name)
            staged.write(content)
            staged.flush()
            os.fsync(staged.fileno())
        os.replace(temp, output)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def read_scan(as_of, archive, countries, filings_archive=None):
    """Share one set of dated inputs between the scanner and the dashboard."""
    market = load_market(as_of, archive)
    filings = None
    if "US" in countries:
        filings = load_filings(as_of, filings_archive or archive.parent / "filings")
    try:
        sessions = session_context(as_of)
    except (ImportError, ValueError, OverflowError):
        sessions = {}
    options = option_screen(as_of, archive.parent, market, sessions, countries)
    return dict(as_of=as_of, market=market, strategy=rule_state(as_of), filings=filings,
                countries=countries, analysis_archive=archive.parent / "analysis", options=options)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, type=cutoff_timestamp, metavar="TIMESTAMP")
    parser.add_argument("--output", required=True, type=Path, metavar="FILE")
    parser.add_argument(
        "--archive", type=Path, default=Path(__file__).resolve().parents[1] / "var" / "market",
        help="local market observation directory (default: var/market in the checkout)",
    )
    parser.add_argument("--filings-archive", type=Path,
                        help="optional filing observation directory (default: sibling filings folder)")
    args = parser.parse_args(argv)
    if args.as_of > datetime.now(timezone.utc):
        parser.error("the cutoff has not occurred yet")
    try:
        countries = market_scope(os.environ.get("NORTHLINE_OPEN_MARKETS"))
        brief = render_brief(**read_scan(args.as_of, args.archive, countries, args.filings_archive))
        write_brief(args.output, brief)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"northline.scan: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
