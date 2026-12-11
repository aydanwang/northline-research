"""python3 -m northline.market refresh | inspect | pilot"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from . import load_market, refresh
from .pilot import run_pilot
from .providers import now


def main(argv=None):
    parser = argparse.ArgumentParser(description="Capture and inspect private market observations.")
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("refresh", help="fetch a bounded current observation")
    pilot = commands.add_parser("pilot", help="collect and verify inputs for this Eastern morning")
    inspect = commands.add_parser("inspect", help="inspect historical coverage offline")
    inspect.add_argument("--as-of", type=datetime.fromisoformat, required=True)
    for cmd in (capture, inspect, pilot):
        cmd.add_argument("--archive", type=Path, default=Path("var/market"))
    args = parser.parse_args(argv)
    if args.command == "pilot":
        receipt = run_pilot(args.archive)
        print(json.dumps(receipt, indent=2))
        return 0 if receipt["status"] == "verified" else 2
    try:
        path = refresh(args.archive) if args.command == "refresh" else None
        result = load_market(now() if path else args.as_of, args.archive)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"market: {exc}\n")
    summary = {k: result[k] for k in ("status", "snapshot_at", "snapshot_id", "gaps")}
    if path:
        summary["snapshot_file"] = str(path)
    summary["markets"] = [{k: m[k] for k in ("exchange", "country", "listing_count", "priced_count")}
                         for m in result["markets"]]
    summary["daily_series_count"] = len(result["daily_history"])
    print(json.dumps(summary, indent=2))
    return 2 if result["status"] == "data_failure" else 0


if __name__ == "__main__":
    raise SystemExit(main())
