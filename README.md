# EMSE: Explainable Multi-Class Student Performance Prediction

A Flask web app that predicts each student's performance tier in a subject from their carry marks and a few behavioural features, and explains every prediction. Lecturers use it to spot students who need help early, before the final mark is in.

**How to use:** to set up and run the prototype on a laptop for others on the same Wi-Fi, see [HOW-TO-USE.txt](HOW-TO-USE.txt).

## Tiers

The tier comes from the final mark as a share of the subject's final mark maximum:

| Tier     | Share of the maximum | Out of 20 | Out of 100 |
|----------|----------------------|----------:|-----------:|
| At Risk  | under 50%            | 0–9.99    | 0–49.99    |
| Monitor  | 50% to under 75%     | 10–14.99  | 50–74.99   |
| On Track | 75% and over         | 15–20     | 75–100     |

While a student has no final mark, the app shows the predicted tier. Once the lecturer enters the final mark, it shows the actual tier from the same rule.

## Mark scales

Each subject has its own maximum for every carry mark (`subject_slot.slotMax`, up to 100) and for the final mark (`subject.subFinalMax`, up to 999.99). The admin sets them on Model Configuration or in the subject form.

- **Entered as typed.** Lecturers enter marks out of these maximums, and the database stores them unchanged: 150 out of 200 stays 150. Triggers refuse a mark above its maximum.
- **One scale for the model.** Before training or predicting, every carry mark becomes a share of its own maximum on a 0–20 scale: 24/30, 16/20 and 8/10 all become 16.0. The model never sees the original maximum, so data entered on different scales counts the same. Training datasets (`dataset_record`) are stored on this 0–20 scale.
- **Final mark for training.** When an admin uploads a training CSV or harvests finished classes, the final mark is converted the same way but rounded **down** to 2 decimals, so it never crosses a tier boundary: 74.99/100 becomes 14.99 (Monitor), never 15.00 (On Track). The admin states what the file's final mark is out of; rows above it are rejected and listed.
- **Locks.** A maximum can't change once a lecturer has entered a mark in it, because that would change the meaning of marks already stored. Uploading a training dataset doesn't lock anything, since datasets are already converted to 0–20.
- **Per subject, several datasets.** Each dataset belongs to one subject, and a subject can have several (its first upload, later uploads and harvests), each with its own maximums. A subject's model trains only on its own datasets that aren't retired.
- **Limitation.** Converting to a share fixes different scales, not different assessments. If CM1 was a hard test in the training data and an easy quiz in a real class, a student scoring the same percentage on each didn't perform equally, and the model can't tell. Harvesting each finished class, retiring the starting dataset once there is enough of the subject's own data, and retraining reduce this over time.

## How the model works

- One XGBoost model per subject serves predictions. A Random Forest is trained alongside it as a baseline (not for coursework-only subjects).
- Features: carry marks `CM1`–`CM5` (scaled to 20) plus `absences`, `study_time`, `past_failures` and `activities`.
- **Two carry marks for training, one for predicting.** A training record needs CM1, CM2 and a final mark: uploads reject rows without them, harvesting leaves those students out, and training skips any older record without CM2. Later marks may be blank. A current student can still be predicted from CM1 alone.
- **Checkpoints.** Training rows are copied once per checkpoint *k* with the carry marks after *k* hidden, so one model can predict at any point in the semester. The train/test split happens before this copying, so no student leaks into the test set. The admin picks 80/20 (the default) or 70/30 per subject; Auto-tune never changes it, because picking the split by its score would only flatter the result.
- Each prediction is explained with SHAP values from XGBoost's built-in TreeSHAP (no `shap` package needed at serve time).
- Models are versioned per subject under `app/ml_models/artifacts/<SUBJECT>/v<N>/` (`xgb.json`, `rf.joblib`, `meta.json`, `metrics.json`).

## Roles

One login page; the server sends each user to their dashboard by role.

- **Admin:** manages users (including CSV import, and switching an account between student and lecturer while it has no class records), subjects and their assessment slots, classes (offerings), training datasets; trains models and harvests finished classes back into training data. A dataset can be deleted until a model is trained on it; after that it can only be **retired**, which leaves it out of later training but keeps it as evidence for the models already trained on it (it can be restored).
- **Lecturer:** claims or releases classes, sees why each student got their predicted tier (My Classes) and which factors each one needs to strengthen or is strong in (Reports), adds students by uploading a list of student numbers, enters carry marks, final marks and withdrawals (by hand or by CSV upload, which only updates students already in the class), removes a wrongly added student while they have no marks (or every student at once while nobody in the class has marks), runs predictions, exports reports, closes classes.
- **Student:** sees their own subjects, marks and predicted or actual tier.

## Data use & ethics

EMSE handles personal data about students (names, student numbers, marks, absences and study habits), so:

- **Predictions are an early-warning aid, not grades.** They prompt a lecturer to check in with a student; they never decide a result.
- **Each role sees only what it needs.** Students see only their own records; lecturers see only the classes they teach; training datasets are de-identified (no names, numbers or emails).
- **Every prediction is explained** (SHAP), so a student or lecturer can see why a tier was given.
- **Actions are audited** (logins, uploads, predictions, report exports).
- **Consent is not recorded yet.** In this prototype, the forms that take personal data (lecturer CSV upload, admin account import, admin dataset upload) show a notice, but the system does not store who agreed to what. A full version would add a consent step for students at first login, an authorisation confirmation on uploads, and a "pending consent" state for imported accounts, each saved with who agreed and when.

## Design notes

Rules that the code depends on. Read these before changing it.

**Database**

- `database/schema.sql` is the source of truth. MySQL tables are created by running it, not by `db.create_all()`.
- Codes stored in the database:

| Column | Codes |
|--------|-------|
| `userRole` | S student, L lecturer, A admin |
| `subAssessType` | E final exam + coursework, C coursework only |
| `enrStatus` | O ongoing, W withdrawn, C complete (always has a final mark) |
| `dsSource` | C CSV upload, H harvest |
| `modelAlgorithm` | X XGBoost, R Random Forest |
| `predTier` | 0 At Risk, 1 Monitor, 2 On Track |
| `jobKind` | A Auto-tune, M manual training |

- Only one XGBoost model per subject can be active. Random Forest never serves predictions.
- If the meaning of a carry mark changes after marks or a model exist, create a new subject.
- Re-running a prediction keeps the old one as history; only one per student, class and checkpoint is current.

**Model**

- SHAP values are in log-odds for the predicted class: the base value plus all the SHAP values equals the model's raw score for that class.
- A missing behavioural value is passed to XGBoost as missing. This is provisional, because the model may not have been trained on real gaps (`ALLOW_MISSING_BEHAVIOURAL` in `predictor.py`).
- Coursework-only subjects have no Random Forest baseline and no score at the last checkpoint, where the carry marks already settle the result.
- XGBoost trains on one thread, because multi-threaded training hung on Windows. Random Forest may use every core.
- Auto-tune uses 5-fold cross-validation on the training part only, and picks the settings with the best average macro F1 across checkpoints. Before a result is applied, the page warns if the new model finds clearly fewer At Risk students than the current one, or fewer than half of them.

**Other**

- Process logs must never contain names, emails, ID numbers or passwords.
- Attendance is only displayed; it is never a model input. The total number of sessions is saved in the lecturer's browser, not in the database.
- `serve.py` reads `EMSE_HOST` (default `0.0.0.0`) and `EMSE_PORT` (default `8000`).

## Project layout

```
app/
  __init__.py        app factory and CLI commands
  config.py          settings (overridable by environment variables)
  db_models.py       SQLAlchemy models
  records.py         validation rules for marks and enrollment records
  services.py        training, prediction, harvest and audit logic
  settings.py        values of the System Settings page
  demo.py            demo data for `seed-demo`
  routes/            auth, admin, lecturer, student blueprints
  ml_models/         features.py (shared feature layout), predictor.py, artifacts/
  templates/, static/  (tutorial: static/js/tutorial*.js, static/img/tutorial/)
database/
  schema.sql         MySQL schema (the source of truth for the database)
  rebuild.ps1        drop, recreate and reseed the local database
  start-fresh.ps1    empty the database but keep the admin account (backs up first)
ml/
  train_subject.py   standalone training script
tools/
  tutorial_shots.py  retakes the tutorial pictures
wsgi.py              entry point
```

## Requirements

- Python 3.12+ (developed on 3.14)
- MySQL 8.0.16 or newer (CHECK constraints are only enforced from 8.0.16)

## Setup

1. Create a virtual environment and install the dependencies:

   ```powershell
   python -m venv .venv
   ```
   ```powershell
   .venv\Scripts\Activate.ps1
   ```
   ```powershell
   pip install -r requirements.txt
   ```

2. Start MySQL. Without a `.env` the app connects to `mysql+pymysql://root@localhost/emse` (root, empty password); `database\create-app-user.ps1` sets up a dedicated account and `.env` instead.

3. Build the database and load the demo data. This **drops** the `emse` database and the saved model files, then trains the demo models:

   ```powershell
   powershell -ExecutionPolicy Bypass -File database\rebuild.ps1
   ```

   Options: `-NoDemo` (schema only), `-NoTrain` (demo data without training), `-MySqlBin <folder>` if `mysql.exe` is somewhere other than the default, `-User` / `-Password` for a different MySQL account.

4. Run the app:

   ```powershell
   python wsgi.py
   ```

   Then open http://127.0.0.1:5000. This is the development server; to host the prototype for
   others (waitress, `.env`, autostart, firewall, backups) see [deploy/HOSTING.md](deploy/HOSTING.md).

## Demo accounts

Every demo account uses the password `Passw0rd!`.

| Role     | Email |
|----------|-------|
| Admin    | `admin@emse.local` |
| Lecturer | `aiman@emse.local`, `farah@emse.local` |
| Student  | `<student number>@student.emse.local`, e.g. `2023145001@student.emse.local` |

The demo data is made up and the training records are synthetic. It includes open classes, a closed class from last semester ready to harvest, and two unclaimed classes.

## Configuration

Set these environment variables to override the defaults in `app/config.py`:

| Variable | Default | Purpose |
|----------|---------|---------|
| `EMSE_DATABASE_URL` | `mysql+pymysql://root@localhost/emse?charset=utf8mb4` | Database connection |
| `EMSE_SECRET_KEY` | `dev-only-change-me` | Flask session key. **Change it outside local development.** |
| `EMSE_ARTIFACT_ROOT` | `app/ml_models/artifacts` | Where trained models are stored |
| `EMSE_DEFAULT_PASSWORD_FORMAT` | `{no}@{role}` | Starting password for imported accounts (users must change it at first login) |

## CLI commands

Run them with `flask --app wsgi <command>`:

| Command | What it does |
|---------|--------------|
| `create-admin --email <email>` | Create the first admin account (prompts for a password) |
| `seed-demo [--no-train]` | Add the demo data; running it again only adds what is missing |
| `train-subject --sub <code> --ds <id> [--ds <id>] [--seed 42] [--no-activate]` | Train a subject's models from stored datasets and register them |
| `init-dev-db` | SQLite only: create tables from the ORM for a quick try-out |

The standalone script `ml/train_subject.py` trains from a CSV file without the database:

```powershell
python ml/train_subject.py --subject POR101 --csv path\to\records.csv
```

## Tutorial pictures

Profile > **Show Tutorial** explains every page with pictures. After changing a page, take them again:

```powershell
pip install -r requirements-dev.txt
python tools/tutorial_shots.py
```

It uses Microsoft Edge and a temporary `emse_tutorial` database filled with demo data, and removes that database afterwards. The texts are in `app/static/js/tutorial-steps.js`.
