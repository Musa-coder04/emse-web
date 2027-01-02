# Settings the admin can change, kept in the system_setting table.
from __future__ import annotations

import os
import platform
import re
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from flask import current_app

from .db_models import SystemSetting, db
from .services import audit

BACKUP_KEY, DEFAULT_BACKUP_HOUR = "backupHour", 2
WORKERS_KEY, AUTO, AUTO_MAX = "hashWorkers", "auto", 4   # Automatic leaves some cores free on bigger computers
HIDE_KEY = "hideDisabled"


# reading and saving
def get(key: str) -> str | None:
    # The saved value, or None.
    row = db.session.get(SystemSetting, key)
    return None if row is None else row.setValue


def save(key: str, value: str, user, old: str) -> None:
    # Save a value and log the change; the caller commits.
    row = db.session.get(SystemSetting, key)
    if row is None:
        db.session.add(SystemSetting(setKey=key, setValue=value, userID=user.userID))
    else:
        row.setValue, row.userID = value, user.userID
    audit(user.userID, "SETTING_CHANGE", "system_setting", key, {"old": old, "new": value})


# daily backup
def backup_hour() -> int:
    # The hour of the daily backup; backup-emse.ps1 reads the same value.
    raw = get(BACKUP_KEY) or ""
    return int(raw) if re.fullmatch(r"1?\d|2[0-3]", raw) else DEFAULT_BACKUP_HOUR


def last_backup(folder: Path) -> datetime | None:
    # When the newest finished backup was made.
    names = [p for p in Path(folder).glob("*") if re.fullmatch(r"\d{8}-\d{6}", p.name)]
    for p in sorted(names, key=lambda p: p.name, reverse=True):
        try:
            # mysqldump writes this line only when it finishes
            with open(p / "emse.sql", "rb") as f:
                f.seek(max(0, f.seek(0, os.SEEK_END) - 200))
                if b"-- Dump completed" in f.read():
                    return datetime.strptime(p.name, "%Y%m%d-%H%M%S")
        except (OSError, ValueError):
            continue
    return None


# password hashing
def usable_cores() -> int:
    # Processor cores the operating system lets this app use.
    count = getattr(os, "process_cpu_count", os.cpu_count)   # process_cpu_count needs Python 3.13
    return count() or 1


def worker_choice() -> str:
    # "auto", or a number this computer can handle.
    raw = get(WORKERS_KEY) or ""
    return str(min(int(raw), usable_cores())) if re.fullmatch(r"[1-9]\d{0,3}", raw) else AUTO


def hash_workers() -> int:
    # How many passwords to secure at once.
    choice = worker_choice()
    return min(AUTO_MAX, usable_cores()) if choice == AUTO else int(choice)


# accounts
def hide_disabled() -> bool:
    # Leave disabled accounts out of Users & Roles?
    return get(HIDE_KEY) == "1"


# the System Settings page
def versions() -> dict[str, str]:
    # Versions of the installed software.
    out = {"python": platform.python_version()}
    for name in ("xgboost", "scikit-learn"):
        try:
            out[name] = version(name)
        except PackageNotFoundError:
            out[name] = "not installed"
    return out


def read_all() -> dict:
    # Everything the page shows.
    last = last_backup(current_app.config["BACKUP_DIR"])
    return {"backupHour": backup_hour(), "lastBackup": last.isoformat() if last else None,
            "workers": {"choice": worker_choice(), "max": usable_cores(), "auto": min(AUTO_MAX, usable_cores())},
            "hideDisabled": hide_disabled(), "versions": versions()}


def change(data, user) -> None:
    # Check every new value first, then save those that differ.
    if not isinstance(data, dict) or not data:
        raise ValueError("No setting to change.")
    new = {}
    for key, v in data.items():
        number = isinstance(v, int) and not isinstance(v, bool)
        if key == BACKUP_KEY:
            if not number or not 0 <= v <= 23:
                raise ValueError("Backup time must be a whole hour from 0 to 23.")
            new[key] = (str(backup_hour()), str(v))
        elif key == WORKERS_KEY:
            if v != AUTO and not (number and 1 <= v <= usable_cores()):
                raise ValueError(f"Workers must be Automatic or a number from 1 to {usable_cores()}.")
            new[key] = (worker_choice(), str(v))
        elif key == HIDE_KEY:
            if not isinstance(v, bool):
                raise ValueError("Hide disabled accounts must be on or off.")
            new[key] = (str(int(hide_disabled())), str(int(v)))
        else:
            raise ValueError(f"Unknown setting {key!r}.")
    for key, (old, value) in new.items():
        if old != value:
            save(key, value, user, old)
    db.session.commit()
