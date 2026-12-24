# Final Mark Maximum Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each subject has a final mark maximum set by the admin; final marks are stored as typed and converted to 0–20 (rounded down) only for training data.

**Architecture:** Mirror the carry-mark slot maximum: a `subject.subFinalMax` column, checked by `records.parse_value`, enforced by MySQL triggers, locked once a lecturer has entered a final mark. Training data (`dataset_record`) stays on 0–20.

**Tech Stack:** Flask, Flask-SQLAlchemy, MySQL 8.4 (triggers), pytest on `emse_test`.

**Spec:** docs/superpowers/specs/2026-12-24-final-mark-max-design.md

## Global Constraints
- Final mark maximum: above 0, at most 999.99, 2 decimals. New subjects default 100. Existing subjects (migration) and the demo seed: 20.
- `enrollment.enrFinalMark` DECIMAL(5,2), 0 to the subject's maximum, 2 decimals.
- Conversion to 0–20: `mark / max * 20`, quantized to 0.01 with ROUND_DOWN. Carry marks keep their current rounding.
- Locked once any enrollment of the subject has a final mark. Dataset uploads never lock it.
- Messages follow the carry-mark ones: `finalMark must be a number from 0 to {max} (max 2 decimals)`; `The final mark maximum is locked because final marks have been entered.`; upload field label `Final mark in this file is out of`.
- Never stage HOW-TO-USE.txt or files you did not change; commit with explicit paths, one-line messages, no Co-Authored-By.

## Review Focus
1. 74.99/100 must train as 14.99 (Monitor), never 15.00.
2. A subject whose maximum is 20 after migration keeps every existing mark valid and in the same tier.
3. Changing the maximum after a final mark exists is refused by both the app (409) and the DB trigger.
4. A training CSV out of 100 uploaded with the default (subject's maximum) is correct; one out of 20 needs the field set to 20, and marks above it are listed as rejected rows.
5. Lecturer form and CSV accept marks up to the subject's maximum, not 20.

---

### Task 1: Rules and database
**Files:** Modify `app/records.py`, `app/db_models.py`, `database/schema.sql`; Create `database/migrations/2026-12-24-final-mark-max.sql`, `tests/test_final_max.py`.

**Interfaces — Produces:**
- `records.final_max(subject) -> Decimal` (subject.subFinalMax).
- `records.final_to_scale_20(mark, max_value) -> Decimal` (ROUND_DOWN to 0.01).
- `records.parse_value(key, raw, subject=None, cm_caps=None, final_cap=None)`: finalMark capped by `final_cap`, else `final_max(subject)`, else 20.
- `Subject.subFinalMax` (Numeric(5,2), default 100).

- [ ] Write failing tests: `test_final_to_scale_20_rounds_down` (74.99/100 → 14.99; 75/100 → 15.00; 49.99/100 → 9.99; 50/150 → 6.66; 20/20 → 20.00), `test_tier_matches_percentage` (for those marks, `mark_to_tier(final_to_scale_20(m, mx))` equals the percentage tier), `test_parse_final_uses_subject_max` (150 accepted for max 200, 201 rejected with the message), `test_db_rejects_final_above_max` and `test_db_locks_final_max_after_marks` (raw SQL against `emse_test` raises).
- [ ] Run: `.venv/Scripts/python.exe -m pytest -q tests/test_final_max.py` — Expected: FAIL.
- [ ] Implement the helpers, the model column, schema (column + CHECK, widened enrFinalMark, `ck_enr_final` → `>= 0`, triggers `trg_enrollment_final_max_bi/bu`, `trg_subject_final_max_bu`), and the migration (existing subjects set to 20).
- [ ] Run the tests — Expected: PASS. Commit "Add final mark maximum rules and schema".

### Task 2: Server endpoints
**Files:** Modify `app/services.py` (harvest), `app/routes/admin.py`, `app/routes/lecturer.py`, `app/demo.py`; Test `tests/test_final_max.py`.

**Interfaces — Consumes:** Task 1 helpers. **Produces:** JSON fields `finalMax` (subject JSON, offering payload, slots payload `{finalMax, finalLocked, finalMarks}`); request fields `finalMax` (create/edit subject, `PUT /slots`, dataset upload) and `saveAsSubjectMax` covering it.

- [ ] Write failing tests: harvest of 74.99/100 stores recFinalMark 14.99; upload with `finalMax: 100` stores 75 → 15.00 and rejects a row with 120 (reason listed); upload default uses the subject's maximum; `saveAsSubjectMax` writes finalMax and is skipped when locked; `PUT /slots` with a new finalMax → 200 before marks, 409 after; create subject without finalMax → 100; lecturer PATCH accepts 150 when max is 200 and rejects 201.
- [ ] Run — Expected: FAIL. Implement. Demo seed subjects use finalMax 20. Run the full suite — Expected: PASS. Commit "Use final mark maximum in harvest, uploads and edits".

### Task 3: Pages
**Files:** Modify `app/templates/admin/dashboard.html`, `app/templates/lecturer/dashboard.html`.
- [ ] Model Configuration slots card: a "Final mark" row (max input, entered count, locked) saved by Save maximums. Subject form: optional final mark maximum (default 100). Upload modal: "Final mark in this file is out of" (defaults to the subject's maximum), included in "Also save these" and the note text. Lecturer record form: label and max from `finalMax`; validation message uses it.
- [ ] Browser-check on `emse_test` (seed-demo): row shows 20/locked for demo subjects; new subject shows 100; lecturer form accepts up to the maximum. Commit "Show final mark maximum on admin and lecturer pages".

### Task 4: Documentation
**Files:** Modify `README.md`.
- [ ] Add a "Mark scales" section: carry marks and final marks are entered on their own maximums, stored as typed, converted to 0–20 for training (final mark rounded down so its tier never changes), tiers from the percentage (<50%, <75%, ≥75%). Commit "Document mark scales in README".
- [ ] Live database: ask Musa before backing up and running the migration.
