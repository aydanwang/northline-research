"""Archive bounded local evidence selections during collection. Replay uses only frozen IDs."""

import fcntl
import hashlib
import json
import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .evidence_packets import build_packets
from .filings import load_filings
from .market import publication_lock, publish_immutable
from .rules import instant, rule_state, source_versions
from .sessions import market_scope


EASTERN = ZoneInfo("America/New_York")
CONTEXT = ("P020", "P030", "P048")
MAX_RECORDS = 512
MAX_BYTES = 2048


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _freeze(as_of: datetime) -> datetime:
    return datetime.combine(as_of.astimezone(EASTERN).date(), time(8, 45), EASTERN)


def _clock() -> datetime:
    return datetime.now(timezone.utc)


def _key(as_of, market, teachings, packet):
    # A correction, different issue or distinct source version invalidates a prior selection.
    bound = ["filing-cross-reference-v1", _freeze(as_of).isoformat(), market["snapshot_id"],
             source_versions(as_of), teachings, packet]
    return hashlib.sha256(_json(bound)).hexdigest()


def _valid(selection, teachings, packet):
    if not isinstance(selection, dict) or not selection.keys() <= teachings.keys():
        return False
    for ids in selection.values():
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 2
                or not all(type(item) is str and item in packet["facts"] for item in ids)
                or len(ids) != len(set(ids))):
            return False
    return True


def _teaching_context(strategy):
    summaries = strategy.get("teaching_sources", {})
    return {key: summaries[key] for key in CONTEXT if key in summaries}


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _read(archive, key, as_of, teachings, packet):
    """Only return a complete, fixed-cutoff record that still matches all current inputs."""
    cutoff = _freeze(as_of)
    if archive is None or as_of < cutoff:
        return None
    try:
        with publication_lock(archive, fcntl.LOCK_SH | fcntl.LOCK_NB):
            path = archive / f"{key}.json"
            if any(archive.glob(f".capture-{path.name}.pending-*")):
                return None
            with path.open("rb") as source:
                raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        record = json.loads(raw, object_pairs_hook=_no_duplicate_keys)
        if not isinstance(record, dict) or set(record) != {"input", "model", "selected", "completed_at", "sha256"}:
            return None
        digest = record.pop("sha256")
        if digest != hashlib.sha256(_json(record)).hexdigest() or record["input"] != key:
            return None
        from .evidence_model import MODEL_ID
        completed = instant(record["completed_at"])
        if (record["model"] != MODEL_ID or completed >= cutoff or _freeze(completed) != cutoff
                or not _valid(record["selected"], teachings, packet)):
            return None
        return record["selected"]
    except (OSError, ValueError, AttributeError, KeyError, TypeError, OverflowError, RecursionError):
        return None


def _save(archive, key, record, completed, deadline):
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = _json({**record, "sha256": hashlib.sha256(_json(record)).hexdigest()})
    if len(raw) > MAX_BYTES:
        return False
    with (archive / ".writer.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = archive / f"{key}.json"
        if path.exists() or sum(1 for _ in archive.iterdir()) >= MAX_RECORDS + 1:
            return False
        publish_immutable(path, raw, completed, deadline)
        return True


def annotate_capture(as_of, market, sessions, market_archive, deadline):
    """Optional stage after market verification. It can never change the market receipt status."""
    try:
        from .evidence_model import MAX_SECONDS, MODEL_ID, select_evidence
        if _clock() >= deadline or deadline != _freeze(as_of):
            return "deadline"
        strategy = rule_state(as_of)
        teachings = _teaching_context(strategy)
        countries = market_scope(os.environ.get("NORTHLINE_OPEN_MARKETS"))
        if not teachings or "US" not in countries or not sessions["US"]["open"]:
            return "no_evidence"
        root = Path(market_archive).parent
        filings = load_filings(as_of, root / "filings")
        packets = build_packets(as_of, market, filings, sessions, countries)
        if len(packets) != 1:
            return "no_evidence"
        packet = packets[0]
        if _clock() + timedelta(seconds=MAX_SECONDS + 2) >= deadline:
            return "deadline"
        selected = select_evidence(teachings.copy(), packet["descriptions"].copy())
        completed = _clock()
        if completed < as_of or completed >= deadline:
            return "deadline"
        if not _valid(selected, teachings, packet):
            return "deterministic_fallback"
        key = _key(as_of, market, teachings, packet)
        record = {"input": key, "model": MODEL_ID, "completed_at": completed.isoformat(),
                  "selected": selected}
        if _save(root / "analysis", key, record, completed, deadline):
            return "archived" if selected else "abstained"
    except (OSError, ImportError, RuntimeError, ValueError, KeyError, TypeError, OverflowError):
        pass
    return "deterministic_fallback"


def analysis_lines(as_of, market, strategy, filings, sessions, countries, archive):
    teachings = _teaching_context(strategy)
    if not teachings:
        return []
    lines = ["", "Company evidence review"]
    if not countries:
        return lines + ["AI analysis skipped. No open market in scope."]
    if "US" not in countries:
        return lines + ["AI analysis skipped. Canadian issuer-matched filings are unavailable."]
    gaps = []
    packets = build_packets(as_of, market, filings, sessions, countries, gaps=gaps)
    lines.extend(f"- {gap}" for gap in gaps)
    if len(packets) != 1:
        return lines + ["AI analysis skipped. No usable issuer-matched filing and prior-session price."]
    packet = packets[0]
    key = _key(as_of, market, teachings, packet)
    selected = _read(archive, key, as_of, teachings, packet)
    lines.append(packet["identity"])
    lines.extend(f"- {fact_id}: {fact}" for fact_id, fact in packet["facts"].items())
    if selected is None:
        lines.append("Deterministic filing summary. No usable frozen model selection at this cutoff.")
    else:
        pointers = []
        for lesson, ids in sorted(selected.items()):
            # The sustained-earnings lesson can refer only to a reported earnings observation.
            ids = [i for i in ids if lesson != "P048" or packet["concepts"][i] == "NetIncomeLoss"]
            if ids:
                pointers.append(f"{lesson} ({', '.join(ids)})")
        if pointers:
            lines.append("Local AI reading pointers: " + ", ".join(pointers) + ".")
        else:
            lines.append("Local AI returned no applicable reading pointer.")
    if "NetCashProvidedByUsedInOperatingActivities" in packet["concepts"].values():
        lines.append("Operating cash flow alone leaves free cash flow undetermined.")
    lines.append("One annual observation cannot establish a trend or confirm a setup. "
                 "Entry and add decisions remain in calibration.")
    return lines
