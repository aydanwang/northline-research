"""Offline replay of the live eligibility gate and isolated, fictional test cases."""

import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .rules import eligibility, instant, oversold_exit, source_versions, utc


def replay(as_of: datetime) -> dict:
    """Replay the real gate with only source versions available at the requested instant."""
    return {
        "kind": "rule_replay",
        "as_of": utc(as_of).isoformat(),
        "decisions": [eligibility(as_of, action) for action in ("entry", "add")],
        "source_versions": source_versions(as_of),
    }


# These checks are explicit test inputs. They do not define a live screen.
_COMMON_CHECKS = ("earnings_review", "cash_flow_review", "chart_exercise")
_ACTION_CHECK = {"entry": "entry_review", "add": "add_review"}


def _required_text(record, key):
    value = record[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing {key} in fixture record.")
    return value


def _visible_evidence(records, cutoff):
    """Find the latest known period and then its latest released revision per origin."""
    grouped = defaultdict(list)
    for row in records:
        recorded = instant(row["recorded_at"])
        if recorded > cutoff:
            continue
        period, release = instant(row["period_end"]), instant(row["released_at"])
        if not period <= release <= recorded:
            raise ValueError("Fixture evidence must be observed, released, then recorded.")
        key = tuple(_required_text(row, k) for k in ("listing_id", "check", "origin"))
        grouped[key].append(((period, release), row))

    current = defaultdict(list)
    for (listing, check, _), versions in grouped.items():
        latest = max(rank for rank, _ in versions)
        current[listing, check].extend(row for rank, row in versions if rank == latest)
    return current


def _assessment(check, rows, cutoff):
    findings = set()
    citations = {}
    for row in rows:
        origin = _required_text(row, "origin")
        locator = _required_text(row, "locator")
        if check == "chart_exercise":
            finding = oversold_exit(row.get("previous_rsi"), row.get("current_rsi"))
            if not row.get("previous_period_end") or (
                instant(row["previous_period_end"]) >= instant(row["period_end"])
            ):
                finding = "unknown"
        else:
            finding = row.get("finding", "unknown")
            if finding not in ("support", "oppose", "unknown"):
                raise ValueError("Fixture findings must be support, oppose or unknown.")
        expires = instant(row["expires_at"])
        if expires <= cutoff:
            finding = "stale"
        findings.add(finding)
        citation = {
            "origin": origin, "locator": locator, "finding": finding,
            **{k: row[k] for k in ("period_end", "released_at", "recorded_at", "expires_at")},
        }
        if check == "chart_exercise":
            citation.update(
                (k, row.get(k)) for k in ("previous_period_end", "previous_rsi", "current_rsi")
            )
        citations[json.dumps(citation, sort_keys=True)] = citation

    if {"oppose", "support"} <= findings:
        status = "contradictory"
    elif not findings:
        status = "missing"
    else:
        status = next(s for s in ("oppose", "unknown", "stale", "support") if s in findings)
    return {"status": status, "evidence": [citations[k] for k in sorted(citations)]}


def replay_synthetic(as_of: datetime, fixture: dict) -> dict:
    """Exercise explicit fixture outcomes. No input here is used by eligibility()."""
    if fixture["kind"] != "synthetic_eligibility_fixture_v1":
        raise ValueError("Expected a version 1 synthetic eligibility fixture.")
    cutoff = utc(as_of)
    evidence = _visible_evidence(fixture["evidence"], cutoff)
    results = {}
    for case in fixture["cases"]:
        if instant(case["known_at"]) > cutoff:
            continue
        listing = _required_text(case, "listing_id")
        action = case["action"]
        if action not in _ACTION_CHECK or (listing, action) in results:
            raise ValueError("Expected one case per listing and entry/add action.")
        checks = {
            name: _assessment(name, evidence[listing, name], cutoff)
            for name in (*_COMMON_CHECKS, _ACTION_CHECK[action])
        }
        # A copied citation cannot serve as distinct evidence for two fixture checks.
        used = set()
        reused = set()
        for assessment in checks.values():
            references = {(e["origin"], e["locator"]) for e in assessment["evidence"]}
            reused.update(used & references)
            used.update(references)
        passes = not reused and all(check["status"] == "support" for check in checks.values())
        results[listing, action] = {
            "listing_id": listing, "action": action,
            "fixture_outcome": "qualifies" if passes else "blocked",
            "checks": checks,
            "reused_evidence": [list(ref) for ref in sorted(reused)],
        }
    return {
        "kind": "synthetic_replay", "as_of": cutoff.isoformat(),
        "cases": [results[k] for k in sorted(results)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, type=instant, help="ISO timestamp with offset")
    parser.add_argument("--synthetic", type=Path, metavar="FIXTURE")
    args = parser.parse_args()
    if args.synthetic is None:
        result = replay(args.as_of)
    else:
        fixture = json.loads(args.synthetic.read_text(encoding="utf-8"))
        result = replay_synthetic(args.as_of, fixture)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
