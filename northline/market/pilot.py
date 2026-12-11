"""Verify the inputs collected for one Eastern morning."""

from collections import Counter
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from northline.sessions import session_context
from northline.option_sources import option_sources
from northline.volatility import refresh as refresh_vix

from . import ARCHIVE_ERRORS, DATE_FORMAT, NAME, read_snapshot, refresh
from .providers import ET, now


def country_evidence(snapshot, country, expected_date):
    """The archive reader has already validated price-to-listing joins and source receipts."""
    markets = [market for market in snapshot["markets"] if market["country"] == country]
    listings = sum(market["listing_count"] for market in markets)
    sessions = Counter(price["session_date"] for market in markets for price in market["prices"])
    usable = sessions[expected_date]
    gaps = [g["message"] for g in snapshot["scoped_gaps"] if g["country"] == country]
    if not listings:
        gaps.append("No active listings in this capture.")
    if not usable:
        gaps.append(f"No matched close for the latest completed regular session ({expected_date}).")
    return {"listing_count": listings, "prices_by_session": dict(sorted(sessions.items())),
            "usable_price_count": usable, "gaps": gaps}


def run_pilot(archive: Path) -> dict:
    started = now()
    eastern_day = started.astimezone(ET).date()
    cutoff = datetime.combine(eastern_day, time(8, 45), ET)
    receipt = {
        "status": "incomplete", "started_at": started.isoformat(), "cutoff": cutoff.isoformat(),
        "snapshot_file": None, "snapshot_at": None, "snapshot_id": None,
        "write_completed_at": None, "verified_at": None, "countries": {}, "gaps": [],
    }
    if started >= cutoff:
        receipt.update(status="late", gaps=["Pilot started at or after the morning cutoff."])
        return receipt

    written = None
    try:
        sessions = session_context(started)
        for country in ("US", "CA"):
            session = sessions[country]
            receipt["countries"][country] = {
                "open": session["open"], "calendar": session["calendar"],
                "expected_session_date": session["previous_close"][:10],
            }
        if not any(row["open"] for row in receipt["countries"].values()):
            receipt.update(status="markets_closed", gaps=["Neither market has a regular session today."])
            return receipt

        path = refresh(archive, reuse_recent=False, publish_before=cutoff)
        written = now()
        receipt.update(snapshot_file=str(path), write_completed_at=written.isoformat())
        stamp = datetime.strptime(NAME.fullmatch(path.name)[1], DATE_FORMAT).replace(tzinfo=timezone.utc)
        if not started <= stamp <= written:
            raise ValueError("archive timestamp falls outside this collection attempt")
        snapshot = read_snapshot(path, stamp)
        receipt.update(snapshot_at=snapshot["snapshot_at"], snapshot_id=snapshot["snapshot_id"])
        if any(datetime.fromisoformat(source["retrieved_at"]) < started for source in snapshot["sources"]):
            raise ValueError("source receipt predates this collection attempt")
        receipt["gaps"] = [g["message"] for g in snapshot["scoped_gaps"] if g["country"] is None]
        for country, row in receipt["countries"].items():
            row.update(country_evidence(snapshot, country, row["expected_session_date"]))
        finished = now()
        if finished < written:
            raise ValueError("clock moved backward during archive verification")
        receipt["verified_at"] = finished.isoformat()
        if all(row["listing_count"] and row["usable_price_count"] for row in receipt["countries"].values()):
            receipt["status"] = "verified"
    except (ImportError, RuntimeError, *ARCHIVE_ERRORS) as exc:
        receipt["gaps"].append(f"Pilot collection or verification failed ({exc}).")
        finished = now()
        receipt["failed_at"] = finished.isoformat()

    if finished >= cutoff or (written is not None and written >= cutoff):
        receipt["status"] = "late"
        if written is None:
            receipt["gaps"].append("Pilot reached the morning cutoff without a saved capture.")
        elif written >= cutoff:
            receipt["gaps"].append("Archive write completion was observed at or after the morning cutoff.")
        else:
            receipt["gaps"].append("Archive was written before the cutoff but verification missed the deadline.")
    if receipt["verified_at"] and receipt["status"] != "late":
        from northline.analysis import annotate_capture
        receipt["evidence_analysis"] = annotate_capture(finished, snapshot, sessions, archive, cutoff)
        if receipt["status"] == "verified" and sessions["US"]["open"]:
            try:
                if option_sources(finished):
                    receipt["vix"] = "deadline"
                    # Check the remaining budget after analysis, immediately before collection.
                    before_vix = now()
                    if finished <= before_vix and before_vix + timedelta(seconds=20) < cutoff:
                        refresh_vix(archive.parent / "volatility", publish_before=cutoff)
                        receipt["vix"] = "archived"
            except (RuntimeError, *ARCHIVE_ERRORS):
                receipt["vix"] = "unavailable"
        completed = now()
        receipt["completed_at"] = completed.isoformat()
        if completed >= cutoff:
            receipt["status"] = "late"
            receipt["gaps"].append("Market verification was timely. The optional evidence stage finished at or after the cutoff.")
        elif completed < finished:
            receipt["status"] = "incomplete"
            receipt["gaps"].append("Clock moved backward after market verification.")
    return receipt
