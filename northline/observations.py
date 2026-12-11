"""Select eligible daily series for the owner-approved descriptive paper observation."""

from datetime import date, datetime, timedelta
from pathlib import Path
import json
import math

from paper.timing import LABEL, wilder_rsi14

from .rules import instant


_GUIDELINES = Path(__file__).resolve().parents[1] / "paper" / "guidelines.json"


def _dated_closes(series: dict, session: dict, as_of: datetime) -> list[tuple[str, float]]:
    """Take the contiguous suffix ending at the most recent completed regular close."""
    from exchange_calendars import get_calendar

    basis = series["basis"]
    if (series["interval"] != "1d" or series["adjustment"] != "split_adjusted"
            or basis["verified"] is not True or basis["gaps"] or instant(series["available_at"]) > as_of):
        return []
    prices = {}
    for bar in series["bars"]:
        day = date.fromisoformat(bar["session_date"])
        close = float(bar["close"])
        if (day in prices or isinstance(bar["close"], bool) or not math.isfinite(close)
                or close <= 0 or instant(bar["available_at"]) > as_of):
            return []
        prices[day] = close
    end = date.fromisoformat(session["previous_close"][:10])
    if len(prices) < 15 or max(prices) != end:
        return []
    start = min(prices)
    calendar = get_calendar(session["calendar"], start=start - timedelta(days=7), end=end + timedelta(days=1))
    expected = [stamp.date() for stamp in calendar.sessions_in_range(start, end)]
    if set(prices).difference(expected):
        return []
    suffix = []
    for day in reversed(expected):
        if day not in prices:
            break
        suffix.append((day.isoformat(), prices[day]))
    return list(reversed(suffix))


def paper_history(as_of: datetime, market: dict, sessions: dict):
    """Yield the same validated series to both readers of the paper guideline."""
    for country, session in sessions.items():
        if not session["open"]:
            continue
        verified = {
            (venue["exchange"], row["symbol"], row["currency"], row["composite_figi"])
            for venue in market["markets"] if venue["country"] == country
            for row in venue.get("listings", [])
            if row.get("equity_verified") is True and row.get("composite_figi")
        }
        for series in market.get("daily_history", []):
            if series["country"] != country or series.get("equity_verified") is not True:
                continue
            key = (series["exchange"], series["symbol"], series["currency"], series.get("composite_figi"))
            if key not in verified:
                continue
            try:
                history = _dated_closes(series, session, as_of)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if len(history) < 15:
                continue
            value = wilder_rsi14([close for _, close in history])
            yield series, history, value


def paper_approved(as_of: datetime) -> bool:
    policy = json.loads(_GUIDELINES.read_text(encoding="utf-8"))["standard_rsi14"]
    return policy["status"] == "approved" and instant(policy["effective_at"]) <= as_of


def paper_lines(as_of: datetime, market: dict, sessions: dict) -> list[str]:
    if not paper_approved(as_of):
        return []
    lines = ["", LABEL]
    for country, session in sessions.items():
        if not session["open"]:
            continue
        observations = []
        for series, history, value in paper_history(as_of, market, {country: session}):
            measurement = "undefined (flat series)" if value is None else f"{value:.2f}"
            observations.append(
                f"- {series['exchange']} {series['symbol']} ({series['currency']}): {measurement}. "
                f"{len(history)} consecutive split-adjusted daily closes, {history[0][0]} "
                f"through {history[-1][0]}. Source {series['source_id']}, "
                f"available {series['available_at']}."
            )
        lines.extend(sorted(observations) or [
            f"- {country}: history unavailable. Requires 15 consecutive split-consistent daily "
            "closes through the latest completed session for a verified common equity."
        ])
    if len(lines) == 2:
        lines.append("- History unavailable for an open market in scope.")
    lines.append("Descriptive paper research only. Buy eligibility remains in calibration.")
    return lines
