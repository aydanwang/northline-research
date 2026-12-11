"""Bounded, offline selection of filing references for verified teaching summaries."""

import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time


MODEL_ID = "apple-nl-sentence-en-r1-selector-v1"
MAX_SECONDS = 4.0
_TEACHING_IDS = frozenset({"P020", "P030", "P048"})
_FACT_ID = re.compile(r"F[1-9][0-9]?")
_MAX_FACTS = 16
_MAX_PER_TEACHING = 2
_TEXT_BYTES = 1024
_REQUEST_BYTES = 8192
_RESPONSE_BYTES = 512
_COMMAND = (
    "/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)(deny process-fork)",
    "/usr/bin/osascript", "-l", "JavaScript", str(Path(__file__).with_name("model") / "select.js"),
)


def _valid_text(value):
    # Check character count before allocating or traversing an oversized string.
    return (type(value) is str and 0 < len(value) <= _TEXT_BYTES and bool(value.strip())
            and all(char.isprintable() or char.isspace() for char in value)
            and len(value.encode("utf-8")) <= _TEXT_BYTES)


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate output key.")
        result[key] = value
    return result


def _selection(raw, teachings, facts):
    if len(raw) > _RESPONSE_BYTES:
        return None
    selected = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys)
    if type(selected) is not dict or not selected.keys() <= teachings.keys():
        return None
    for ids in selected.values():
        if type(ids) is not list or not 1 <= len(ids) <= _MAX_PER_TEACHING:
            return None
        if not all(type(key) is str and key in facts for key in ids) or len(set(ids)) != len(ids):
            return None
    return selected


def _remaining(deadline):
    return max(0.0, deadline - time.monotonic())


def _infer(payload, deadline):
    # One local socket pair carries stdin/stdout. Limit the read itself, including
    # when the helper emits too much output or never closes its end of the stream.
    parent, child = socket.socketpair()
    with parent, child:
        process = subprocess.Popen(
            _COMMAND, stdin=child, stdout=child, stderr=subprocess.DEVNULL,
            cwd="/", env={"PATH": "/usr/bin:/bin"},
        )
        child.close()
        try:
            parent.settimeout(_remaining(deadline))
            parent.sendall(payload)
            parent.shutdown(socket.SHUT_WR)
            response = bytearray()
            while len(response) <= _RESPONSE_BYTES:
                parent.settimeout(_remaining(deadline))
                chunk = parent.recv(_RESPONSE_BYTES + 1 - len(response))
                if not chunk:
                    if process.wait(timeout=_remaining(deadline)) == 0:
                        return response
                    break
                response.extend(chunk)
        finally:
            if process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=_remaining(deadline))
                except subprocess.TimeoutExpired:
                    # Reap the killed helper without extending the caller's deadline.
                    threading.Thread(target=process.wait, daemon=True).start()
    return None


def select_evidence(teachings: dict[str, str], facts: dict[str, str]) -> dict[str, list[str]] | None:
    """Return only supplied IDs, {} on abstention, or None if the call fails."""
    deadline = time.monotonic() + MAX_SECONDS
    if (type(teachings) is not dict or len(teachings) > len(_TEACHING_IDS)
            or type(facts) is not dict or len(facts) > _MAX_FACTS):
        return None
    teachings, facts = teachings.copy(), facts.copy()
    try:
        if not all(type(key) is str and key in _TEACHING_IDS and _valid_text(text)
                   for key, text in teachings.items()):
            return None
        if not all(type(key) is str and _FACT_ID.fullmatch(key) and _valid_text(text)
                   for key, text in facts.items()):
            return None
        payload = json.dumps({"teachings": teachings, "facts": facts, "limit": _MAX_PER_TEACHING},
                             ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > _REQUEST_BYTES:
            return None
        if not teachings or not facts:
            return {}
        if sys.platform != "darwin":
            return None
        raw = _infer(payload, deadline)
        if raw is None:
            return None
        selection = _selection(raw, teachings, facts)
        return selection if time.monotonic() <= deadline else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
