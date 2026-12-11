"""Local Orca delivery driver for a single verified mailbox."""
import argparse
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time as clock
from zoneinfo import ZoneInfo

import exchange_calendars

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"
STATE = LOCAL / "mail"
ET = ZoneInfo("America/New_York")


def open_markets(day):
    return [name for name, code in (("US", "XNYS"), ("Canada", "XTSE"))
            if exchange_calendars.get_calendar(code).is_session(day.isoformat())]


def atomic_write(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        stream.write(value)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


@contextmanager
def locked(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("a") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def times(day):
    return tuple(datetime.combine(day, time(hour, minute), ET)
                 for hour, minute in ((8, 45), (9, 0), (9, 15)))


def header(day, markets):
    return f"Northline Research | {day.isoformat()}\nOpen markets: {', '.join(markets)}\nEvidence cutoff: 8:45 a.m. Eastern\n\n"


def unavailable(day, markets, detail):
    return header(day, markets) + "SCAN INCOMPLETE\n" + detail + "\nNo buy proposals issued.\n"


def prepare(day, markets):
    """Use an isolated output, never yesterday's report or a half-written file."""
    prefix = STATE / day.isoformat()
    cutoff, _, _ = times(day)
    with locked(prefix / "prepare.lock"):
        if (prefix / "ready.txt").exists():
            return
        if not (ROOT / "northline" / "scan.py").is_file():
            atomic_write(prefix / "status.txt", unavailable(day, markets, "The scanner is being commissioned."))
            return
        python = ROOT / ".venv/bin/python"
        if not python.exists():
            python = Path(sys.executable)
        with tempfile.TemporaryDirectory(dir=prefix) as temp:
            dest = Path(temp) / "report.txt"
            try:
                subprocess.run([str(python), "-m", "northline.scan", "--as-of", cutoff.isoformat(),
                                "--output", str(dest)], cwd=ROOT, capture_output=True,
                               env={**os.environ, "NORTHLINE_OPEN_MARKETS": ",".join(markets)},
                               timeout=600, check=True)
                body = dest.read_text(encoding="utf-8").strip()
                if not body or len(body) > 220_000:
                    raise ValueError("report size")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                atomic_write(prefix / "status.txt", unavailable(day, markets,
                             f"The scanner could not produce a verified brief ({type(error).__name__})."))
                raise
            atomic_write(prefix / "ready.txt", header(day, markets) + body + "\n")


def body_at_delivery(day, markets):
    prefix = STATE / day.isoformat()
    body = unavailable(day, markets, "A completed scan was unavailable at delivery time.")
    for file in ("ready.txt", "status.txt"):
        if (prefix / file).is_file():
            body = (prefix / file).read_text(encoding="utf-8")
            break
    # Archived reports before the operator decision retain their original policy.
    policy_path = ROOT / "paper" / "guidelines.json"
    policy = json.loads(policy_path.read_text())["standard_rsi14"]
    cutoff = times(day)[0]
    if (policy["status"] == "approved" and datetime.fromisoformat(policy["effective_at"]) <= cutoff
            and not re.search(r"(?i)14[- ](?:day|period|session).*?RSI|RSI.{0,35}14[- ](?:day|period|session)", body)):
        body += ("\n" + policy["display_label"] + "\n"
                 "No verified value was supplied for this brief. This observation carries no weight in buy eligibility.\n")
    return body


def orca(args):
    binary = shutil.which("orca") or "/usr/local/bin/orca"
    run = subprocess.run([binary, "gmail", *args, "--json"], capture_output=True, text=True, timeout=40)
    if run.returncode:
        raise RuntimeError("Orca Gmail returned an error; check the delivery receipt and Sent mailbox.")
    data = json.loads(run.stdout)
    if not data.get("ok"):
        raise RuntimeError("Orca Gmail did not confirm the operation.")
    return data["result"]


def verified_mail(result, account, subject):
    return (result.get("account") == account and result.get("subject") == subject
            and result.get("to") == [account] and result.get("cc") == []
            and result.get("bcc") == [])


def stage_draft(day, markets, account, gateway):
    """Prepare the first day's private draft for replacement by the morning job."""
    prefix = STATE / day.isoformat()
    with locked(prefix / "delivery.lock"):
        if (prefix / "delivery.json").exists() or (prefix / "staged.json").exists():
            return
        subject = f"Northline Research | Morning brief | {day.isoformat()}"
        body = prefix / "preview.txt"
        atomic_write(body, header(day, markets) + "Scheduled draft. The morning job will fill in the report before delivery.\n")
        draft = gateway(["draft", "--account", account, "--to", account, "--subject", subject, "--body-file", str(body)])
        if not verified_mail(draft, account, subject) or not draft.get("ref", "").startswith("gmail:draft:"):
            raise RuntimeError("Unexpected Gmail draft receipt")
        atomic_write(prefix / "staged.json", json.dumps({"draft": draft["ref"], "account": account}))


def deliver(day, markets, account, now=None, gateway=orca):
    prefix = STATE / day.isoformat()
    receipt = prefix / "delivery.json"
    stamp = now or (lambda: datetime.now(ET))
    _, target, deadline = times(day)
    subject = f"Northline Research | Morning brief | {day.isoformat()}"
    with locked(prefix / "delivery.lock"):
        record = json.loads(receipt.read_text()) if receipt.exists() else {}
        if record.get("sent"):
            return "already delivered"
        if record and record["account"] != account:
            raise RuntimeError("The receipt belongs to another mailbox.")
        if record.get("attempted"):
            query = f'in:sent from:{account} to:{account} subject:"{subject}"'
            found = gateway(["search", query, "--account", account, "--limit", "10"])
            if found.get("account") != account:
                raise RuntimeError("Unexpected Gmail search account")
            for thread in found.get("threads", []):
                if thread.get("subject") == subject:
                    record["sent"] = True
                    record["reconciled"] = True
                    atomic_write(receipt, json.dumps(record))
                    return "delivery reconciled"
        if not target <= stamp() < deadline:
            return "outside delivery window"
        if "draft" not in record:
            body = prefix / "outbound.txt"
            atomic_write(body, body_at_delivery(day, markets))
            args = ["draft", "--account", account, "--to", account, "--subject", subject, "--body-file", str(body)]
            staged = prefix / "staged.json"
            expected_ref = None
            if staged.exists():
                early = json.loads(staged.read_text())
                if early["account"] != account:
                    raise RuntimeError("Unexpected staged Gmail account")
                expected_ref = early["draft"]
                args.extend(["--draft", expected_ref])
            draft = gateway(args)
            ref = draft.get("ref", "")
            if (not verified_mail(draft, account, subject) or not ref.startswith("gmail:draft:")
                    or (expected_ref is not None and ref != expected_ref)):
                raise RuntimeError("Unexpected Gmail draft receipt")
            record = {"account": account, "draft": ref, "subject": subject}
            atomic_write(receipt, json.dumps(record))
        if stamp() >= deadline:
            return "outside delivery window"
        record["attempted"] = True
        atomic_write(receipt, json.dumps(record))
        # Retrying the original draft lets Gmail enforce its one-send lifecycle.
        sent = gateway(["send", record["draft"], "--account", account])
        ref = sent.get("messageRef", "")
        if not verified_mail(sent, account, subject) or not ref.startswith("gmail:msg:"):
            raise RuntimeError("Unverified send receipt; reconcile this draft against Sent.")
        record.update(sent=True, sent_at=stamp().isoformat(), references=[ref])
        atomic_write(receipt, json.dumps(record))
        return "delivered"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["calendar", "prepare", "preview", "deliver", "pending", "stage"])
    parser.add_argument("--date", type=date.fromisoformat, help="Calendar and preview only")
    parser.add_argument("--wait", action="store_true", help="Wait briefly for the scheduled window")
    args = parser.parse_args()
    if args.date and args.action not in ("calendar", "preview"):
        parser.error("Only calendar and preview accept a date.")
    now = datetime.now(ET)
    day = args.date or now.date()
    markets = open_markets(day)
    if args.action == "calendar":
        print(", ".join(markets) or "both markets closed")
        return int(not markets)
    if not markets:
        print("Both markets closed")
        return 1 if args.action == "pending" else 0
    if args.action == "stage":
        if now >= times(day)[1]:
            parser.error("Stage a draft only before the scheduled send.")
        stage_draft(day, markets, json.loads((LOCAL / "delivery.json").read_text())["account"], orca)
        print("Owner-only draft staged")
        return 0
    cutoff, target, deadline = times(day)
    if args.action == "pending":
        receipt = STATE / day.isoformat() / "delivery.json"
        return int(receipt.exists() and json.loads(receipt.read_text()).get("sent", False))
    if args.action == "preview":
        print(body_at_delivery(day, markets), end="")
        return 0
    start = cutoff if args.action == "prepare" else target
    if now < start and args.wait and start - now <= timedelta(minutes=12):
        clock.sleep((start - now).total_seconds())
        now = datetime.now(ET)
    if now < start or (args.action == "prepare" and now >= deadline):
        print("Outside the premarket job window")
        return 0
    if args.action == "prepare":
        prepare(day, markets)
    else:
        account = json.loads((LOCAL / "delivery.json").read_text())["account"]
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", account):
            raise ValueError("Invalid owner mailbox")
        print(deliver(day, markets, account))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
