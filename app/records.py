# Validation rules for marks and enrollment records.
from __future__ import annotations

import csv
import io
import re
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from .db_models import CarryMark, Enrollment, SubjectSlot

DEFAULT_SLOT_MAX = Decimal("20")   # subject_slot has no row for the slot
DEFAULT_FINAL_MAX = Decimal("20")  # Default maximum
TWO_DP = Decimal("0.01")

INT_RULES = {"absences": (0, 999), "studyTime": (1, 4), "pastFailures": (0, 9), "activities": (0, 1)}
ENR_COLUMN = {"absences": "enrAbsences", "studyTime": "enrStudyTime",
              "pastFailures": "enrPastFailures", "activities": "enrActivities"}


class RecordError(ValueError):
    # A mark or field is not valid.
    pass


def slot_max_map(subject) -> dict[int, Decimal]:
    # Maximum score of each carry mark.
    cached = getattr(subject, "_emse_slot_max", None)
    if cached is None:
        rows = {s.cmSlot: Decimal(s.slotMax) for s in SubjectSlot.query.filter_by(subID=subject.subID)}
        cached = {k: rows.get(k, DEFAULT_SLOT_MAX) for k in range(1, subject.subNumSlots + 1)}
        subject._emse_slot_max = cached
    return cached


def slot_max(subject, slot: int) -> Decimal:
    # Maximum score of one carry mark.
    return slot_max_map(subject).get(slot, DEFAULT_SLOT_MAX)


def slot_maxes(subject) -> list[float]:
    # Slot maximums as a list.
    return [float(v) for v in slot_max_map(subject).values()]


def to_scale_20(mark, slot_max_value) -> Decimal:
    # Convert a carry mark to the 0-20 scale.
    return (Decimal(mark) / Decimal(slot_max_value) * 20).quantize(TWO_DP)


def final_max(subject) -> Decimal:
    # The subject's final mark maximum.
    return Decimal(subject.subFinalMax)


def final_to_scale_20(mark, max_value) -> Decimal:
    # Convert a final mark to 0-20, rounded down so the tier never changes.
    return (Decimal(mark) / Decimal(max_value) * 20).quantize(TWO_DP, rounding=ROUND_DOWN)


def parse_value(key: str, raw, subject=None, cm_caps: dict[int, Decimal] | None = None,
                final_cap: Decimal | None = None):
    # Clean one value: None if blank, RecordError if invalid.
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    m = re.fullmatch(r"cm([1-5])", key)
    # Marks: 0 up to the maximum, 2 decimals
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
    # Other fields: whole numbers within a range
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
    # Carry marks must be entered in order, with no gaps.
    filled = sorted(k for k, v in cms.items() if v is not None)
    for k in filled:
        if k > 1 and cms.get(k - 1) is None:
            raise RecordError(f"CM{k - 1} must be filled before CM{k}")


def current_cms(e: Enrollment) -> dict[int, Decimal]:
    # A student's carry marks by number.
    return {cm.cmSlot: cm.cmMark for cm in e.carry_marks}


def set_cms(e: Enrollment, new: dict[int, Decimal | None]) -> None:
    # Save the carry marks; None clears a mark.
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
    # Decimal to float; blank stays blank.
    return None if v is None else float(v)


def detect_delimiter(text: str) -> str:
    # Detect whether a CSV uses ',' or ';'.
    header = next((line for line in text.splitlines() if line.strip()), "")
    return ";" if header.count(";") > header.count(",") else ","


def parse_csv_text(text: str) -> tuple[list[str], list[list[str]]]:
    # Split CSV text into a header and rows.
    text = text.lstrip("﻿")
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=detect_delimiter(text))
            if any(c.strip() for c in r)]
    if not rows:
        return [], []
    return [h.strip() for h in rows[0]], rows[1:]


def norm_key(h: str) -> str:
    # Simplify a column name: lowercase letters and digits only.
    return re.sub(r"[^a-z0-9]", "", h.lower())


# enrollment status
STATUS_LABELS = {"O": "Ongoing", "W": "Withdrawn", "C": "Complete"}


def set_final_mark(e: Enrollment, value) -> None:
    # Set the final mark and keep the status in step.
    if value is not None and e.enrStatus == "W":
        raise RecordError("This student is marked withdrawn. Set them back to ongoing before entering a final mark.")
    e.enrFinalMark = value
    if value is not None:
        e.enrStatus = "C"
    elif e.enrStatus == "C":
        e.enrStatus = "O"


def set_withdrawn(e: Enrollment, withdrawn: bool) -> None:
    # Mark a student withdrawn, or undo it.
    if withdrawn:
        if e.enrFinalMark is not None:
            raise RecordError("This student already has a final mark. Clear it before marking them withdrawn.")
        e.enrStatus = "W"
    elif e.enrStatus == "W":
        e.enrStatus = "O"

