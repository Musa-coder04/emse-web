"""Run the prototype with the waitress server."""
import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Serve the EMSE prototype with waitress.")
    ap.add_argument("--log", type=Path, help="append all output to this file instead of the console")
    args = ap.parse_args()
    if args.log:
        # Log start-up errors too
        args.log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(args.log, "a", encoding="utf-8", buffering=1)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stderr)
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] starting (pid {os.getpid()})")

    from waitress import serve

    from app.config import DEV_SECRET_KEY
    from wsgi import app

    if app.config["SECRET_KEY"] == DEV_SECRET_KEY:
        sys.exit("EMSE_SECRET_KEY is not set: put a real key in .env (see .env.example).")
    host = os.environ.get("EMSE_HOST", "0.0.0.0")
    port = int(os.environ.get("EMSE_PORT", "8000"))
    serve(app, host=host, port=port, threads=int(os.environ.get("EMSE_THREADS", "8")))
