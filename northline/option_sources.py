"""Point-in-time access to public options lesson summaries, offline."""

import json
from datetime import datetime
from pathlib import Path

from .rules import instant, utc


_RULEBOOK = Path(__file__).resolve().parents[1] / "data" / "rules" / "options.json"


def option_sources(as_of: datetime) -> dict[str, dict]:
    """Return each lesson's latest publication both public and verified at cutoff.

    Later readings of the same publication can revise the extraction. A late
    discovery of an older publication cannot supersede a newer one.
    """
    cutoff = utc(as_of)
    book = json.loads(_RULEBOOK.read_text(encoding="utf-8"))
    versions = {}
    for source in book["sources"]:
        published = instant(source["published_at"])
        verified = instant(source["verified_at"])
        if published > cutoff or verified > cutoff:
            continue
        key = source["id"]
        version = (published, verified)
        by_time = versions.setdefault(key, {})
        if version in by_time and by_time[version] != source:
            raise ValueError(f"Conflicting options source versions for {key}.")
        by_time[version] = source

    return {key: records[max(records)] for key, records in sorted(versions.items())}
