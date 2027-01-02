# Login; each role is sent to its own dashboard.
from functools import wraps

from flask import (Blueprint, abort, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from ..db_models import ROLE_LABELS, User, db
from ..services import audit

bp = Blueprint("auth", __name__)

ROLE_HOME = {"A": "admin.dashboard", "L": "lecturer.dashboard", "S": "student.dashboard"}


def current_user() -> User | None:
    # The signed-in account, or None.
    uid = session.get("uid")
    if uid is None:
        return None
    user = db.session.get(User, uid)
    if user is None or not user.userIsActive:
        session.clear()
        return None
    return user


def role_required(role: str, allow_must_change: bool = False):
    # Allow a page for one role only.
    def deco(view):
        # Wrap a page with the role check.
        @wraps(view)
        def wrapped(*args, **kwargs):
            # Check login, role and temporary password before opening the page.
            user = current_user()
            wants_json = "/api/" in request.path
            if user is None:
                return (jsonify(error="not signed in"), 401) if wants_json else redirect(url_for("auth.landing"))
            if user.userRole != role:
                abort(403)
            if user.userMustChangePassword and not allow_must_change:
                return (jsonify(error="password change required"), 403) if wants_json \
                    else redirect(url_for("auth.landing", change="1"))
            return view(user, *args, **kwargs)
        return wrapped
    return deco


@bp.get("/")
def landing():
    # Show the landing page with the login form.
    return render_template("landing.html")


@bp.post("/api/login")
def login():
    # Check the email and password, then sign in.
    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    user = User.query.filter_by(userEmail=email).first()
    # One message for every failed login
    if user is None or not user.userIsActive or not check_password_hash(user.userPasswordHash, password):
        return jsonify(error="Invalid email or password."), 401
    session.clear()
    session["uid"] = user.userID
    audit(user.userID, "LOGIN", "user", user.userID)
    db.session.commit()
    return jsonify(role=ROLE_LABELS[user.userRole],
                   mustChangePassword=bool(user.userMustChangePassword),
                   redirect=url_for(ROLE_HOME[user.userRole]))


@bp.post("/api/change-password")
def change_password():
    # Change own password.
    user = current_user()
    if user is None:
        return jsonify(error="not signed in"), 401
    data = request.get_json(silent=True) or request.form
    current, new = data.get("currentPassword") or "", data.get("newPassword") or ""
    if not check_password_hash(user.userPasswordHash, current):
        return jsonify(error="Current password is wrong."), 400
    if len(new) < 8 or new == current:
        return jsonify(error="New password must be at least 8 characters and different."), 400
    user.userPasswordHash = generate_password_hash(new)
    user.userMustChangePassword = False
    audit(user.userID, "CHANGE_PASSWORD", "user", user.userID)
    db.session.commit()
    return jsonify(ok=True, redirect=url_for(ROLE_HOME[user.userRole]))


@bp.get("/api/me")
def me():
    # The signed-in user.
    user = current_user()
    if user is None:
        return jsonify(error="not signed in"), 401
    no, no_label = None, ""
    if user.userRole == "S" and user.student:
        no, no_label = user.student.studNo, "Student number"
    elif user.userRole == "L" and user.lecturer:
        no, no_label = user.lecturer.lectNo, "Lecturer number"
    return jsonify(userID=user.userID, name=user.userFullName, email=user.userEmail,
                   role=user.userRole, roleLabel={"S": "Student", "L": "Lecturer", "A": "Administrator"}[user.userRole],
                   no=no, noLabel=no_label, mustChangePassword=bool(user.userMustChangePassword))


@bp.patch("/api/profile")
def update_profile():
    # Update own name.
    user = current_user()
    if user is None:
        return jsonify(error="not signed in"), 401
    name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not name or len(name) > 100:
        return jsonify(error="Full name must be 1 to 100 characters."), 400
    audit(user.userID, "EDIT_PROFILE", "user", user.userID,
          {"userFullName": {"old": user.userFullName, "new": name}})
    user.userFullName = name
    db.session.commit()
    return jsonify(ok=True, name=name)


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    # Sign out.
    session.clear()
    return redirect(url_for("auth.landing"))
