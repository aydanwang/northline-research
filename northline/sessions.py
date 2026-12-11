"""Session context for the dated research brief."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def session_context(as_of: datetime) -> dict:
    """Determine each regular market session in the exchange's local timezone."""
    from exchange_calendars import get_calendar

    day = as_of.astimezone(ZoneInfo("America/New_York")).date()
    result = {}
    for country, venue in (("US", "XNYS"), ("CA", "XTSE")):
        # Include a session beyond multi-day holidays such as Christmas and Boxing Day.
        calendar = get_calendar(venue, start=day - timedelta(days=30), end=day + timedelta(days=10))
        is_open = calendar.is_session(day)
        prior = calendar.date_to_session(day - timedelta(days=1), direction="previous")
        if is_open and calendar.session_close(day) <= as_of:
            prior = day
        result[country] = {
            "open": is_open,
            "previous_close": calendar.session_close(prior).isoformat(),
            "calendar": venue,
        }
    return result


def market_scope(value: str | None) -> frozenset[str]:
    """Parse the delivery program's open-country list without widening it."""
    countries = {"US": "US", "Canada": "CA"}
    if value is None:
        return frozenset(countries.values())
    if not value.strip():
        return frozenset()
    names = {name.strip() for name in value.split(",")}
    if not names <= countries.keys():
        raise ValueError("NORTHLINE_OPEN_MARKETS accepts US, Canada, or both")
    return frozenset(countries[name] for name in names)
