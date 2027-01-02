# Take the tutorial pictures: python tools/tutorial_shots.py
# Uses a throwaway emse_tutorial database with demo data, never the real one.
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DB = "emse_tutorial"
MYSQL = Path(os.environ.get("EMSE_MYSQL_BIN", r"C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin")) / "mysql.exe"
OUT = ROOT / "app" / "static" / "img" / "tutorial"
PORT = 5057
LOGIN = {"admin": "admin@emse.local", "lecturer": "aiman@emse.local", "student": "2023145048@student.emse.local"}


def _sql(text: str) -> None:
    # Run SQL with the mysql program.
    subprocess.run([str(MYSQL), "-u", "root", "-h", "127.0.0.1", "--default-character-set=utf8mb4"],
                   input=text, text=True, encoding="utf-8", check=True, capture_output=True)


def _pretend_history(folder: Path) -> None:
    # Add a few past uploads and a backup, so those parts are not empty.
    from app.db_models import AuditLog, SubjectOffering, User, db
    lect = User.query.filter_by(userEmail=LOGIN["lecturer"]).one()
    offers = SubjectOffering.query.filter_by(lectUserID=lect.userID, offerClosedAt=None).all()
    for day, (off, name, ok, bad) in enumerate(zip(offers, ("class-list.csv", "carry-marks.csv", "week-7-marks.csv"),
                                                   (8, 6, 5), (0, 1, 0)), start=3):
        db.session.add(AuditLog(userID=lect.userID, logAction="UPLOAD_CARRY_MARKS", logEntityType="subject_offering",
                                logEntityID=str(off.offerID), logCreatedAt=datetime(2026, 11, day, 10, 15),
                                logDetail={"fileName": name, "rowsAccepted": ok, "rowsRejected": bad}))
    db.session.commit()
    done = folder / "20270102-020000"
    done.mkdir(parents=True)
    (done / "emse.sql").write_text("-- Dump completed\n")


@contextmanager
def demo_server(port: int = PORT):
    # Run EMSE on demo data, then remove everything again.
    from werkzeug.serving import make_server

    from app import create_app
    from app.config import Config
    from app.demo import seed

    schema = (ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    schema = schema.replace("CREATE DATABASE IF NOT EXISTS emse", f"CREATE DATABASE {DB}", 1)
    schema, n = re.subn(r"(?m)^USE emse;", f"USE {DB};", schema, count=1)
    if n != 1:
        raise SystemExit("schema.sql has changed: cannot tell which database it uses.")
    _sql(f"DROP DATABASE IF EXISTS {DB};")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)

        class DemoConfig(Config):
            # Nothing here points at the real data
            SQLALCHEMY_DATABASE_URI = f"mysql+pymysql://root@127.0.0.1/{DB}?charset=utf8mb4"
            ARTIFACT_ROOT = tmp / "models"
            STEP_LOG_DIR = tmp / "steps"
            BACKUP_DIR = tmp / "backups"
            TUNING_STARTUP_SWEEP = False
            TUNING_LAUNCHER = staticmethod(lambda job_id: 999999)   # Auto-tune never really starts

        try:
            _sql(schema)
            app = create_app(DemoConfig)
            with app.app_context():
                seed(artifact_root=DemoConfig.ARTIFACT_ROOT)
                _pretend_history(DemoConfig.BACKUP_DIR)
            server = make_server("127.0.0.1", port, app, threaded=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            yield app, f"http://127.0.0.1:{port}"
            server.shutdown()
            with app.app_context():
                from app.db_models import db
                db.engine.dispose()
        finally:
            _sql(f"DROP DATABASE IF EXISTS {DB};")


def sign_in(context, url: str, email: str):
    # Open a signed-in page.
    from app.demo import PASSWORD
    page = context.new_page()
    r = context.request.post(f"{url}/api/login", data={"email": email, "password": PASSWORD})
    page.goto(url + r.json()["redirect"])
    page.wait_for_load_state("networkidle")
    return page


# The area of each step inside the picture, in page pixels
BOXES_JS = """([role, view]) => {
  const area = document.getElementById('view-' + view).getBoundingClientRect();
  return { width: Math.round(area.width), height: Math.round(area.height),
    boxes: TUTORIAL[role].find(p => p.view === view).steps.map(s => {
      const r = [...document.querySelectorAll(s.el)].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect());
      if (!r.length) throw new Error('Nothing to show for ' + s.el);
      if (s.filled && !document.querySelector(s.filled)) throw new Error('No demo data for ' + s.el);
      const x = Math.min(...r.map(b => b.left)), y = Math.min(...r.map(b => b.top));
      return [x - area.left, y - area.top, Math.max(...r.map(b => b.right)) - x, Math.max(...r.map(b => b.bottom)) - y].map(Math.round);
    }) };
}"""


def take(url: str) -> dict:
    # Save every picture and return the step areas.
    from PIL import Image
    from playwright.sync_api import sync_playwright

    boxes = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for role, email in LOGIN.items():
            boxes[role] = {}
            (OUT / role).mkdir(parents=True, exist_ok=True)
            for theme in ("light", "dark"):
                context = browser.new_context(viewport={"width": 1240, "height": 900}, device_scale_factor=1.5,
                                              reduced_motion="reduce", color_scheme=theme)
                page = sign_in(context, url, email)
                for view in page.evaluate("r => TUTORIAL[r].map(p => p.view)", role):
                    page.evaluate("v => document.querySelector(`.nav-item[onclick*=\"'${v}'\"]`).click()", view)
                    page.evaluate("document.querySelector('.sidebar').classList.add('collapsed')")
                    area = page.locator(f"#view-{view}")
                    if area.locator(".loading-container").count():
                        area.locator(".loading-container.is-loaded").first.wait_for()
                    page.wait_for_timeout(900)   # Let charts and fonts settle
                    boxes[role][view] = page.evaluate(BOXES_JS, [role, view])
                    Image.open(io.BytesIO(area.screenshot())).convert("RGB").save(
                        OUT / role / f"{view}-{theme}.webp", quality=82, method=6)
                context.close()
            print(f"  {role}: {len(boxes[role])} pages")
        browser.close()
    return boxes


if __name__ == "__main__":
    with demo_server() as (_app, address):
        found = take(address)
    (OUT / "boxes.json").write_text(json.dumps(found, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Saved in {OUT}")
