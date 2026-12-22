# ===========================================================================
# SAKIL CLOUD HOST - Database helpers
# Initialises SQLAlchemy, creates tables and provides small helpers.
# ===========================================================================

import os
import re
from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text

from config import Config

db = SQLAlchemy()


def normalize_database_url(url: str) -> str:
    """Render exposes DATABASE_URL as postgres:// ... SQLAlchemy wants postgresql://"""
    if not url:
        return "sqlite:///sakilcloud.db"
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url


def init_db(app):
    from models import (  # noqa: F401  (import so models register with db)
        ActivityLog, AdminSetting, AppFile, Application, Deployment,
        EnvironmentVariable, GitHubConnection, User,
    )

    db.init_app(app)
    with app.app_context():
        try:
            db.create_all()
        except Exception as exc:  # concurrent workers may race; tables already exist
            from sqlalchemy.exc import OperationalError
            if isinstance(exc, OperationalError) and "already exists" in str(exc):
                db.session.rollback()
            else:
                raise
        _seed_admin(app)
        _seed_settings(app)
    return db


def _seed_admin(app):
    """Create the bootstrap admin account from env vars if no admin exists."""
    from models import User

    exists = User.query.filter(User.role == "admin").first()
    if exists:
        return

    email = app.config["ADMIN_EMAIL"].strip().lower()
    password = app.config["ADMIN_PASSWORD"]
    username = email.split("@")[0]
    admin = User(
        username=username,
        email=email,
        role="admin",
        status="active",
        approved=True,
    )
    admin.set_password(password)
    try:
        db.session.add(admin)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return
    app.logger.info("Bootstrap admin created: %s", email)


def _seed_settings(app):
    """Insert default admin settings rows (idempotent, race-safe)."""
    from models import AdminSetting

    defaults = {
        "registration_enabled": "1",
        "auto_approve_registration": "1",
        "maintenance_mode": "0",
        "default_app_limit": str(app.config["DEFAULT_APP_LIMIT"]),
        "global_announcement": "",
        "platform_name": "SAKIL BotHoster",
        "default_deploy_quota": str(app.config["DEFAULT_DEPLOY_QUOTA"]),
    }
    for key, value in defaults.items():
        try:
            if AdminSetting.get(key) is None:
                db.session.add(AdminSetting(key=key, value=value))
                db.session.commit()
        except Exception:
            db.session.rollback()


def utcnow():
    return datetime.now(timezone.utc)


def is_healthy() -> tuple:
    """Check the database connection. Returns (ok: bool, message: str)."""
    try:
        db.session.execute(text("SELECT 1"))
        return True, "Database connected"
    except Exception as exc:  # pragma: no cover - best effort
        return False, str(exc)
