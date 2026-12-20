# Auto-tune on the Model Configuration page — design

Date: 2026-12-20. Status: draft for Musa's approval.

## Why

Admins are not ML experts. They need to improve a subject's prediction accuracy
from inside the app, with one click, without anyone editing code. The project
also needs to show that both models were tuned fairly, not left on hand-picked
settings.

Offline experiments (nested CV, 2026-12-18/20, Portuguese and math samples) showed:

- Masked training is what makes early (CM1) prediction work. The current Random
  Forest baseline (complete rows only) collapses at CM1, so the comparison on the
  page is unfair today.
- Tuning gains 6–8 macro-F1 points at CM1 on Portuguese, mostly from class
  balancing. Tuned XGBoost and tuned Random Forest are statistically tied.
- No single setting combination wins everywhere, so a search beats fixed values.

## Goals

- One **Auto-tune** button per subject that finds the best settings for XGBoost and,
  separately, for Random Forest, and shows the scores before anything goes live.
- Optional manual control, hidden by default, for admins with ML basics.
- The admin decides whether the new model replaces the active one.
- Random Forest gets the same masked training, so the comparison is fair.

## Non-goals

- Choosing which algorithm serves predictions. XGBoost keeps serving; Random
  Forest stays an evaluation baseline.
- Tuning every hyperparameter. Only the settings shown on the page are tuned.
- A general job queue. One tuning run at a time is enough.

## Anti-goals (would count as failure even if it works)

- A tuned model goes live without the admin seeing its scores and clicking Apply.
- The screen shows one set of values but applies another.
- A long or hung tuning run slows down or takes down the site lecturers and
  students use.
- Retrain silently undoes a tuned model.

## Approaches considered (background job)

| | Approach | Trade-off |
|---|---|---|
| A | Thread inside the waitress process | Least code, but CPU-heavy work shares the web process; a hang needs a site restart. |
| **B** | **Separate Python process per run (chosen)** | A little more code to launch and track it; the site stays responsive and a crash or hang only kills that run. |
| C | Celery/RQ + Redis | Overkill for one admin and one run at a time; Redis is awkward on Windows. |

Musa picked **B**.

## What the admin sees

All of it lives inside the existing **Active Model** card on the Model
Configuration page, below its current content.

```
┌ Active Model ─────────────────────────────── [Retrain] [Auto-tune] ┐
│ XGBoost  v4 · Active                                               │
│ ▸ Tuning values                                                    │
└────────────────────────────────────────────────────────────────────┘
   opened:
│ ▾ Tuning values                                                    │
│   XGBoost                                                          │
│     Class balancing [On/Off]   Learning rate [0.03   ]             │
│                                 0.001 – 1                          │
│     Tree depth [2   ]          Min child weight [3   ]             │
│                 1 – 10                           1 – 20            │
│   Random Forest                                                    │
│     Class balancing [On/Off]   Min samples per leaf [2   ]         │
│                                 1 – 20                             │
│     Tree depth [8   ]  (blank = no limit)                          │
│                 1 – 30                                             │
│   [Learn More]                           [Train with these values] │
│ ████████████████████░░░░░░░░░░░░░ Trying 9 of 24…   (Auto-tune only) │
```

### States and transitions

1. **Idle.** "Tuning values" is collapsed. Opened, the fields show the active
   model's settings (or the new-subject defaults if no model exists yet).
2. **Auto-tune running.** Clicking Auto-tune opens "Tuning values" if closed,
   disables the fields and both buttons, and shows a progress bar at the bottom
   of the card ("Trying 9 of 24…"). The admin can leave and come back; the bar
   resumes from the server's state.
3. **Results.** When the run finishes:
   - the fields update to the winning settings for each model;
   - the progress bar fades out and the score rows slide in one at a time
     (whole animation under ~1 s; no animation when the system asks for
     reduced motion);
   - the bottom-right button cross-fades from **Train with these values** to
     **Apply Model**, and stays disabled for the length of the fade so a
     double-click cannot apply by accident.
4. **Manual train.** **Train with these values** trains one combination with the
   values in the fields. No progress bar: the button shows "Training…" for the
   few seconds it takes. Then the scores appear and the button becomes
   **Apply Model**, exactly as in state 3.
5. **Apply Model.** Activates the candidate model that was trained and scored (no
   second training). "Tuning values" collapses back to state 1 and the card shows
   the new active version.
6. **Editing a value while results are shown.**
   - After an **Auto-tune** result, the first change raises a confirm dialog:
     *"Auto-tune picked these values. Changing one discards its results. Change
     anyway?"* with **Cancel** (default, highlighted) and **I'm sure**. Cancel puts
     the field back. I'm sure collapses the scores, turns the button back into
     **Train with these values**, and no further confirmations are shown for the
     other fields.
   - After a **manual** result, a change collapses the scores and turns the button
     back without a dialog (retraining costs seconds).
7. **Failure.** The progress bar is replaced by the error and a "Try again" link.
   An interrupted run (app restarted mid-run) shows "Auto-tune was interrupted".

### Score panel

Rows per checkpoint (CM1…CMk), metrics accuracy and macro F1, columns:
Current XGBoost · New XGBoost · Current RF · New RF. Macro F1 is the primary
metric and is listed first. If the current model was trained on a different set
of datasets than the candidate, a note under the table says so ("Current model
was trained on earlier data; scores are not directly comparable").
Coursework-only subjects (`subAssessType = 'C'`) show XGBoost columns only, and no
score for the last checkpoint (same rule as today).

### Learn More popup

Short, plain text per setting (what it does, which way to move it, its range):

- **Class balancing** — gives the smaller tiers (usually At Risk and On Track)
  more weight so the model does not just predict Monitor. Usually On.
- **Learning rate** (XGBoost, 0.001–1) — how big each correction step is.
  Lower learns more carefully and is steadier on small data, but needs more trees.
- **Tree depth** (1–10 XGBoost, 1–30 or no limit RF) — how many questions each
  tree may ask. Deeper fits more detail but can memorise noise.
- **Min child weight** (XGBoost, 1–20) / **Min samples per leaf** (RF, 1–20) —
  the smallest group a tree may single out. Higher is more cautious.

Ends with: "Change a value, click Train with these values, and compare the
scores before applying."

### Field input

Number boxes with suggestions (the values the search tries, via a datalist), so
the admin can pick or type. The allowed range is shown in small text under each
field. Out-of-range or non-numeric input is rejected client-side and server-side
with a short message. Class balancing is an On/Off toggle.

## Rules

- **Pending results stay** until the admin applies them, starts another
  Auto-tune or manual train, clicks Retrain, or the subject's datasets change
  (upload, harvest, retire, restore, delete). On a dataset change the card says
  "Results discarded: the datasets changed."
- **Retrain** trains with the active model's settings (not code defaults) and
  discards pending results.
- **One Auto-tune at a time, app-wide.** Starting a second one returns
  "Auto-tune is already running for POR101. Try again when it finishes."
  Manual train is refused for the subject that is being tuned.
- **Too little data:** Auto-tune is disabled, with the reason shown, when any tier
  has fewer than 5 rows in the training part (5-fold check). Manual train and
  Retrain keep today's rule (≥ 2 rows per tier).
- **Coursework-only subjects** tune XGBoost only.
- **Audit log:** `AUTO_TUNE_START`, `AUTO_TUNE_DONE` / `AUTO_TUNE_FAILED`,
  `TRAIN_MANUAL`, `APPLY_MODEL` (with job ID, versions, settings), like
  `TRAIN_MODEL` today.

## How it works

### Training and evaluation (shared by Retrain, manual train and Auto-tune)

- Same stratified 80/20 split on the tier label as today (seed 42), split first.
- **Both models** train on the masked augmentation of the training part and are
  scored at every checkpoint on the test part. The complete-case Random Forest
  baseline is retired; its rows now carry per-checkpoint metrics like XGBoost.
- `train()` in `ml/train_subject.py` takes explicit settings for each model
  instead of the module constants.

### Auto-tune search

- Search space = the settings on the page only. Every other parameter is fixed:
  XGBoost `n_estimators=300, subsample=0.9, colsample_bytree=0.9, reg_lambda=1,
  n_jobs=1`; Random Forest `n_estimators=300, max_features=0.5`.
- Candidates: the active model's settings plus random combinations from the
  suggestion values (sampling seed fixed, so a rerun on the same data gives the
  same result). How many per model is set app-wide by the **Auto-tune search**
  level (below); the level is read when a run starts.
- Each candidate is scored by 5-fold stratified CV **on the training part only**,
  masking each training fold. Objective: macro F1 averaged over checkpoints
  (coursework-only: excluding the last checkpoint).
- XGBoost and Random Forest are searched independently. The best of each is
  refit on the whole training part and scored on the test part; those are the
  "New" scores shown.
- Progress = candidates finished / total (both models).
- Expected run time on the laptop: roughly 4 / 11 / 22 minutes per subject for
  Quick / Standard / Thorough (from the experiment's timings; measured times
  replace these once runs exist).

### Auto-tune search level (System Settings → Advanced Options)

```
▸ Advanced Options
   Auto-tune search   [Standard ▾]    Quick · Standard · Thorough
                       Tries 24 combinations per model · about 11 min per subject
```

- Levels: **Quick** = 8, **Standard** = 24 (default), **Thorough** = 48
  combinations per model. Folds stay fixed at 5.
- "Advanced Options" is collapsed by default, at the bottom of System Settings.
- The time hint uses the average seconds per combination from finished runs
  (stored on each job); before any run it shows the rough figures above.
- Unlike the other System Settings (kept in the browser today), this one is
  saved on the server, because the background process must read it. New table
  **`system_setting`** (key, value, updated-by, updated-at); only this key uses it
  for now. Changing it is audited (`SETTING_CHANGE`).
- **Timeout** for a run = 2 × that run's estimated time, never less than 10
  minutes. Past it, the status endpoint kills the process and marks the run
  failed ("Auto-tune took too long and was stopped").

### New-subject defaults (replace the hand-picked constants)

From the experiments' best region:
XGBoost: balancing On, learning rate 0.03, tree depth 2, min child weight 3.
Random Forest: balancing On, min samples per leaf 2, tree depth 8.

### Background process

- `POST …/auto-tune` inserts a job row, then launches
  `python -m ml.tune_job --job <id>` with `subprocess.Popen` (own process group,
  no console window), and stores its PID.
- The worker creates the Flask app context, loads the subject's non-retired
  datasets, runs the search, updates progress after every candidate, saves and
  registers the candidate models **inactive**, writes results, and exits.
- Hang guard: the status endpoint marks a job failed and kills its PID once it
  passes its timeout (see Auto-tune search level).
- On app start-up, jobs still marked running whose PID is gone are marked
  interrupted.

### Data

- **`ml_model.modelParams`** (JSON, new column): the settings that model was
  trained with. Retrain and the idle fields read it.
- **`tuning_job`** (new table): jobID, subID, kind (`A` auto / `M` manual),
  state (`running`, `done`, `failed`, `interrupted`, `applied`, `discarded`),
  search level, progressDone, progressTotal, seconds per combination, PID,
  timeout, dataset IDs, candidate XGBoost and RF
  modelIDs, chosen settings (JSON), error text, created-by, start and end times.
  A subject's "pending result" is its latest job in state `done`.
- Candidate models are normal `ml_model` versions that are not active; unapplied
  ones stay in the history as evidence.
- `database/schema.sql` and `rebuild.ps1` get the new column and table; the
  `modelAlgorithm` comment drops "complete-case".

### Endpoints (admin role)

- `GET  /admin/api/subjects/<id>/tuning` — current settings, pending result,
  running job progress, whether Auto-tune is allowed and why not.
- `POST /admin/api/subjects/<id>/auto-tune` — start a run.
- `POST /admin/api/subjects/<id>/train-manual` — body: settings; synchronous.
- `POST /admin/api/subjects/<id>/apply` — body: jobID; activates its XGBoost.
- The page polls the status endpoint every ~2 s while a run is active.

## Calls made while writing this up (check these)

- Retrain keeps today's behaviour apart from the settings: it runs in the web
  request and activates immediately.
- The page's "Random Forest — baseline" table switches to per-checkpoint rows,
  like the XGBoost table. Older complete-case RF versions stay in the history,
  labelled "complete rows only".
- With no active model yet, the "Current" columns show "—", the search starts
  from the new-subject defaults, and Apply makes the candidate the first active
  model.
- The score panel shows accuracy and macro F1 only (same metrics the page and
  `model_evaluation` already store).

## Left to the builder

- Exact markup, CSS and animation timing within the rules above, reusing the
  page's existing styles.
- Worker logging location (alongside `logs/emse.log`).
- How the score panel lays out on narrow screens.
