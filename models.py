# ===========================================================================
# SAKIL CLOUD HOST - Database models
# Users / Applications / Deployments / Environment Variables /
# Admin Settings / Activity Logs / GitHub Connections
# ===========================================================================

from datetime import datetime, timedelta

import jwt
from flask import current_app
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from database import db, utcnow


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="user")
    status = db.Column(db.String(20), nullable=False, default="pending")
    approved = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)
    app_limit = db.Column(db.Integer, nullable=True)
    deploy_quota = db.Column(db.Integer, nullable=True)

    github_connection = db.relationship(
        "GitHubConnection", back_populates="user", uselist=False,
        cascade="all, delete-orphan")
    applications = db.relationship(
        "Application", back_populates="owner", cascade="all, delete-orphan",
        lazy="dynamic")

    def set_password(self, raw):
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw):
        return check_password_hash(self.password_hash, raw)

    def get_reset_token(self, expires_hours=2):
        payload = {
            "sub": str(self.id),
            "purpose": "password_reset",
            "exp": datetime.now() + timedelta(hours=expires_hours),
        }
        return jwt.encode(payload, current_app.config["SECRET_KEY"], algorithm="HS256")

    @staticmethod
    def verify_reset_token(token):
        try:
            data = jwt.decode(
                token, current_app.config["SECRET_KEY"], algorithms=["HS256"])
            if data.get("purpose") != "password_reset":
                return None
            return User.query.get(int(data["sub"]))
        except (jwt.ExpiredSignatureError, jwt.InvalidTokenError, TypeError, ValueError):
            return None

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_active(self):
        return self.status == "active" and self.approved

    @property
    def is_suspended(self):
        return self.status == "suspended"

    def effective_app_limit(self):
        if self.app_limit is not None:
            return self.app_limit
        return int(AdminSetting.get("default_app_limit")
                   or current_app.config["DEFAULT_APP_LIMIT"])

    def effective_deploy_quota(self):
        if self.deploy_quota is not None:
            return self.deploy_quota
        return int(AdminSetting.get("default_deploy_quota")
                   or current_app.config["DEFAULT_DEPLOY_QUOTA"])

    def __repr__(self):
        return "<User %s>" % self.username


class GitHubConnection(db.Model):
    __tablename__ = "github_connections"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    github_username = db.Column(db.String(255), nullable=True)
    github_uid = db.Column(db.String(60), nullable=True)
    access_token = db.Column(db.Text, nullable=False)
    token_type = db.Column(db.String(30), default="bearer")
    scope = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="github_connection")

    def __repr__(self):
        return "<GitHubConnection %s>" % self.github_username


class Application(db.Model):
    __tablename__ = "applications"

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(60), nullable=False, index=True)
    description = db.Column(db.Text, nullable=True)
    language = db.Column(db.String(20), nullable=False)
    framework = db.Column(db.String(30), nullable=True)
    source = db.Column(db.String(20), nullable=False, default="github")  # github | upload
    repo_url = db.Column(db.String(500), nullable=True)
    repo_full_name = db.Column(db.String(300), nullable=True)
    branch = db.Column(db.String(200), nullable=True, default="main")
    build_command = db.Column(db.String(500), nullable=True)
    start_command = db.Column(db.String(500), nullable=True)
    local_pid = db.Column(db.Integer, nullable=True)
    local_port = db.Column(db.Integer, nullable=True)
    render_service_id = db.Column(db.String(100), nullable=True, index=True)
    render_service_url = db.Column(db.String(500), nullable=True)
    public_url = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="created")
    build_status = db.Column(db.String(20), nullable=False, default="not_built")
    last_deployment_id = db.Column(db.String(100), nullable=True)
    last_deployed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    owner = db.relationship("User", back_populates="applications")
    deployments = db.relationship(
        "Deployment", back_populates="application",
        cascade="all, delete-orphan", order_by="desc(Deployment.created_at)")
    env_vars = db.relationship(
        "EnvironmentVariable", back_populates="application",
        cascade="all, delete-orphan")
    app_files = db.relationship(
        "AppFile", back_populates="application",
        cascade="all, delete-orphan")

    @property
    def is_running(self):
        return self.status == "running"

    def __repr__(self):
        return "<Application %s>" % self.name


class Deployment(db.Model):
    __tablename__ = "deployments"

    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(
        db.Integer, db.ForeignKey("applications.id"), nullable=False)
    render_deployment_id = db.Column(db.String(100), nullable=True, index=True)
    commit_id = db.Column(db.String(100), nullable=True)
    commit_message = db.Column(db.String(300), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="queued")
    build_status = db.Column(db.String(20), nullable=True)
    runtime_status = db.Column(db.String(20), nullable=True)
    error = db.Column(db.Text, nullable=True)
    logs = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)

    application = db.relationship("Application", back_populates="deployments")

    def __repr__(self):
        return "<Deployment #%s %s>" % (self.id, self.status)


class EnvironmentVariable(db.Model):
    __tablename__ = "environment_variables"
    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(
        db.Integer, db.ForeignKey("applications.id"), nullable=False)
    key = db.Column(db.String(255), nullable=False)
    value = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    application = db.relationship("Application", back_populates="env_vars")

    __table_args__ = (
        db.UniqueConstraint("application_id", "key", name="uq_env_app_key"),
    )

    def __repr__(self):
        return "<EnvVar %s>" % self.key


class AppFile(db.Model):
    """Persists an uploaded/pasted bot's files in the database so they
    survive container restarts / free-tier sleeps (ephemeral disk)."""
    __tablename__ = "app_files"

    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(
        db.Integer, db.ForeignKey("applications.id"), nullable=False, index=True)
    path = db.Column(db.String(500), nullable=False)
    content = db.Column(db.LargeBinary, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow)

    application = db.relationship("Application", back_populates="app_files")

    __table_args__ = (
        db.UniqueConstraint("application_id", "path", name="uq_appfile_path"),
    )

    def __repr__(self):
        return "<AppFile %s:%s>" % (self.application_id, self.path)


class AdminSetting(db.Model):
    __tablename__ = "admin_settings"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True, nullable=False)
    value = db.Column(db.Text, nullable=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    @staticmethod
    def get(key, default=None):
        row = AdminSetting.query.filter_by(key=key).first()
        return row.value if row else default

    @staticmethod
    def set(key, value):
        row = AdminSetting.query.filter_by(key=key).first()
        if row:
            row.value = value
        else:
            db.session.add(AdminSetting(key=key, value=value))
        db.session.commit()

    def __repr__(self):
        return "<Setting %s>" % self.key


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    action = db.Column(db.String(100), nullable=False)
    entity_type = db.Column(db.String(50), nullable=True)
    entity_id = db.Column(db.String(100), nullable=True)
    detail = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(60), nullable=True)
    user_agent = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, index=True)

    def __repr__(self):
        return "<ActivityLog %s>" % self.action
