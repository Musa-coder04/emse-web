"""Validation and update rules for enrollment records, shared by the edit
form, the Carry Marks grid and the lecturer CSV upload. Mirrors the checks
the pages run in the browser, so the server never trusts the client."""
from __future__ import annotations

import csv
import io
import re
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from .db_models import CarryMark, Enrollment, SubjectSlot

DEFAULT_SLOT_MAX = Decimal("20")   # subject_slot has no row for the slot
DEFAULT_FINAL_MAX = Decimal("20")  # the training scale; also used when no subject is known
TWO_DP = Decimal("0.01")

INT_RULES = {"absences": (0, 999), "studyTime": (1, 4), "pastFailures": (0, 9), "engagement": (0, 1)}
ENR_COLUMN = {"absences": "enrAbsences", "studyTime": "enrStudyTime",
              "pastFailures": "enrPastFailures", "engagement": "enrEngagement"}


class RecordError(ValueError):
    pass


def slot_max_map(subject) -> dict[int, Decimal]:
    """{slot: max} for every slot of the subject (subject_slot row, else 20).
    Cached on the subject instance for the rest of the request."""
    cached = getattr(subject, "_emse_slot_max", None)
    if cached is None:
        rows = {s.cmSlot: Decimal(s.slotMax) for s in SubjectSlot.query.filter_by(subID=subject.subID)}
        cached = {k: rows.get(k, DEFAULT_SLOT_MAX) for k in range(1, subject.subNumSlots + 1)}
        subject._emse_slot_max = cached
    return cached


def slot_max(subject, slot: int) -> Decimal:
    return slot_max_map(subject).get(slot, DEFAULT_SLOT_MAX)


def slot_maxes(subject) -> list[float]:
    """JSON-friendly list, one per slot (20, 50, 12.5 ...)."""
    return [float(v) for v in slot_max_map(subject).values()]


def to_scale_20(mark, slot_max_value) -> Decimal:
    """Raw carry mark -> 0-20 scale used by the model and by dataset_record."""
    return (Decimal(mark) / Decimal(slot_max_value) * 20).quantize(TWO_DP)


def final_max(subject) -> Decimal:
    """The subject's final mark maximum (subject.subFinalMax)."""
    return Decimal(subject.subFinalMax)


def final_to_scale_20(mark, max_value) -> Decimal:
    """Final mark -> 0-20 for training data, rounded DOWN to 2 decimals.
    10 and 15 (the tier cut-offs) are exact 2-decimal values, so rounding down
    never changes the tier: 74.99/100 -> 14.99 (Monitor), never 15.00."""
    return (Decimal(mark) / Decimal(max_value) * 20).quantize(TWO_DP, rounding=ROUND_DOWN)


def parse_value(key: str, raw, subject=None, cm_caps: dict[int, Decimal] | None = None,
                final_cap: Decimal | None = None):
    """Return the cleaned value, None for blank, or raise RecordError.
    cmN is checked against cm_caps[N] if given (training CSV upload, where the
    admin states each slot's maximum), else the subject's slot maximum, else 20.
    finalMark is checked against final_cap if given (training CSV upload), else
    the subject's final mark maximum, else 20."""
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    m = re.fullmatch(r"cm([1-5])", key)
    if m or key == "finalMark":
        if not m:
            cap = final_cap if final_cap is not None else (
                final_max(subject) if subject is not None else DEFAULT_FINAL_MAX)
        elif cm_caps is not None:
            cap = cm_caps[int(m.group(1))]
        elif subject is not None:
            cap = slot_max(subject, int(m.group(1)))
        else:
            cap = DEFAULT_SLOT_MAX
        cap = int(cap) if cap == cap.to_integral_value() else cap  # message says "50", not "50.00"
        try:
            d = Decimal(str(raw).strip())
        except InvalidOperation:
            raise RecordError(f"{key} must be a number")
        if not d.is_finite() or d < 0 or d > cap or d != d.quantize(Decimal("0.01")):
            raise RecordError(f"{key} must be a number from 0 to {cap} (max 2 decimals)")
        return d
    if key in INT_RULES:
        lo, hi = INT_RULES[key]
        try:
            v = Decimal(str(raw).strip())
        except InvalidOperation:
            raise RecordError(f"{key} must be a whole number")
        if v != v.to_integral_value() or not lo <= v <= hi:
            raise RecordError(f"{key} must be a whole number from {lo} to {hi}")
        return int(v)
    raise RecordError(f"unknown field {key}")


def check_cm_order(cms: dict[int, object]) -> None:
    """CM1..CMk must be filled with no gaps (CM1 is required before the rest)."""
    filled = sorted(k for k, v in cms.items() if v is not None)
    for k in filled:
        if k > 1 and cms.get(k - 1) is None:
            raise RecordError(f"CM{k - 1} must be filled before CM{k}")


def current_cms(e: Enrollment) -> dict[int, Decimal]:
    return {cm.cmSlot: cm.cmMark for cm in e.carry_marks}


def set_cms(e: Enrollment, new: dict[int, Decimal | None]) -> None:
    """Apply slot -> value (None clears). Caller has validated order."""
    for slot, value in new.items():
        existing = next((cm for cm in e.carry_marks if cm.cmSlot == slot), None)
        if value is None:
            if existing is not None:
                e.carry_marks.remove(existing)
        elif existing is not None:
            existing.cmMark = value
        else:
            e.carry_marks.append(CarryMark(userID=e.userID, offerID=e.offerID, cmSlot=slot, cmMark=value))


def num(v):
    return None if v is None else float(v)


def detect_delimiter(text: str) -> str:
    """',' or ';', whichever appears more in the header line. Excel saves CSV with
    ';' when Windows' list separator is ';'. Same rule as parseCSV in app.js."""
    header = next((line for line in text.splitlines() if line.strip()), "")
    return ";" if header.count(";") > header.count(",") else ","


def parse_csv_text(text: str) -> tuple[list[str], list[list[str]]]:
    text = text.lstrip("﻿")
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=detect_delimiter(text))
            if any(c.strip() for c in r)]
    if not rows:
        return [], []
    return [h.strip() for h in rows[0]], rows[1:]


def norm_key(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", h.lower())


# ---------------------------------------------------------------- enrollment status
STATUS_LABELS = {"O": "Ongoing", "W": "Withdrawn", "C": "Complete"}


def set_final_mark(e: Enrollment, value) -> None:
    """The only way to change a final mark: keeps enrStatus in step (ck_enr_status).
    A mark makes the enrollment complete; clearing it makes it ongoing again."""
    if value is not None and e.enrStatus == "W":
        raise RecordError("This student is marked withdrawn. Set them back to ongoing before entering a final mark.")
    e.enrFinalMark = value
    if value is not None:
        e.enrStatus = "C"
    elif e.enrStatus == "C":
        e.enrStatus = "O"


def set_withdrawn(e: Enrollment, withdrawn: bool) -> None:
    if withdrawn:
        if e.enrFinalMark is not None:
            raise RecordError("This student already has a final mark. Clear it before marking them withdrawn.")
        e.enrStatus = "W"
    elif e.enrStatus == "W":
        e.enrStatus = "O"

