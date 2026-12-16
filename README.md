# EMSE: Explainable Multi-Class Student Performance Prediction

A Flask web app that predicts each student's performance tier in a subject from their carry marks and a few behavioural features, and explains every prediction. Lecturers use it to spot students who need help early, before the final mark is in.

**How to use:** to set up and run the prototype on a laptop for others on the same Wi-Fi, see [HOW-TO-USE.txt](HOW-TO-USE.txt).

## Tiers

The final mark is out of 20, and the tier comes from it:

| Tier     | Final mark | Share of 20 |
|----------|-----------:|-------------|
| At Risk  | 0–9        | under 50%   |
| Monitor  | 10–14      | 50% to under 75% |
| On Track | 15–20      | 75% and over |

While a student has no final mark, the app shows the predicted tier. Once the lecturer enters the final mark, it shows the actual tier from the same rule.

## How the model works

- One XGBoost model per subject serves predictions. A Random Forest is trained alongside it as a baseline (not for coursework-only subjects).
- Features: carry marks `CM1`–`CM5` (scaled to 20) plus `absences`, `study_time`, `past_failures` and `engagement`.
- **Checkpoints.** Training rows are copied once per checkpoint *k* with the carry marks after *k* hidden, so one model can predict at any point in the semester. The train/test split happens before this copying, so no student leaks into the test set.
- Each prediction is explained with SHAP values from XGBoost's built-in TreeSHAP (no `shap` package needed at serve time).
- Models are versioned per subject under `app/ml_models/artifacts/<SUBJECT>/v<N>/` (`xgb.json`, `rf.joblib`, `meta.json`, `metrics.json`).

## Roles

One login page; the server sends each user to their dashboard by role.

- **Admin:** manages users (including CSV import, and switching an account between student and lecturer while it has no class records), subjects and their assessment slots, classes (offerings), training datasets; trains models and harvests finished classes back into training data. A dataset can be deleted until a model is trained on it; after that it can only be **retired**, which leaves it out of later training but keeps it as evidence for the models already trained on it (it can be restored).
- **Lecturer:** claims or releases classes, adds students by uploading a list of student numbers, enters carry marks, final marks and withdrawals (by hand or by CSV upload, which only updates students already in the class), removes a wrongly added student while they have no marks, runs predictions, exports reports, closes classes.
- **Student:** sees their own subjects, marks and predicted or actual tier.

## Data use & ethics

EMSE handles personal data about students (names, student numbers, marks, absences and study habits), so:

- **Predictions are an early-warning aid, not grades.** They prompt a lecturer to check in with a student; they never decide a result.
- **Each role sees only what it needs.** Students see only their own records; lecturers see only the classes they teach; training datasets are de-identified (no names, numbers or emails).
- **Every prediction is explained** (SHAP), so a student or lecturer can see why a tier was given.
- **Actions are audited** (logins, uploads, predictions, report exports).
- **Consent is not recorded yet.** In this prototype, the forms that take personal data (lecturer CSV upload, admin account import, admin dataset upload) show a notice, but the system does not store who agreed to what. A full version would add a consent step for students at first login, an authorisation confirmation on uploads, and a "pending consent" state for imported accounts, each saved with who agreed and when.

## Project layout

```
app/
  __init__.py        app factory and CLI commands
  config.py          settings (overridable by environment variables)
  db_models.py       SQLAlchemy models
  records.py         validation rules for marks and enrollment records
  services.py        training, prediction, harvest and audit logic
  demo.py            demo data for `seed-demo`
  routes/            auth, admin, lecturer, student blueprints
  ml_models/         features.py (shared feature layout), predictor.py, artifacts/
  templates/, static/
database/
  schema.sql         MySQL schema (the source of truth for the database)
  rebuild.ps1        drop, recreate and reseed the local database
ml/
  train_subject.py   standalone training script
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
| Student  | `<student number>@emse.local`, e.g. `2023145001@emse.local` |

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
