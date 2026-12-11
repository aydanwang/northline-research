"""Local dashboard for archived research. Launch with python -m northline.dashboard."""

import argparse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from .market import load_market, snapshot_files
from .market.providers import ET
from .observations import paper_approved, paper_history
from .option_chain import refresh as collect_chain
from .option_review import paper_review, ReviewError
from .scan import read_scan, render_brief
from .sessions import market_scope, session_context


WEB = Path(__file__).parent / "web"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/icons.css": ("icons.css", "text/css; charset=utf-8"),
    "/dm-sans.woff2": ("dm-sans.woff2", "font/woff2"),
    "/phosphor.woff2": ("phosphor.woff2", "font/woff2"),
}


def available_scans(archive, now, countries):
    """List captured mornings. Later option observations get their own intraday view."""
    from exchange_calendars import get_calendar

    dated = {}
    for stamp, _ in snapshot_files(archive):
        if stamp > now:
            continue
        local = stamp.astimezone(ET)
        day = local.date()
        if day not in dated:
            dated[day] = []
        dated[day].append(local)
    choices = []
    for day, stamps in sorted(dated.items(), reverse=True)[:30]:
        first = stamps[0]
        context = session_context(first)
        closes = [get_calendar(row["calendar"]).session_close(day).to_pydatetime().astimezone(ET)
                  for country, row in context.items() if country in countries and row["open"]]
        if not closes:
            continue
        end = min(min(closes) - timedelta(microseconds=1), now.astimezone(ET))
        morning = first.replace(hour=8, minute=45, second=0, microsecond=0)
        if end >= first:
            label = "Research" if end == now else "Archived research"
            choices.append({"label": label, "at": end.isoformat()})
        if first <= morning < end:
            choices.append({"label": "Morning brief", "at": morning.isoformat()})
    return choices or [{"label": "Research", "at": now.astimezone(ET).isoformat()}]


def _collection_window(now, countries):
    """Only offer manual collection during the regular US session after release."""
    from exchange_calendars import get_calendar

    if "US" not in countries or not session_context(now)["US"]["open"]:
        return None
    day = now.astimezone(ET).date()
    calendar = get_calendar("XNYS", start=day - timedelta(days=7), end=day + timedelta(days=7))
    release = calendar.session_open(day).to_pydatetime() + timedelta(seconds=1)
    close = calendar.session_close(day).to_pydatetime()
    return close if release <= now < close - timedelta(seconds=12) else None


def request_quotes(server, market_id, now):
    """A deliberate local click can fill today's missing chain. No arbitrary URLs or symbols."""
    countries = market_scope(os.environ.get("NORTHLINE_OPEN_MARKETS"))
    deadline = _collection_window(now, countries)
    if not deadline:
        raise ReviewError("Request quotes after the next open plus one second and before the US close.")
    market = load_market(now, server.archive)
    if not market_id or market_id != market.get("snapshot_id"):
        raise ReviewError("The market capture changed. Reload the dashboard first.")
    with server.collection_lock:
        if monotonic() < server.next_attempt:
            raise ReviewError("Collection is limited to one attempt per 15 minutes on this dashboard.")
        server.next_attempt = monotonic() + 900
    try:
        collect_chain(server.archive.parent / "options", market, publish_before=deadline)
    except (RuntimeError, OSError, ValueError) as exc:
        raise ReviewError("No verified quote capture. Check the market archive and free feed availability.") from exc
    return {"status": "captured"}


def _listing_data(market, sessions):
    venues = []
    assets = []
    for venue in market["markets"]:
        country = venue["country"]
        if country not in sessions or not sessions[country]["open"]:
            continue
        session = sessions[country]["previous_close"][:10]
        prices = {(p["symbol"], p["currency"]): p for p in venue["prices"] if p["session_date"] == session}
        venues.append({"country": country, "mic": venue["exchange"], "name": venue["name"],
                       "total": venue["listing_count"], "priced": len(prices), "session": session})
        for row in venue["listings"]:
            price = prices.get((row["symbol"], row["currency"]))
            assets.append([row["symbol"], row["name"], venue["exchange"], row["currency"],
                           price["close"] if price else None, price.get("trading_venue") if price else None])
    return venues, assets


def dashboard_data(scan, choices):
    at, market = scan["as_of"], scan["market"]
    sessions = {country: row for country, row in session_context(at).items() if country in scan["countries"]}
    venues, assets = _listing_data(market, sessions)
    charts = []
    if paper_approved(at):
        for series, history, rsi in paper_history(at, market, sessions):
            name = next(row[1] for row in assets if row[0] == series["symbol"] and row[2] == series["exchange"])
            charts.append({"symbol": series["symbol"], "name": name, "mic": series["exchange"],
                           "currency": series["currency"], "history": history, "rsi": rsi})
    scope = {country for country, row in sessions.items() if row["open"]}
    gaps = [gap["message"] for gap in market["scoped_gaps"] if gap["country"] in scope | {None}]
    return {
        "at": at.isoformat(), "scans": choices, "captured": market.get("snapshot_at"),
        "coverage": market["status"] if venues else "unavailable",
        "gaps": gaps, "sessions": sessions, "venues": venues, "assets": assets, "charts": charts,
        "equity": scan["strategy"], "options": scan["options"], "brief": render_brief(**scan),
    }


def _scan(server, at):
    countries = market_scope(os.environ.get("NORTHLINE_OPEN_MARKETS"))
    return read_scan(at, server.archive, countries)


class Dashboard(BaseHTTPRequestHandler):
    """Expose only the fixed UI and scoped research data over loopback."""

    def _send(self, body, mime="application/json", status=200):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _local(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        return host in (f"127.0.0.1:{port}", f"localhost:{port}") and self.headers.get(
            "Origin", f"http://{host}") == f"http://{host}"

    def do_GET(self):
        if not self._local():
            return self.send_error(403)
        url = urlsplit(self.path)
        if url.path in FILES:
            path, mime = FILES[url.path]
            return self._send((WEB / path).read_bytes(), mime)
        if url.path != "/api/scan":
            return self.send_error(404)
        try:
            now = datetime.now(timezone.utc)
            countries = market_scope(os.environ.get("NORTHLINE_OPEN_MARKETS"))
            choices = available_scans(self.server.archive, now, countries)
            index = int(parse_qs(url.query).get("view", ["0"])[0])
            if not 0 <= index < len(choices):
                raise ValueError("Invalid view")
            at = datetime.fromisoformat(choices[index]["at"])
            scan = read_scan(at, self.server.archive, countries)
            payload = dashboard_data(scan, choices)
            payload["can_collect"] = bool(index == 0 and at == now and scan["options"]
                                          and scan["options"]["market_id"] and not scan["options"]["contracts"]
                                          and _collection_window(now, countries))
            self._send(payload)
        except (OSError, ValueError, OverflowError):
            self._send({"error": "This archive view is unavailable."}, status=400)

    def do_POST(self):
        if not self._local():
            return self.send_error(403)
        if self.path not in ("/api/review", "/api/collect"):
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError("Invalid review request.")
            request = json.loads(self.rfile.read(length))
            if self.path == "/api/collect":
                if not self.headers.get("Origin") or not isinstance(request, dict) or set(request) != {"market_id"}:
                    raise ValueError("Invalid collection request.")
                return self._send(request_quotes(self.server, request["market_id"], datetime.now(timezone.utc)))
            if not isinstance(request, dict) or not isinstance(request.get("at"), str):
                raise ValueError("Choose a dated research snapshot.")
            at = datetime.fromisoformat(request["at"])
            if at.utcoffset() is None or at > datetime.now(timezone.utc):
                raise ValueError("Only completed observations can be reviewed.")
            screen = _scan(self.server, at)["options"]
            review = paper_review(screen, request)
            self._send(review)
        except ReviewError as exc:
            self._send({"error": str(exc)}, status=422)
        except (ValueError, OverflowError, RecursionError, TypeError):
            self._send({"error": "Check the review inputs and choose a valid snapshot."}, status=400)

    def log_message(self, *args):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--archive", type=Path, default=WEB.parents[1] / "var" / "market")
    args = parser.parse_args(argv)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Dashboard) as server:
        server.archive = args.archive
        server.collection_lock = Lock()
        server.next_attempt = 0
        print(f"Northline Research http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
