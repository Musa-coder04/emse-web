# Final mark maximum per subject — design

Status: approach approved (A); design awaiting approval.

## Intent
Lecturers should enter the final mark on the scale their subject really uses
(for example out of 100), not convert it to 0–20 by hand. The tiers do not
change: below 50% At Risk, 50% to below 75% Monitor, 75% and above On Track.
On the old 0–20 scale these are exactly the current cut-offs (below 10,
below 15, 15 and above), so the model, its scores and the cited 0–20 scheme
stay valid.

Goals: any final mark maximum per subject; marks stored as typed; same tiers.
Non-goals: changing the tier cut-offs; changing how the model is trained.
Anti-goals: any mark landing in a different tier than its percentage says;
existing subjects, marks, datasets or models changing.

## Approaches (A was picked)
- **A. Store marks as typed, keep training data on 0–20.** Like carry marks.
  Existing datasets, the UCI files and trained models are untouched.
- B. Store everything as a percentage. One scale, but every dataset and the
  UCI loader must be converted, and the typed mark is lost.
- C. Convert to 0–20 on entry. Smallest, but the real mark is never stored.

## The rule
- `subject.subFinalMax`: the final mark maximum. More than 0, up to 999.99.
  New subjects default to **100**. Existing subjects get **20**, so nothing
  already entered changes meaning.
- It is **locked once any enrollment of the subject has a final mark**, the
  same rule as a carry-mark slot maximum (a new maximum would reinterpret
  old marks).
- `enrollment.enrFinalMark` stores the mark as typed: 0 to subFinalMax,
  at most 2 decimals.
- **Tier = percentage of the maximum**: mark / max below 0.5 is At Risk,
  below 0.75 Monitor, otherwise On Track. Worked out from the typed mark,
  never from a rounded value.
- **Training data stays on 0–20.** Harvest and the admin's training CSV
  upload convert the final mark to 0–20 by **rounding down** to 2 decimals.
  10 and 15 are exact 2-decimal values, so rounding down can never move a
  mark into a higher tier, and it cannot move one into a lower tier either
  (a true value of at least 15 rounds down to at least 15.00).
  Example: 74.99 / 100 → 14.998 → 14.99 (Monitor), not 15.00 (On Track).

## Where it shows up
- **Model Configuration → Carry-mark slots card:** a "Final mark" row under
  the slots, with its maximum, saved by the same Save maximums button and
  showing "locked" once a final mark exists.
- **Subject create/edit (admin):** optional final mark maximum, default 100.
- **Lecturer mark form and marks CSV upload:** "Final mark (0–{max})", checked
  against the subject's maximum.
- **Admin training CSV upload:** a "Final mark is out of" field next to the
  carry-mark maximums, defaulting to the subject's maximum (the UCI files
  need 20). Option "save as the subject's maximum" covers it too, like the
  carry-mark maximums (skipped and reported if the maximum is already locked).
  Rows whose final mark is above the stated maximum are listed in the
  upload preview with the reason and left out, as rows with a carry mark
  above its maximum are today.
- **Uploading a dataset does not lock the maximum.** Training data is saved
  on 0–20, so a later change to the subject's maximum cannot reinterpret it.
  Only lecturers' final marks lock it, which keeps it in step with the
  carry-mark maximums (locked only by carry marks lecturers enter).
- Student and lecturer pages already describe tiers as percentages
  (student page TARGET_PCT 50/75); only labels that say "0–20" change.

## Database (migration for the live database, schema.sql for new ones)
- `subject`: add `subFinalMax DECIMAL(5,2) NOT NULL DEFAULT 100.00` with
  CHECK 0 < max ≤ 999.99; the migration sets existing subjects to 20.
- `enrollment.enrFinalMark`: widened from DECIMAL(4,2) to DECIMAL(5,2), so
  marks up to 999.99 fit. CHECK `ck_enr_final` (0–20) is
  replaced by CHECK ≥ 0 plus triggers that reject a mark above the
  subject's maximum (as `trg_carry_mark_max_*` does for carry marks).
- A trigger locks `subFinalMax` once a final mark exists for the subject.
- `dataset_record.recFinalMark` is unchanged (0–20).

## Tests that pin it
- 74.99/100 is Monitor and harvests as 14.99; 75/100 is On Track and
  harvests as 15.00; 49.99/100 is At Risk; 50/150 is At Risk (33%).
- A mark above the maximum is refused (app message and DB trigger).
- The maximum cannot change once a final mark exists; it can before.
- Existing subjects keep 20 after the migration and their marks keep their tiers.
- A training CSV with final marks out of 100 and "Final mark is out of 100"
  stores 0–20 values with the same tiers.

## Left to the builder
Exact wording of labels and error messages (following the carry-mark ones),
and where the subject form field sits.
