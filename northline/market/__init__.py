"""Capture a private market snapshot or read one without network access."""

from __future__ import annotations

import fcntl
import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .gaps import legacy_scoped_gaps, scoped_gap
from .providers import collect, now
from .validation import validate

__all__ = ["load_market", "refresh"]
MAX_BYTES = 512 * 1024 * 1024
MAX_SNAPSHOTS = 512
MAX_FILE = 16 * 1024 * 1024
MAX_JSON = 48 * 1024 * 1024
STALE_AFTER = timedelta(hours=36)
DATE_FORMAT = "%Y%m%dT%H%M%S%fZ"
NAME = re.compile(r"^(\d{8}T\d{12}Z)-([a-f0-9]{64})\.json\.gz$")
ARCHIVE_ERRORS = (OSError, EOFError, ValueError, OverflowError, TypeError, KeyError, IndexError, AttributeError, zlib.error)


def failure(message, snapshot_at=None):
    return {"schema_version": 1, "status": "data_failure", "snapshot_at": snapshot_at,
            "snapshot_id": None, "markets": [], "sources": [], "daily_history": [], "gaps": [message],
            "scoped_gaps": [scoped_gap(message)]}


def snapshot_files(archive):
    files = []
    for path in archive.glob("*.json.gz"):
        match = NAME.fullmatch(path.name)
        if match:
            try:
                stamp = datetime.strptime(match[1], DATE_FORMAT).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            files.append((stamp, path))
    return sorted(files)


def read_snapshot(path, stamp):
    if path.stat().st_size > MAX_FILE:
        raise ValueError("snapshot exceeds compressed size cap")
    digest = NAME.fullmatch(path.name)[2]
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("snapshot checksum mismatch")
    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as file:
        data = file.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError("snapshot exceeds expanded size cap")
    snapshot = json.loads(data)
    if (snapshot["schema_version"] != 1 or datetime.fromisoformat(snapshot["snapshot_at"]) != stamp
            or snapshot["status"] not in ("partial", "data_failure", "complete")):
        raise ValueError("invalid snapshot version, status or timestamp")
    validate(snapshot, stamp)
    if "scoped_gaps" not in snapshot:
        snapshot["scoped_gaps"] = legacy_scoped_gaps(snapshot)
    snapshot["snapshot_id"] = digest
    return snapshot


def load_market(as_of: datetime, archive: Path) -> dict:
    """Select only the last fully observed capture at or before an aware cutoff."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must include a timezone")
    try:
        eligible = [(s, p) for s, p in snapshot_files(Path(archive)) if s <= as_of]
        if not eligible:
            return failure("No market snapshot had been captured by the requested cutoff.")
        stamp, path = eligible[-1]
        if as_of - stamp > STALE_AFTER:
            return failure("Latest market capture is older than 36 hours.", stamp.isoformat())
        if len(eligible) > 1 and stamp == eligible[-2][0]:
            return failure("Conflicting market captures have the same timestamp.", stamp.isoformat())
        return read_snapshot(path, stamp)
    except ARCHIVE_ERRORS as exc:
        return failure(f"Market archive unavailable ({exc}).")


def compare(previous, current):
    before = {market["exchange"]: market for market in previous.get("markets", [])}
    for market in current["markets"]:
        prior = before.get(market["exchange"])
        market["changes"] = None
        if not (prior and prior["directory_complete"] and market["directory_complete"]):
            continue
        old = {r["provider_symbol"]: r for r in prior["listings"]}
        new = {r["provider_symbol"]: r for r in market["listings"]}
        changed = []
        for symbol in sorted(old.keys() & new.keys()):
            fields = ("name", "composite_figi", "currency")
            if any(old[symbol][f] != new[symbol][f] for f in fields):
                changed.append(symbol)
        missing = old.keys() - new.keys()
        delisted = set(market["delisted_provider_symbols"])
        market["changes"] = {
            "since": previous["snapshot_at"], "added": sorted(new.keys() - old.keys()),
            "provider_marked_delisted": sorted(missing & delisted),
            "missing_unconfirmed": sorted(missing - delisted), "changed_identity": changed,
        }


def refresh(archive: Path) -> Path:
    """Write an immutable capture, reusing a usable one for up to 15 minutes."""
    archive = Path(archive)
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (archive / ".refresh.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another market refresh is active") from exc
        files = snapshot_files(archive)
        previous = {}
        if files:
            stamp, path = files[-1]
            try:
                previous = read_snapshot(path, stamp)
            except ARCHIVE_ERRORS:
                pass  # Preserve invalid or older formats, never reuse them as today's inputs.
            if len(files) > 1 and files[-2][0] == stamp:
                previous = {}
            if previous:
                age = now() - stamp
                if age < timedelta(0):
                    raise RuntimeError("archive contains a future-dated capture; check the clock")
                if previous["status"] != "data_failure" and age < timedelta(minutes=15):
                    return path
        stored = list(archive.glob("*.json.gz"))
        size = sum(p.stat().st_size for p in stored)
        if len(stored) >= MAX_SNAPSHOTS or size >= MAX_BYTES:
            raise RuntimeError("market archive at capacity; rotate to a new archive")
        snapshot = collect()
        if any(datetime.fromisoformat(source["retrieved_at"]) > datetime.fromisoformat(snapshot["snapshot_at"])
               for source in snapshot["sources"]):
            raise RuntimeError("clock moved backward during market capture")
        compare(previous, snapshot)
        validate(snapshot, datetime.fromisoformat(snapshot["snapshot_at"]))
        data = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        if len(data) > MAX_JSON:
            raise RuntimeError("snapshot exceeds expanded size cap")
        payload = gzip.compress(data, compresslevel=6, mtime=0)
        if len(payload) > MAX_FILE or size + len(payload) > MAX_BYTES:
            raise RuntimeError("market archive size cap reached")
        stamp = datetime.fromisoformat(snapshot["snapshot_at"]).astimezone(timezone.utc)
        path = archive / f"{stamp.strftime(DATE_FORMAT)}-{hashlib.sha256(payload).hexdigest()}.json.gz"
        with tempfile.NamedTemporaryFile(dir=archive, prefix=".capture-", delete=False) as temp:
            tmp = Path(temp.name)
            try:
                temp.write(payload)
                temp.flush()
                os.fsync(temp.fileno())
                os.chmod(tmp, 0o400)
                os.link(tmp, path)  # atomic, and cannot replace an existing capture
            finally:
                tmp.unlink(missing_ok=True)
        return path
