"""Point-in-time calibration of the long-equity setup."""

import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path


_RULEBOOK = Path(__file__).resolve().parents[1] / "data" / "rules" / "equity.json"
_TEACHING_IDS = ("P009", "P020", "P030", "P048", "E011")


def utc(value: datetime) -> datetime:
    """Require an instant. A naive wall time is ambiguous at a replay boundary."""
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Expected a timezone-aware datetime.")
    return value.astimezone(timezone.utc)


def instant(value: str) -> datetime:
    return utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


@lru_cache(maxsize=1)
def _rulebook() -> dict:
    return json.loads(_RULEBOOK.read_text(encoding="utf-8"))


def _versions(as_of: datetime) -> list:
    cutoff = utc(as_of)
    book = _rulebook()
    versions = {}
    for source in book["sources"]:
        known_at = max(instant(source["published_at"]), instant(source["verified_at"]))
        if known_at <= cutoff:
            key = source["id"]
            if key not in versions or known_at > versions[key][0]:
                versions[key] = (known_at, source)

    return [versions[key][1] for key in sorted(versions)]


def _calibration(versions: list, actions: tuple) -> dict:
    questions = [
        q["question"] for source in versions for q in source["questions"]
        if "action" not in q or q["action"] in actions
    ]
    if questions:
        reasons = questions
    elif versions:
        reasons = ["Verified source context is available. Entry and add criteria still require calibration."]
    else:
        reasons = ["No verified setup evidence was available by this cutoff."]
    state = {
        "status": "calibration",
        "reasons": reasons,
        "sources": [source["url"] for source in versions],
    }
    for action in actions:
        field = f"{action}_conditions"
        conditions = [
            f"{source['id']} — {condition}"
            for source in versions for condition in source.get(field, [])
        ]
        if conditions:
            state[field] = conditions
    return state


def rule_state(as_of: datetime) -> dict:
    """Return the teaching summaries, conditions, questions and links known by cutoff."""
    versions = _versions(as_of)
    state = _calibration(versions, ("entry", "add"))
    teachings = {
        source["index_id"]: source
        for source in versions if source.get("teaching_summary")
    }
    if all(index_id in teachings for index_id in _TEACHING_IDS):
        state["teaching_sources"] = {
            index_id: teachings[index_id]["teaching_summary"] for index_id in _TEACHING_IDS
        }
        state["teaching_urls"] = {index_id: teachings[index_id]["url"] for index_id in _TEACHING_IDS}
    return state


def source_versions(as_of: datetime) -> list:
    """Provenance for the exact versions a historical report can cite."""
    fields = ("id", "url", "published_at", "verified_at", "text_sha256")
    return [{key: source[key] for key in fields} for source in _versions(as_of)]


def oversold_exit(previous: float, current: float) -> str:
    """Observe the direction of two supplied consecutive, comparable RSI readings."""
    for value in (previous, current):
        if type(value) not in (int, float) or not 0 <= value <= 100:
            return "unknown"
    if previous == 30 or current == 30:
        return "unknown"
    return "support" if previous < 30 < current else "oppose"


def eligibility(as_of: datetime, action: str) -> dict:
    """Current live gate, shared by real replays. A source observation cannot unlock it."""
    if action not in ("entry", "add"):
        raise ValueError("Action must be entry or add.")
    state = _calibration(_versions(as_of), (action,))
    return {**state, "action": action, "eligible": False}
