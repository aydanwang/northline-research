"""One private, point-in-time observation from the published VIX daily history."""

import csv
import fcntl
import hashlib
import io
import json
import os
import re
import stat
import subprocess
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from itertools import islice
from pathlib import Path

from . import market
from .market.providers import ET, download, positive
from .rules import utc
from .sessions import session_context

URL = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
MAX_CSV = 1024 * 1024
MAX_ROWS = 20_000
MAX_RECORDS = 512
MAX_FILE = 1024
NAME = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})_([0-9]{8}T[0-9]{12}Z)-([0-9a-f]{64})\.json")


@lru_cache(maxsize=32)
def _window(day: date) -> tuple[datetime, datetime]:
    """Require the VIX close and stop sampling this date at the next US equity close."""
    from exchange_calendars import get_calendar

    if day.year < 1990:
        raise ValueError("date predates VIX history")
    calendar = get_calendar("XNYS", start=day - timedelta(days=10), end=day + timedelta(days=14))
    if not calendar.is_session(day):
        raise ValueError("expected a US session")
    close = calendar.session_close(day).to_pydatetime()
    following = calendar.session_close(calendar.next_session(day)).to_pydatetime()
    return close + timedelta(minutes=15), following


def _close(data: bytes, day: date) -> str:
    if len(data) > MAX_CSV:
        raise ValueError("VIX history exceeds byte limit")
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(rows, None) != ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]:
        raise ValueError("unexpected VIX history header")
    result = None
    for count, row in enumerate(rows, 1):
        if count > MAX_ROWS or len(row) != 5 or not row[0].isascii():
            raise ValueError("invalid VIX history size or row")
        if datetime.strptime(row[0], "%m/%d/%Y").date() != day:
            continue
        if result is not None:
            raise ValueError("duplicate VIX session")
        if not all(value.isascii() for value in row[1:]):
            raise ValueError("invalid VIX decimal")
        opening, high, low, close = map(positive, row[1:])
        if not low <= opening <= high or not low <= close <= high:
            raise ValueError("inconsistent VIX daily range")
        result = row[4]
    if result is None:
        raise ValueError("VIX history lacks the completed US session")
    return result


def _payload(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _entries(archive: Path) -> list[Path]:
    # Allow for a writer lock and an interrupted two-link publication.
    with os.scandir(archive) as entries:
        paths = [archive / entry.name for entry in islice(entries, MAX_RECORDS + 4)]
    if len(paths) > MAX_RECORDS + 3:
        raise ValueError("oversized VIX archive")
    return paths


def refresh(archive: Path, *, publish_before: datetime | None = None) -> Path:
    """Fetch the latest completed session once. Never backdate or replace a receipt."""
    deadline = utc(publish_before) if publish_before is not None else None
    attempt = utc(market.now())
    if deadline is not None and attempt >= deadline:
        raise RuntimeError("VIX publication deadline reached")
    archive = Path(archive)
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (archive / ".refresh.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        paths = [p for p in _entries(archive) if p.name != ".refresh.lock"]
        if len(paths) >= MAX_RECORDS or any(p.lstat().st_size > MAX_FILE for p in paths):
            raise RuntimeError("VIX archive at capacity or invalid")
        day = date.fromisoformat(session_context(attempt)["US"]["previous_close"][:10])
        earliest, following = _window(day)
        # Even without a caller deadline, use the provisional-link protocol and
        # prevent a stalled capture from crossing into another completed session.
        deadline = min(deadline, following) if deadline is not None else following
        started = utc(market.now())
        if started >= deadline:
            raise RuntimeError("VIX publication deadline reached")
        if started < max(attempt, earliest):
            raise RuntimeError("VIX session has not finished or clock moved backward")
        timestamp = started.strftime(market.DATE_FORMAT)
        if any(match[2] >= timestamp for path in paths if (match := NAME.fullmatch(path.name))):
            raise RuntimeError("VIX observation time did not advance")
        try:
            data = download(URL, MAX_CSV)
            close = _close(data, day)
        except (subprocess.TimeoutExpired, csv.Error) as exc:
            raise ValueError("VIX history unavailable or malformed") from exc
        stamp = utc(market.now())
        if not started <= stamp <= market.now():
            raise RuntimeError("clock moved backward during VIX collection")
        if stamp >= deadline:
            raise RuntimeError("VIX publication deadline reached")
        timestamp = stamp.strftime(market.DATE_FORMAT)
        raw = _payload({"session_date": day.isoformat(), "observed_at": stamp.isoformat(),
                        "close": close, "url": URL, "sha256": hashlib.sha256(data).hexdigest()})
        if len(raw) > MAX_FILE:
            raise ValueError("oversized VIX receipt")
        path = archive / f"{day}_{timestamp}-{hashlib.sha256(raw).hexdigest()}.json"
        market.publish_immutable(path, raw, stamp, deadline)
        return path


def _read(path: Path, stamp: datetime, session: str, digest: str) -> dict:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb", buffering=0) as file:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise ValueError("expected a small regular file")
        raw = file.read(MAX_FILE + 1)
    if len(raw) != info.st_size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("invalid VIX receipt size or hash")
    record = json.loads(raw)
    if (not isinstance(record, dict) or set(record) != {"session_date", "observed_at", "close", "url", "sha256"}
            or record["session_date"] != session or record["observed_at"] != stamp.isoformat()
            or record["url"] != URL or not re.fullmatch("[0-9a-f]{64}", record["sha256"])
            or not isinstance(record["close"], str) or not record["close"].isascii()
            or _payload(record) != raw):
        raise ValueError("invalid VIX receipt")
    positive(record["close"])
    return record


def load_vix(as_of: datetime, archive: Path, session_date: str) -> dict | None:
    """Offline. Consider only valid receipts for this exact date at or before the cutoff."""
    cutoff = min(utc(as_of), utc(market.now()))
    try:
        day = date.fromisoformat(session_date)
        if day.isoformat() != session_date or day > cutoff.astimezone(ET).date():
            return None
        earliest, following = _window(day)
        if cutoff < earliest:
            return None
        archive = Path(archive)
        with market.publication_lock(archive, fcntl.LOCK_SH):
            paths = _entries(archive)
            pending = {p.name.removeprefix(".capture-").partition(".pending-")[0]
                       for p in paths if p.name.startswith(".capture-")}
            selected = None
            for path in sorted(paths, reverse=True):
                match = NAME.fullmatch(path.name)
                if not match or match[1] != session_date or path.name in pending:
                    continue
                try:
                    stamp = datetime.strptime(match[2], market.DATE_FORMAT).replace(tzinfo=timezone.utc)
                    if not earliest <= stamp < following or stamp > cutoff:
                        continue
                    if selected and selected["observed_at"] != stamp.isoformat():
                        break
                    record = _read(path, stamp, session_date, match[3])
                except (OSError, TypeError, ValueError, OverflowError, RecursionError):
                    continue
                if selected:
                    return None  # Two valid receipts at the same instant are ambiguous.
                selected = record
            return selected
    except (OSError, TypeError, ValueError, OverflowError):
        return None
