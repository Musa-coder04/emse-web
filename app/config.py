import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent


class Config:
    # Local only. Override with environment variables, e.g.
    #   $env:EMSE_DATABASE_URL = "mysql+pymysql://emse:secret@localhost/emse"
    SECRET_KEY = os.environ.get("EMSE_SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "EMSE_DATABASE_URL", "mysql+pymysql://root@localhost/emse?charset=utf8mb4")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    # ml_model.modelArtifactPath is stored relative to this folder.
    ARTIFACT_ROOT = Path(os.environ.get("EMSE_ARTIFACT_ROOT", APP_DIR / "ml_models" / "artifacts"))

    # Default password for imported accounts: ID + symbol + role, e.g. 2023145048@student.
    # VERIFY the exact format; users must change it at first login anyway.
    DEFAULT_PASSWORD_FORMAT = os.environ.get("EMSE_DEFAULT_PASSWORD_FORMAT", "{no}@{role}")

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # CSV uploads
