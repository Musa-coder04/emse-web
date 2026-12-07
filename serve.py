r"""Production entry point: serves the prototype (the app in wsgi.py) with waitress.

    .venv\Scripts\python.exe serve.py

Reads EMSE_HOST (default 0.0.0.0, every network interface) and EMSE_PORT (default 8000)
from the environment or .env. Use `python wsgi.py` only for local development.
"""
import os
import sys

from waitress import serve

from app.config import DEV_SECRET_KEY
from wsgi import app

if __name__ == "__main__":
    if app.config["SECRET_KEY"] == DEV_SECRET_KEY:
        sys.exit("EMSE_SECRET_KEY is not set: put a real key in .env (see .env.example).")
    host = os.environ.get("EMSE_HOST", "0.0.0.0")
    port = int(os.environ.get("EMSE_PORT", "8000"))
    print(f"EMSE prototype listening on http://{host}:{port}", flush=True)
    serve(app, host=host, port=port, threads=int(os.environ.get("EMSE_THREADS", "8")))
