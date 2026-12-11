"""Check the desktop response of each distinct public share link, once."""

import argparse
import csv
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit


INVENTORY = Path(__file__).resolve().parents[2] / "references/reading-index.json"
SHARE_PREFIX = "https://link.blossomsocial.com/7uYa/"


def probe(url):
    result = subprocess.run(
        [
            "curl", "--disable", "--silent", "--output", "/dev/null",
            "--proto", "=https", "--max-time", "8", "--max-filesize", "524288",
            "--user-agent", "NorthlineResearch/1.0 (public link audit)",
            "--write-out", "%{http_code}\n%{redirect_url}", url,
        ],
        capture_output=True, text=True,
    )
    status, _, location = result.stdout.partition("\n")
    if result.returncode:
        return status, "", f"curl_error_{result.returncode}"
    if status in {"403", "429"} or status.startswith("5"):
        return status, "", "service_stop"
    if location:
        target = urlsplit(location)
        if target.hostname == "apps.apple.com" and target.path.rstrip("/").endswith("/id1592237485"):
            return status, target.hostname, "app_listing"
        return status, target.hostname or "", "inspect_redirect"
    return status, "", "inspect_response"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", nargs="?", type=Path, default=INVENTORY)
    entries = json.loads(parser.parse_args().inventory.read_text())["entries"]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("id", "same_locator_as", "http", "destination_host", "result"))
    first_id = {}
    responses = {}
    stopped = False
    for entry in entries:
        key, url = entry["id"], entry["locator"]
        if not url:
            writer.writerow((key, "", "", "", "missing_locator"))
            continue
        duplicate = first_id.get(url, "")
        first_id.setdefault(url, key)
        if not url.startswith(SHARE_PREFIX):
            response = ("", "", "inspect_locator")
        elif url in responses:
            response = responses[url]
        elif stopped or len(responses) >= 120:
            response = ("", "", "unattempted")
            stopped = True
        else:
            if responses:
                time.sleep(1)
            response = responses[url] = probe(url)
            stopped = response[2].startswith("curl_error") or response[2] == "service_stop"
        writer.writerow((key, duplicate, *response))
    return int(stopped)


if __name__ == "__main__":
    sys.exit(main())
