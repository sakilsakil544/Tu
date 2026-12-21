# ===========================================================================
# SAKIL CLOUD HOST - Authentication
# Register / Login / Logout / Profile / Change password / Forgot password,
# RBAC decorators, rate limiting and activity logging helpers.
# ===========================================================================

import re
import time
from collections import defaultdict
from functools import wraps
from threading import Lock

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
    request, url_for,
)
from flask_login import (
    LoginManager, current_user, login_required, login_user, logout_user,
)

from database import db, utcnow
from models import ActivityLog, AdminSetting, User

auth_bp = Blueprint("auth", __name__)

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Please sign in to continue."
login_manager.login_message_category = "error"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ---------------------------------------------------------------------------
# Rate limiting (in-memory sliding window, per route + identity)
# ---------------------------------------------------------------------------
_ratelimit_locks = defaultdict(Lock)
_ratelimit_hits = defaultdict(list)


def rate_limit(key, max_requests, window_seconds):
    """Decorator: allow `max_requests` within `window_seconds` per identity."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_app.config["RATE_LIMIT_ENABLED"]:
                return fn(*args, **kwargs)
            identity = "anon"
            if current_user.is_authenticated:
                identity = "user:%d" % current_user.id
            identity = "%s|%s|%s" % (key, request.endpoint, identity)

            lock = _ratelimit_locks[identity]
            with lock:
                now = time.time()
                window_start = now - window_seconds
                hits = [t for t in _ratelimit_hits[identity] if t > window_start]
                if len(hits) >= max_requests:
                    return jsonify(error="Too many requests. Please try again later."), 429
                hits.append(now)
                _ratelimit_hits[identity] = hits
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# RBAC decorators
# ---------------------------------------------------------------------------
def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return fn(*args, **kwargs)
    return wrapper


def user_active_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if current_user.is_suspended:
            logout_user()
            flash("Your account has been suspended. Contact an administrator.", "error")
            return redirect(url_for("auth.login"))
        return fn(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# Activity logging
# ---------------------------------------------------------------------------
def log_activity(action, entity_type=None, entity_id=None, detail=None,
                 user_id=None):
    """Best-effort audit log entry. Never raises. Safe outside request context."""
    try:
        if user_id is None:
            user_id = current_user.id if current_user.is_authenticated else None
        ip = None
        ua = None
        try:
            ip = request.headers.get(
                "X-Forwarded-For", request.remote_addr or "").split(",")[0].strip() or None
            ua = (request.user_agent.string or "")[:300] or None
        except Exception:
            pass
        row = ActivityLog(
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail,
            ip_address=ip,
            user_agent=ua,
        )
        db.session.add(row)
        db.session.commit()
    except Exception:  # pragma: no cover
        db.session.rollback()


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,50}$")


def valid_email(value):
    return bool(value) and bool(EMAIL_RE.match(value)) and len(value) <= 255


def valid_username(value):
    return bool(value) and bool(USERNAME_RE.match(value))


def valid_password(value):
    return isinstance(value, str) and len(value) >= 8


def maintenance_check(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if AdminSetting.get("maintenance_mode") == "1":
            if current_user.is_authenticated and current_user.is_admin:
                return fn(*args, **kwargs)
            return render_template("maintenance.html"), 503
        return fn(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
@auth_bp.route("/register", methods=["GET", "POST"])
@rate_limit("auth", 15, 60)
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    registration_enabled = AdminSetting.get("registration_enabled", "1") == "1"
    if not registration_enabled:
        flash("Registration is currently disabled by the administrator.", "error")
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""

        errors = []
        if not valid_username(username):
            errors.append("Username must be 3-50 characters (letters, numbers, _ . -).")
        if not valid_email(email):
            errors.append("Please enter a valid email address.")
        if not valid_password(password):
            errors.append("Password must be at least 8 characters.")
        if password != password2:
            errors.append("Passwords do not match.")

        if not errors:
            if User.query.filter_by(username=username).first():
                errors.append("Username is already taken.")
            if User.query.filter_by(email=email).first():
                errors.append("An account with this email already exists.")

        if not errors:
            auto_approve = AdminSetting.get("auto_approve_registration", "1") == "1"
            user = User(
                username=username,
                email=email,
                role="user",
                status="active" if auto_approve else "pending",
                approved=auto_approve,
            )
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            log_activity("user.register", "user", user.id)
            if auto_approve:
                flash("Account created. You can now sign in.", "success")
            else:
                flash("Account created. An administrator must approve your account before you can sign in.", "success")
            return redirect(url_for("auth.login"))

        for err in errors:
            flash(err, "error")

    return render_template("auth/register.html")


# ---------------------------------------------------------------------------
# Login / logout
# ---------------------------------------------------------------------------
@auth_bp.route("/login", methods=["GET", "POST"])
@rate_limit("auth", 15, 60)
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip().lower()
        password = request.form.get("password") or ""
        remember = request.form.get("remember") == "on"

        user = None
        if "@" in identifier:
            user = User.query.filter_by(email=identifier).first()
        else:
            user = User.query.filter_by(username=identifier).first()

        if user is None or not user.check_password(password):
            flash("Invalid credentials. Please try again.", "error")
            return redirect(url_for("auth.login"))

        if user.status == "suspended":
            flash("Your account has been suspended. Contact support.", "error")
            return redirect(url_for("auth.login"))

        if not user.approved:
            flash("Your account is pending approval by an administrator.", "error")
            return redirect(url_for("auth.login"))

        login_user(user, remember=remember)
        user.last_login_at = utcnow()
        db.session.commit()
        log_activity("user.login", "user", user.id)
        flash("Welcome back, %s!" % user.username, "success")
        return redirect(url_for("main.dashboard"))

    return render_template("auth/login.html")


@auth_bp.route("/logout")
@login_required
def logout():
    log_activity("user.logout", "user", current_user.id)
    logout_user()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))


# ---------------------------------------------------------------------------
# Profile / change password
# ---------------------------------------------------------------------------
@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
@user_active_required
def profile():
    if request.method == "POST":
        new_username = (request.form.get("username") or "").strip()
        new_email = (request.form.get("email") or "").strip().lower()

        errors = []
        if not valid_username(new_username):
            errors.append("Invalid username.")
        if not valid_email(new_email):
            errors.append("Invalid email address.")
        if User.query.filter(User.username == new_username,
                             User.id != current_user.id).first():
            errors.append("Username is already taken.")
        if User.query.filter(User.email == new_email,
                             User.id != current_user.id).first():
            errors.append("Email is already registered.")

        if not errors:
            current_user.username = new_username
            current_user.email = new_email
            db.session.commit()
            log_activity("user.update_profile", "user", current_user.id)
            flash("Profile updated.", "success")
        else:
            for err in errors:
                flash(err, "error")
        return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html")


@auth_bp.route("/change-password", methods=["POST"])
@login_required
@user_active_required
def change_password():
    current_pw = request.form.get("current_password") or ""
    new_pw = request.form.get("new_password") or ""
    new_pw2 = request.form.get("new_password2") or ""

    if not current_user.check_password(current_pw):
        flash("Current password is incorrect.", "error")
    elif not valid_password(new_pw):
        flash("New password must be at least 8 characters.", "error")
    elif new_pw != new_pw2:
        flash("New passwords do not match.", "error")
    else:
        current_user.set_password(new_pw)
        db.session.commit()
        log_activity("user.change_password", "user", current_user.id)
        flash("Password changed successfully.", "success")
    return redirect(url_for("auth.profile"))


# ---------------------------------------------------------------------------
# Forgot / reset password (signed JWT token)
# ---------------------------------------------------------------------------
@auth_bp.route("/forgot-password", methods=["GET", "POST"])
@rate_limit("auth", 10, 300)
def forgot_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user:
            token = user.get_reset_token()
            reset_url = url_for("auth.reset_password", token=token, _external=True)
            current_app.logger.info("Password reset link for %s: %s", email, reset_url)
            if not current_app.config["MAIL_DISABLED"] and current_app.config["MAIL_SERVER"]:
                try:
                    _send_reset_email(user, reset_url)
                except Exception as exc:  # pragma: no cover
                    current_app.logger.error("Mail send failed: %s", exc)
            else:
                flash(
                    "Password reset link generated (console mode). Check the server logs for the link.",
                    "success",
                )
        # Always show the same message to avoid user enumeration.
        flash("If that email exists, a reset link has been sent.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html")


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = User.verify_reset_token(token)
    if user is None:
        flash("This reset link is invalid or has expired.", "error")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        new_pw = request.form.get("password") or ""
        new_pw2 = request.form.get("password2") or ""
        if not valid_password(new_pw):
            flash("Password must be at least 8 characters.", "error")
        elif new_pw != new_pw2:
            flash("Passwords do not match.", "error")
        else:
            user.set_password(new_pw)
            db.session.commit()
            log_activity("user.password_reset", "user", user.id)
            flash("Password reset. Please sign in.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", token=token)


def _send_reset_email(user, reset_url):
    import smtplib
    from email.mime.text import MIMEText

    cfg = current_app.config
    body = ("Hi %s,\n\n"
            "Use this link to reset your SAKIL CLOUD password:\n%s\n\n"
            "The link expires in 2 hours. If you did not request this, ignore it."
            % (user.username, reset_url))
    msg = MIMEText(body)
    msg["Subject"] = "SAKIL CLOUD - Password reset"
    msg["From"] = cfg["MAIL_FROM"]
    msg["To"] = user.email

    with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"]) as server:
        server.starttls()
        if cfg["MAIL_USERNAME"]:
            server.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
        server.send_message(msg)


# ---------------------------------------------------------------------------
# CSRF token endpoint for the JS client
# ---------------------------------------------------------------------------
@auth_bp.route("/csrf-token")
@login_required
def csrf_token():
    from flask_wtf.csrf import generate_csrf
    return jsonify(csrf_token=generate_csrf())
