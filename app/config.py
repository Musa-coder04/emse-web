import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
DEV_SECRET_KEY = "dev-only-change-me"


def load_env_file(path: Path = PROJECT_DIR / ".env") -> None:
    """Read KEY=VALUE lines from .env into os.environ. Variables already set in the
    environment win, so rebuild.ps1 and one-off $env: overrides still work."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


load_env_file()


class Config:
    # Settings come from environment variables, or from .env in the project folder
    # (see .env.example). The defaults below are for local development only.
    SECRET_KEY = os.environ.get("EMSE_SECRET_KEY", DEV_SECRET_KEY)
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "EMSE_DATABASE_URL", "mysql+pymysql://root@localhost/emse?charset=utf8mb4")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    # ml_model.modelArtifactPath is stored relative to this folder.
    STEP_LOG_DIR = PROJECT_DIR / "logs" / "steps"  # process logs behind "Show more" (app/steps.py)
    ARTIFACT_ROOT = Path(os.environ.get("EMSE_ARTIFACT_ROOT", APP_DIR / "ml_models" / "artifacts"))

    # Default password for imported accounts: ID + symbol + role, e.g. 2023145048@student.
    # VERIFY the exact format; users must change it at first login anyway.
    DEFAULT_PASSWORD_FORMAT = os.environ.get("EMSE_DEFAULT_PASSWORD_FORMAT", "{no}@{role}")

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # CSV uploads
