# ===========================================================================
# SAKIL CLOUD HOST - Application entry point
# Flask application factory + error handlers + context processors.
# ===========================================================================

import os
import threading
import time

from flask import Flask, jsonify, render_template, request
from flask_migrate import Migrate
from flask_wtf import CSRFProtect
from werkzeug.exceptions import HTTPException

from auth import auth_bp, login_manager
from config import Config
from database import init_db
from routes import admin_bp, main_bp

migrate = Migrate()
csrf = CSRFProtect()


def create_app(config_object=None):
    app = Flask(__name__)
    app.config.from_object(config_object or Config)

    csrf.init_app(app)
    login_manager.init_app(app)

    # --- database ------------------------------------------------------------
    from database import normalize_database_url
    app.config["SQLALCHEMY_DATABASE_URI"] = normalize_database_url(
        app.config["SQLALCHEMY_DATABASE_URI"])
    init_db(app)
    migrate.init_app(app)

    # --- blueprints -----------------------------------------------------------
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)

    # --- template context ----------------------------------------------------
    @app.context_processor
    def inject_globals():
        from models import AdminSetting
        return {
            "platform_name": AdminSetting.get("platform_name", "W8BotHoster"),
            "announcement": AdminSetting.get("global_announcement", ""),
        }

    # --- security headers -----------------------------------------------------
    @app.after_request
    def add_security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp

    # --- error handlers --------------------------------------------------------
    def _json_or_page(payload, status, template):
        if request.path.startswith("/api/"):
            return jsonify(payload), status
        return render_template(template), status

    @app.errorhandler(403)
    def forbidden(e):
        return _json_or_page({"error": "Forbidden"}, 403, "errors/403.html")

    @app.errorhandler(404)
    def not_found(e):
        return _json_or_page({"error": "Not found"}, 404, "errors/404.html")

    @app.errorhandler(500)
    def server_error(e):
        return _json_or_page({"error": "Internal server error"}, 500, "errors/500.html")

    @app.errorhandler(429)
    def too_many(e):
        return _json_or_page({"error": "Too many requests"}, 429, "errors/429.html")

    @app.errorhandler(413)
    def too_large(e):
        return _json_or_page({"error": "Upload too large"}, 413, "errors/429.html")

    @app.errorhandler(HTTPException)
    def handle_http(e):
        return e

    return app


def _supervisor_loop(app):
    """Watch hosted (uploaded/pasted) apps and restart any that died.
    Runs in a background thread; uses a file lock so only one gunicorn
    worker acts at a time (cross-process safe)."""
    import fcntl

    from database import db
    from hosting import start, status
    from models import Application

    lock_path = os.path.join(app.instance_path, "supervisor.lock")
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)

    import requests as _rq
    last_ping = 0.0

    while True:
        time.sleep(10)
        # Self keep-alive so a free-tier instance (which sleeps after ~15 min
        # of inactivity) stays awake: hit our own public URL periodically.
        now = time.time()
        if now - last_ping > 240:
            last_ping = now
            base = (app.config.get("BASE_URL") or "").rstrip("/")
            if base:
                try:
                    _rq.get(base, timeout=4,
                            headers={"User-Agent": "sakil-keepalive/1.0"})
                except Exception:
                    pass
        try:
            lock = open(lock_path, "w")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError):
            continue  # another worker already supervising
        try:
            with app.app_context():
                apps = Application.query.filter_by(source="upload").all()
                for a in apps:
                    if a.status == "running" and status(a) != "running":
                        err = start(a)
                        if err:
                            app.logger.warning(
                                "Supervisor restart failed for %s: %s", a.name, err)
                db.session.commit()
        except Exception as exc:
            app.logger.warning("Supervisor pass failed: %s", exc)
        finally:
            try:
                fcntl.flock(lock, fcntl.LOCK_UN)
                lock.close()
            except Exception:
                pass


def _start_supervisor(app):
    if app.config.get("TESTING") or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        return
    t = threading.Thread(target=_supervisor_loop, args=(app,), daemon=True)
    t.start()


app = create_app()
_start_supervisor(app)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=app.config["DEBUG"])
