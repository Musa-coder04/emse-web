import click
from flask import Flask
from werkzeug.exceptions import HTTPException

from .config import Config
from .db_models import db


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)
    db.init_app(app)

    from .routes import admin, auth, lecturer, student
    for module in (auth, admin, lecturer, student):
        app.register_blueprint(module.bp)

    @app.errorhandler(HTTPException)
    def api_errors_as_json(err):
        """abort(4xx, "message") on an API path answers JSON, so the pages can show the message."""
        from flask import jsonify, request
        if "/api/" in request.path:
            return jsonify(error=err.description), err.code
        return err

    @app.after_request
    def no_store_signed_in_pages(resp):
        """Pages and API replies may hold personal data: tell the browser not to keep them,
        so Back after logout asks the server again (and gets sent to the landing page)
        instead of showing a saved copy of the dashboard. Static files stay cacheable."""
        from flask import request
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            resp.headers["Pragma"] = "no-cache"
        return resp

    register_cli(app)
    if app.config.get("TUNING_STARTUP_SWEEP", True):
        _sweep_interrupted_tuning(app)
    return app


def _sweep_interrupted_tuning(app: Flask) -> None:
    """Auto-tune runs whose process died with the app become 'interrupted'.
    Never blocks start-up: a missing table (migration not run) or a down DB is logged."""
    try:
        with app.app_context():
            from .tuning import sweep_interrupted
            n = sweep_interrupted()
            if n:
                app.logger.warning("Marked %d Auto-tune run(s) as interrupted", n)
    except Exception as err:  # noqa: BLE001
        app.logger.warning("Auto-tune start-up check skipped: %s", err)
        with app.app_context():
            db.session.rollback()
            db.session.remove()


def register_cli(app: Flask) -> None:
    @app.cli.command("create-admin")
    @click.option("--email", required=True)
    @click.option("--name", default="System Admin", show_default=True)
    @click.password_option()
    def create_admin_cmd(email, name, password):
        """Create the first admin account (admins create everyone else)."""
        from werkzeug.security import generate_password_hash
        from .db_models import User
        if User.query.filter_by(userEmail=email.lower()).first():
            raise click.ClickException("that email already exists")
        db.session.add(User(userEmail=email.lower(), userFullName=name, userRole="A",
                            userPasswordHash=generate_password_hash(password),
                            userMustChangePassword=False, userIsActive=True))
        db.session.commit()
        click.echo(f"Admin {email} created.")

    @app.cli.command("init-dev-db")
    def init_dev_db_cmd():
        """SQLite only: create the tables from the ORM for a quick local try-out.
        The real database is MySQL, built from database/schema.sql."""
        if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
            raise click.ClickException("refusing: use database/schema.sql for MySQL")
        db.create_all()
        click.echo("SQLite tables created.")

    @app.cli.command("seed-demo")
    @click.option("--no-train", is_flag=True, help="skip training the demo models and running predictions")
    def seed_demo_cmd(no_train):
        """Add demo users, subjects, classes, enrollments, training datasets, models
        and predictions (password for every demo account: Passw0rd!)."""
        from .demo import seed
        click.echo(seed(train=not no_train, artifact_root=app.config["ARTIFACT_ROOT"], log=click.echo))

    @app.cli.command("train-subject")
    @click.option("--sub", "sub_code", required=True, help="subject code (subject.subCode)")
    @click.option("--ds", "ds_ids", required=True, multiple=True, type=int,
                  help="dataset ID(s) to train on; repeat --ds to combine")
    @click.option("--seed", default=42, show_default=True)
    @click.option("--no-activate", is_flag=True, help="register without making it the serving model")
    def train_subject_cmd(sub_code, ds_ids, seed, no_activate):
        """Train XGBoost (+ RF baseline unless coursework-only) from stored datasets and register them."""
        from .db_models import Dataset, Subject
        from .services import train_subject_model

        sub = Subject.query.filter_by(subCode=sub_code).first()
        if sub is None:
            raise click.ClickException(f"no subject {sub_code}")
        for ds_id in ds_ids:
            ds = db.session.get(Dataset, ds_id)
            if ds is None or ds.subID != sub.subID:
                raise click.ClickException(f"dataset {ds_id} does not belong to {sub_code}")
            if ds.dsIsRetired:
                raise click.ClickException(f"dataset {ds_id} is retired; restore it before training on it")
        try:
            saved, meta, metrics, x, r = train_subject_model(
                sub, list(ds_ids), app.config["ARTIFACT_ROOT"], seed=seed, activate=not no_activate)
        except ValueError as err:
            raise click.ClickException(str(err))
        click.echo(f"{sub_code} v{saved['version']}: XGBoost modelID={x.modelID} "
                   f"(active={x.modelIsActive}), "
                   + (f"RF modelID={r.modelID}" if r else "no RF baseline (coursework only)"))
        for k, m in metrics["xgboost"].items():
            click.echo(f"  CM{k}: acc={m['accuracy']:.3f} macroF1={m['macro_f1']:.3f} n={m['n_rows']}")
