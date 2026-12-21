# ===========================================================================
# SAKIL CLOUD HOST - Configuration
# Reads all settings from environment variables / .env file.
# Never put real secrets here.
# ===========================================================================

import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # --- Core --------------------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-me-in-production-sakil-cloud")
    DEBUG = os.environ.get("FLASK_DEBUG", "0") == "1"
    TESTING = os.environ.get("FLASK_TESTING", "0") == "1"

    # --- Database -----------------------------------------------------------
    # PostgreSQL in production (Render), SQLite fallback for local dev.
    DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///sakilcloud.db")
    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 300}

    # --- Session / CSRF -----------------------------------------------------
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
    WTF_CSRF_TIME_LIMIT = 3600
    WTF_CSRF_SSL_STRICT = False

    # --- Rate limiting (simple in-memory token bucket) -----------------------
    RATE_LIMIT_ENABLED = True
    RATE_LIMIT_DEFAULT = (60, 60)   # (requests, seconds) for authenticated users
    RATE_LIMIT_AUTH = (15, 60)      # login / register attempts
    RATE_LIMIT_API = (120, 60)

    # --- Base URL (used to build app URLs shown in the dashboard) ------------
    BASE_URL = os.environ.get("BASE_URL", "http://localhost:5000")
    BASE_HOST = os.environ.get("BASE_HOST", "127.0.0.1")

    # --- Uploads --------------------------------------------------------------
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB", "25")) * 1024 * 1024

    # --- GitHub OAuth --------------------------------------------------------
    GITHUB_CLIENT_ID = os.environ.get("GITHUB_CLIENT_ID", "")
    GITHUB_CLIENT_SECRET = os.environ.get("GITHUB_CLIENT_SECRET", "")
    GITHUB_REDIRECT_URI = os.environ.get("GITHUB_REDIRECT_URI", "")
    GITHUB_OAUTH_URL = "https://github.com/login/oauth/authorize"
    GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
    GITHUB_API_URL = "https://api.github.com"

    # --- Render API ----------------------------------------------------------
    RENDER_API_KEY = os.environ.get("RENDER_API_KEY", "")
    RENDER_OWNER_ID = os.environ.get("RENDER_OWNER_ID", "")  # team/workspace id
    RENDER_API_URL = "https://api.render.com/v1"
    RENDER_OWNER_TYPE = os.environ.get("RENDER_OWNER_TYPE", "user")

    # --- Limits ----------------------------------------------------------------
    DEFAULT_APP_LIMIT = int(os.environ.get("DEFAULT_APP_LIMIT", "5"))
    MAX_ENV_VARS_PER_APP = int(os.environ.get("MAX_ENV_VARS_PER_APP", "30"))
    MAX_APP_NAME_LEN = 40
    DEFAULT_DEPLOY_QUOTA = int(os.environ.get("DEFAULT_DEPLOY_QUOTA", "50"))

    # --- Mail (for forgot-password token emails; STDOUT in dev) ----------------
    MAIL_DISABLED = os.environ.get("MAIL_DISABLED", "1") == "1"
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_FROM = os.environ.get("MAIL_FROM", "no-reply@sakilcloud.com")

    # --- Admin bootstrap -------------------------------------------------------
    ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@sakilcloud.com")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@12345")

    @staticmethod
    def is_sqlite():
        return Config.SQLALCHEMY_DATABASE_URI.startswith("sqlite")
