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
# A corporate filing can supply earnings context. P020 requires separate fund holdings.
FILING_CONTEXT = {
    "P030": {"NetIncomeLoss", "NetCashProvidedByUsedInOperatingActivities"},
    "P048": {"NetIncomeLoss"},
}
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


def _applicable(selection, packet):
    kept = {}
    for lesson, fact_ids in selection.items():
        refs = [i for i in fact_ids if packet["concepts"][i] in FILING_CONTEXT[lesson]]
        if refs:
            kept[lesson] = refs
    return kept


def _teaching_context(strategy):
    summaries = strategy.get("teaching_sources", {})
    return {key: summaries[key] for key in FILING_CONTEXT if key in summaries}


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
    if archive is None:
        return None
    try:
        with publication_lock(archive, fcntl.LOCK_SH):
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
        if (record["model"] != MODEL_ID or completed > as_of or completed >= cutoff or _freeze(completed) != cutoff
                or not _valid(record["selected"], teachings, packet)
                or _applicable(record["selected"], packet) != record["selected"]):
            return None
        return record["selected"]
    except (OSError, ValueError, AttributeError, KeyError, TypeError, OverflowError, RecursionError):
        return None


def _save(archive, key, record, completed, deadline, teachings, packet):
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = _json({**record, "sha256": hashlib.sha256(_json(record)).hexdigest()})
    if len(raw) > MAX_BYTES:
        return "deterministic_fallback"
    with (archive / ".writer.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = archive / f"{key}.json"
        if path.exists():
            if _read(archive, key, _clock(), teachings, packet) is not None:
                return "reused"
            return "deterministic_fallback"
        if sum(1 for _ in archive.iterdir()) >= MAX_RECORDS + 1:
            return "archive_full"
        publish_immutable(path, raw, completed, deadline)
        return "archived" if record["selected"] else "abstained"


def annotate_capture(as_of, market, sessions, market_archive, deadline):
    """Freeze reading pointers after market verification and before the Eastern cutoff."""
    try:
        from .evidence_model import MAX_SECONDS, MODEL_ID, select_evidence
        started = _clock()
        if started >= deadline or deadline != _freeze(as_of):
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
        archive = root / "analysis"
        key = _key(as_of, market, teachings, packet)
        if _read(archive, key, started, teachings, packet) is not None:
            return "reused"
        if _clock() + timedelta(seconds=MAX_SECONDS + 2) >= deadline:
            return "deadline"
        selected = select_evidence(teachings.copy(), packet["descriptions"].copy())
        completed = _clock()
        if completed < as_of or completed >= deadline:
            return "deadline"
        if not _valid(selected, teachings, packet):
            return "deterministic_fallback"
        selected = _applicable(selected, packet)
        record = {"input": key, "model": MODEL_ID, "completed_at": completed.isoformat(),
                  "selected": selected}
        return _save(archive, key, record, completed, deadline, teachings, packet)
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
    selected = _read(archive, key, as_of, teachings, packet) if as_of >= _freeze(as_of) else None
    lines.append(packet["identity"])
    lines.extend(f"- {fact_id}: {fact}" for fact_id, fact in packet["facts"].items())
    if selected is None:
        lines.append("Deterministic filing summary. No usable frozen model selection at this cutoff.")
    else:
        pointers = [f"{lesson} ({', '.join(ids)})" for lesson, ids in sorted(selected.items())]
        if pointers:
            lines.append("Local AI reading pointers: " + ", ".join(pointers) + ".")
        else:
            lines.append("Local AI returned no applicable reading pointer.")
    if "NetCashProvidedByUsedInOperatingActivities" in packet["concepts"].values():
        lines.append("Operating cash flow alone leaves free cash flow undetermined.")
    lines.append("One annual observation cannot establish a trend or confirm a setup. "
                 "Entry and add decisions remain in calibration.")
    return lines
