# Process log shown under "Show more"; must never contain personal data.
from __future__ import annotations

import json
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from flask import current_app

KEY_RE = re.compile(r"run-[0-9a-f]{32}|tune-[0-9]{1,10}")   # Safe characters only
KEEP_DAYS = 7


def silent(text=None, pct=None, bad=False) -> None:
    # A note function that records nothing.
    pass


def _file(key: str) -> Path:
    # Path of a log file.
    return Path(current_app.config["STEP_LOG_DIR"]) / f"{key}.jsonl"


def open_log(key, fresh: bool = True):
    # Return a function that writes log lines.
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        return silent
    path = _file(key)
    if fresh:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Delete logs older than a week
            for old in path.parent.glob("*.jsonl"):
                if old.stat().st_mtime < time.time() - KEEP_DAYS * 86400:
                    old.unlink(missing_ok=True)
            path.write_bytes(b"")
        except OSError:
            return silent

    def note(text=None, pct=None, bad=False) -> None:
        # Write one line to the log.
        line = {"t": datetime.now().strftime("%H:%M:%S"), "text": text, "pct": pct, "bad": bad}
        try:
            with open(path, "ab") as f:
                f.write(json.dumps(line).encode() + b"\n")
        except OSError:
            pass
    return note


@contextmanager
def logging(key, expected=(ValueError,)):
    # Open a log for one request and record any failure.
    note = open_log(key)
    try:
        yield note
    except Exception as err:
        note(f"Stopped: {err}" if isinstance(err, expected) else "Stopped by an unexpected error.", bad=True)
        raise


def read(key: str, after: int = 0) -> list[dict] | None:
    # Read the log lines after a given number.
    if not KEY_RE.fullmatch(key):
        return None
    try:
        raw = _file(key).read_bytes()
    except OSError:
        return None
    return [json.loads(x) for x in raw.split(b"\n")[:-1][after:]]   # a half-written last line waits
