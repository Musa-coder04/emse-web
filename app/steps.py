"""Process log of a slow job, shown live under "Show more" on the admin pages.

Every line is written when that step really happens. A log is one small file
(one JSON object per line), not memory or the database, because Auto-tune runs in
its own process and a running request's database changes are invisible until it
commits. Never write names, emails, ID numbers or passwords here: counts only.
"""
from __future__ import annotations

import json
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from flask import current_app

KEY_RE = re.compile(r"run-[0-9a-f]{32}|tune-[0-9]{1,10}")   # also keeps file paths out of the key
KEEP_DAYS = 7


def silent(text=None, pct=None, bad=False) -> None:
    """A note function that records nothing."""


def _file(key: str) -> Path:
    return Path(current_app.config["STEP_LOG_DIR"]) / f"{key}.jsonl"


def open_log(key, fresh: bool = True):
    """note(text, pct=None, bad=False) that appends to the log `key`; a missing or malformed
    key records nothing. fresh=True starts an empty log. A log that cannot be written is
    skipped: it must never break the job."""
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        return silent
    path = _file(key)
    if fresh:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            for old in path.parent.glob("*.jsonl"):
                if old.stat().st_mtime < time.time() - KEEP_DAYS * 86400:
                    old.unlink(missing_ok=True)
            path.write_bytes(b"")
        except OSError:
            return silent

    def note(text=None, pct=None, bad=False) -> None:
        line = {"t": datetime.now().strftime("%H:%M:%S"), "text": text, "pct": pct, "bad": bad}
        try:
            with open(path, "ab") as f:
                f.write(json.dumps(line).encode() + b"\n")
        except OSError:
            pass
    return note


@contextmanager
def logging(key, expected=(ValueError,)):
    """Log for one request. If the job fails, the last line says so; only messages of
    `expected` errors are shown, because others (database errors) can contain personal data."""
    note = open_log(key)
    try:
        yield note
    except Exception as err:
        note(f"Stopped: {err}" if isinstance(err, expected) else "Stopped by an unexpected error.", bad=True)
        raise


def read(key: str, after: int = 0) -> list[dict] | None:
    """Complete lines from number `after` on; None if there is no such log."""
    if not KEY_RE.fullmatch(key):
        return None
    try:
        raw = _file(key).read_bytes()
    except OSError:
        return None
    return [json.loads(x) for x in raw.split(b"\n")[:-1][after:]]   # a half-written last line waits
