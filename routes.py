# ===========================================================================
# SAKIL CLOUD HOST - Main routes
# User dashboard, hosting new applications, application management actions,
# live deployment/logs, and the admin panel. All hosting actions go through
# the real Render API and are never faked.
# ===========================================================================

import os
import threading
import time

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect,
    render_template, request, url_for,
)
from flask_login import current_user, login_required

from auth import (
    admin_required, log_activity, rate_limit, user_active_required,
)
from database import db, utcnow
from models import (
    ActivityLog, AdminSetting, Application, Deployment, EnvironmentVariable,
    User,
)
from render_api import RenderAPI, RenderError, build_service_name
import hosting

main_bp = Blueprint("main", __name__)
admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


# ===========================================================================
# Shared helpers
# ===========================================================================
def _own_app_or_404(app_id):
    app = db.session.get(Application, app_id)
    if app is None:
        abort(404)
    if not current_user.is_admin and app.owner_id != current_user.id:
        abort(403)
    return app


def _map_render_status(deploy_status, suspended):
    mapping = {
        "live": "running",
        "build_in_progress": "building",
        "update_in_progress": "building",
        "deactivated": "stopped",
        "canceled": "failed",
    }
    if suspended:
        return "stopped"
    return mapping.get(deploy_status)


def _app_entry(app):
    """Human-readable entry point for an application."""
    if app.source == "upload":
        try:
            entry = hosting.find_entry(app)
            if entry is not None:
                return entry.name
        except Exception:
            pass
        return app.start_command or "main.py"
    return app.start_command or "bot.py"


def _host_stats():
    """Live host CPU + memory usage. Reads /proc on Linux; degrades to
    os.times() when /proc is not readable (e.g. Android/Termux)."""
    def _read_cpu_proc():
        with open("/proc/stat") as f:
            parts = f.readline().split()
        vals = list(map(int, parts[1:8]))
        idle = vals[3] + vals[4]
        return sum(vals), idle

    def _read_mem():
        with open("/proc/meminfo") as f:
            data = {}
            for line in f:
                key, _, val = line.partition(":")
                data[key.strip()] = int(val.split()[0])
        total = data.get("MemTotal", 0)
        avail = data.get("MemAvailable", data.get("MemFree", 0))
        return total, avail

    cpu = 0.0
    try:
        t1, i1 = _read_cpu_proc()
        time.sleep(0.3)
        t2, i2 = _read_cpu_proc()
        dt = max(t2 - t1, 1)
        di = i2 - i1
        cpu = max(0.0, min(100.0, 100.0 * (dt - di) / dt)) if dt else 0.0
    except Exception:
        # Fallback: CPU time consumed by this process (rough load signal).
        a = os.times()
        time.sleep(0.3)
        b = os.times()
        dt = max(b.user + b.system - a.user - a.system, 0.0)
        cpu = max(0.0, min(100.0, dt / 0.3 * 100.0))

    total, avail = 0, 0
    try:
        total, avail = _read_mem()
    except Exception:
        pass
    mem = (max(0.0, min(100.0, 100.0 * (total - avail) / total))
           if total else 0.0)
    return {
        "cpu": round(cpu, 1),
        "memory": round(mem, 1),
        "mem_total_mb": total // 1024,
    }


def _sync_app_status(app, api=None):
    """Fetch live service + latest deploy status from Render and update DB."""
    if not app.render_service_id:
        return app
    api = api or RenderAPI()
    try:
        svc = api.get_service(app.render_service_id)
        app.public_url = svc.get("serviceDetails", {}).get("url") or app.public_url
        app.render_service_url = svc.get("serviceDetails", {}).get("url")

        deploy_status = (svc.get("deploy", {}) or {}).get("status")
        status = _map_render_status(deploy_status, svc.get("suspended"))
        if status:
            app.status = status

        if deploy_status == "live":
            app.build_status = "succeeded"
            app.last_deployed_at = app.last_deployed_at or utcnow()
        elif deploy_status in ("build_in_progress", "update_in_progress"):
            app.build_status = "building"
        elif deploy_status == "canceled":
            app.build_status = "failed"
    except RenderError as exc:
        if exc.status == 404:
            app.render_service_id = None
            app.status = "failed"
        current_app.logger.warning("Status sync failed for %s: %s", app.name, exc)
    db.session.commit()
    return app


# ===========================================================================
# Deployment worker (background thread, talks to Render)
# ===========================================================================
def _deploy_worker(app_id, deploy_id):
    with current_app.app_context():
        app = db.session.get(Application, app_id)
        if app is None:
            return
        deployment = Deployment.query.filter_by(
            render_deployment_id=deploy_id).first()
        try:
            api = RenderAPI()
            app.build_status = "building"
            app.status = "building"
            if deployment:
                deployment.status = "building"
            db.session.commit()

            final = None
            for _ in range(120):
                dep = api.get_deploy(app.render_service_id, deploy_id)
                status = dep.get("status")
                if deployment:
                    deployment.build_status = status
                    db.session.commit()
                if status in ("live", "deactivated", "canceled"):
                    final = dep
                    break
                time.sleep(5)

            if final is None:
                raise RenderError("Deployment did not finish within the timeout.")

            fstatus = final.get("status")
            if fstatus == "live":
                app.build_status = "succeeded"
                app.status = "running"
                app.last_deployed_at = utcnow()
                if deployment:
                    deployment.status = "succeeded"
                    deployment.finished_at = utcnow()
                log_activity(
                    "app.deploy_success", "application", app.id,
                    "Deployment %s succeeded for %s" % (deploy_id, app.name))
            else:
                app.build_status = "failed"
                app.status = "failed"
                if deployment:
                    deployment.status = "failed"
                    deployment.finished_at = utcnow()
                    try:
                        logs = api.get_deploy_logs(app.render_service_id, deploy_id)
                        deployment.error = (logs.get("logs") or logs.get("error")
                                            or "Build failed.")[-8000:]
                    except RenderError:
                        deployment.error = "Build failed (logs unavailable)."
                log_activity(
                    "app.deploy_failed", "application", app.id,
                    "Deployment %s failed for %s" % (deploy_id, app.name))
        except RenderError as exc:
            current_app.logger.error(
                "Deploy worker error for app %s: %s", app_id, exc)
            if deployment:
                deployment.status = "failed"
                deployment.error = str(exc)[-8000:]
            app.build_status = "failed"
            app.status = "failed"
        except Exception as exc:  # pragma: no cover
            current_app.logger.exception("Deploy worker crash: %s", exc)
        finally:
            try:
                db.session.commit()
            except Exception:  # pragma: no cover
                db.session.rollback()


def trigger_deployment(app, commit_id=None, commit_message=None, auto=False):
    """Create a real Render deployment and return the deployment record."""
    if not app.render_service_id:
        raise RenderError("This application has no Render service yet.")

    api = RenderAPI()
    result = api.create_deploy(app.render_service_id, commit_id=commit_id)
    render_deploy_id = result.get("id")
    if not render_deploy_id:
        raise RenderError("Render did not return a deployment id.")

    deployment = Deployment(
        application_id=app.id,
        render_deployment_id=render_deploy_id,
        commit_id=commit_id,
        commit_message=commit_message,
        status="queued",
        build_status="created",
    )
    db.session.add(deployment)
    app.last_deployment_id = render_deploy_id
    db.session.commit()

    t = threading.Thread(
        target=_deploy_worker, args=(app.id, render_deploy_id), daemon=True)
    t.start()
    return deployment


# ===========================================================================
# Dashboard
# ===========================================================================
@main_bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("auth.login"))


@main_bp.route("/dashboard")
@login_required
@user_active_required
def dashboard():
    apps = Application.query.filter_by(owner_id=current_user.id).all()
    for app in apps:
        app.entry = _app_entry(app)
    running = sum(1 for a in apps if a.status == "running")
    stopped = sum(1 for a in apps if a.status == "stopped")
    building = sum(1 for a in apps if a.status == "building")
    failed = sum(1 for a in apps if a.status == "failed")
    return render_template(
        "dashboard.html",
        apps=apps,
        stats={
            "total": len(apps),
            "running": running,
            "stopped": stopped,
            "building": building,
            "failed": failed,
        },
        host_stats=_host_stats(),
        settings={"announcement": AdminSetting.get("global_announcement", "")},
    )


# ===========================================================================
# Host new application
# ===========================================================================
def _parse_env_vars(raw):
    """Parse 'KEY=VALUE' lines (comments with # ignored)."""
    result = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            result.append({"key": key, "value": value.strip()})
    return result


@main_bp.route("/host", methods=["GET", "POST"])
@login_required
@user_active_required
def host_app():
    if request.method == "POST":
        mode = request.form.get("mode", "upload")
        if mode not in ("upload", "paste"):
            mode = "upload"
        return _host_upload()

    return render_template(
        "apps/host.html",
        app_limit=current_user.effective_app_limit(),
        apps_used=Application.query.filter_by(owner_id=current_user.id).count(),
        users=(User.query.order_by(User.username).all() if current_user.is_admin else []),
    )


def _host_upload():
    """Host an application from an uploaded Python zip / single .py file,
    or directly pasted Python source code."""
    mode = (request.form.get("mode") or "upload")
    name = (request.form.get("name") or "").strip()
    description = (request.form.get("description") or "").strip()
    entry = (request.form.get("entry") or "").strip()
    start_command = (request.form.get("start_command") or "").strip()
    build_command = (request.form.get("build_command") or "").strip()
    env_vars = _parse_env_vars(request.form.get("env_vars") or "")
    upload = request.files.get("file")
    code = (request.form.get("code") or "").strip()
    paste_req = (request.form.get("paste_requirements") or "").strip()

    owner = current_user
    if current_user.is_admin and request.form.get("owner_id"):
        try:
            target = db.session.get(User, int(request.form["owner_id"]))
            if target is not None:
                owner = target
        except (ValueError, TypeError):
            pass

    errors = []
    if not name or not 3 <= len(name) <= 60:
        errors.append("Application name must be 3-60 characters.")
    if mode == "paste":
        if not code:
            errors.append("Please paste your Python source code.")
    elif upload is None or not upload.filename:
        errors.append("Please choose a Python file or zip archive to upload.")

    limit = owner.effective_app_limit()
    owned = Application.query.filter_by(owner_id=owner.id).count()
    if owned >= limit:
        errors.append("You have reached your application limit (%d)." % limit)

    if not errors:
        app = Application(
            owner_id=owner.id,
            name=name,
            description=description,
            language="python",
            framework="upload",
            source="upload",
            start_command=start_command or entry,
            build_command=build_command,
            status="created",
            build_status="not_built",
        )
        db.session.add(app)
        db.session.flush()

        if mode == "paste":
            err = hosting.save_pasted_code(code, entry, paste_req, app.id)
        else:
            err = hosting.extract_upload(upload, app.id)
        if err:
            db.session.rollback()
            flash("Upload failed: %s" % err, "error")
            return redirect(url_for("main.host_app"))

        for item in env_vars:
            db.session.add(EnvironmentVariable(
                application_id=app.id, key=item["key"], value=item["value"]))

        db.session.commit()
        log_activity("app.upload", "application", app.id,
                     "Uploaded Python app %s" % app.name)

        if build_command or hosting.has_requirements(app):
            try:
                hosting.install_dependencies(app)
            except Exception as exc:
                flash("Dependency install failed: %s" % exc, "warning")

        err = hosting.start(app)
        if err:
            flash("Uploaded successfully but start failed: %s" % err, "warning")
        else:
            db.session.commit()
            flash("%s is running." % app.name, "success")
        db.session.commit()
        return redirect(url_for("main.app_detail", app_id=app.id))

    for err in errors:
        flash(err, "error")
    return redirect(url_for("main.host_app"))


# ===========================================================================
# Application detail + actions
# ===========================================================================
@main_bp.route("/apps/<int:app_id>")
@login_required
@user_active_required
def app_detail(app_id):
    app = _own_app_or_404(app_id)
    _sync_app_status(app)
    app.entry = _app_entry(app)
    app.requirements_exists = (
        hosting.has_requirements(app) if app.source == "upload" else False)
    deployments = Deployment.query.filter_by(
        application_id=app.id).order_by(Deployment.created_at.desc()).limit(10).all()
    env_vars = EnvironmentVariable.query.filter_by(application_id=app.id).all()
    return render_template(
        "apps/detail.html", app=app, deployments=deployments, env_vars=env_vars)


# ===========================================================================
# Public reverse proxy for hosted bots
# ===========================================================================
import requests as _requests  # noqa: E402


@main_bp.route("/p/<int:app_id>/")
@main_bp.route("/p/<int:app_id>/<path:path>")
def app_proxy(app_id, path=""):
    """Reverse-proxy requests to a hosted (uploaded/pasted) app so it gets a
    public URL on the internet (works for web apps, webhooks, Telegram Web App
    side-menu buttons, etc.)."""
    app = db.session.get(Application, app_id)
    if app is None or app.source != "upload":
        return jsonify({"error": "Application not found"}), 404

    hosting.status(app)
    if app.status != "running" or not app.local_port:
        return jsonify({"error": "Application is not running",
                        "app": app.name}), 503

    target = "http://127.0.0.1:%d" % app.local_port
    url = target + "/" + path
    if request.query_string:
        url += "?" + request.query_string.decode("utf-8")

    method = request.method
    headers = {
        "User-Agent": request.headers.get("User-Agent", ""),
        "Accept": request.headers.get("Accept", ""),
        "Accept-Language": request.headers.get("Accept-Language", ""),
        "Content-Type": request.headers.get("Content-Type", ""),
        "X-Forwarded-For": request.headers.get("X-Forwarded-For", ""),
    }
    try:
        resp = _requests.request(
            method, url, headers=headers,
            data=request.get_data() if method in ("POST", "PUT", "PATCH",
                                                  "DELETE") else None,
            timeout=120, stream=True)
    except _requests.RequestException as exc:
        return jsonify({"error": "Proxy error: %s" % exc}), 502

    from flask import Response
    excluded = {"content-encoding", "transfer-encoding", "connection",
                "content-length"}
    pass_headers = {k: v for k, v in resp.headers.items()
                    if k.lower() not in excluded}
    return Response(resp.raw.read(),
                    status=resp.status_code,
                    headers=pass_headers)


@main_bp.route("/apps/<int:app_id>/start", methods=["POST"])
@login_required
@user_active_required
def app_start(app_id):
    app = _own_app_or_404(app_id)
    if app.source == "upload":
        err = hosting.start(app)
        if err:
            flash("Could not start: %s" % err, "error")
        else:
            db.session.commit()
            log_activity("app.start", "application", app.id)
            flash("%s is running." % app.name, "success")
        return redirect(url_for("main.app_detail", app_id=app.id))

    if app.status == "stopped":
        try:
            trigger_deployment(app)
            log_activity("app.start", "application", app.id)
            flash("Deployment triggered to start %s." % app.name, "success")
        except (RenderError, Exception) as exc:
            flash("Could not start: %s" % exc, "error")
    else:
        flash("Application is not stopped.", "warning")
    return redirect(url_for("main.app_detail", app_id=app.id))


@main_bp.route("/apps/<int:app_id>/stop", methods=["POST"])
@login_required
@user_active_required
def app_stop(app_id):
    app = _own_app_or_404(app_id)
    if app.source == "upload":
        hosting.stop(app)
        db.session.commit()
        log_activity("app.stop", "application", app.id)
        flash("%s stopped." % app.name, "success")
        return redirect(url_for("main.app_detail", app_id=app.id))

    app.status = "stopped"
    db.session.commit()
    log_activity("app.stop", "application", app.id)
    flash("%s stopped." % app.name, "success")
    return redirect(url_for("main.app_detail", app_id=app.id))


@main_bp.route("/apps/<int:app_id>/restart", methods=["POST"])
@login_required
@user_active_required
def app_restart(app_id):
    app = _own_app_or_404(app_id)
    if app.source == "upload":
        err = hosting.restart(app)
        if err:
            flash("Restart failed: %s" % err, "error")
        else:
            db.session.commit()
            log_activity("app.restart", "application", app.id)
            flash("%s restarted." % app.name, "success")
        return redirect(url_for("main.app_detail", app_id=app.id))

    if not app.render_service_id:
        flash("No Render service exists for this application.", "error")
        return redirect(url_for("main.app_detail", app_id=app.id))
    try:
        RenderAPI().restart_service(app.render_service_id)
        log_activity("app.restart", "application", app.id)
        flash("%s is restarting." % app.name, "success")
    except RenderError as exc:
        flash("Restart failed: %s" % exc, "error")
    return redirect(url_for("main.app_detail", app_id=app.id))


@main_bp.route("/apps/<int:app_id>/redeploy", methods=["POST"])
@login_required
@user_active_required
def app_redeploy(app_id):
    app = _own_app_or_404(app_id)
    if app.source == "upload":
        # Re-deploy = re-run the existing uploaded code.
        err = hosting.restart(app)
        if err:
            flash("Redeploy failed: %s" % err, "error")
        else:
            db.session.commit()
            log_activity("app.redeploy", "application", app.id)
            flash("%s redeployed." % app.name, "success")
        return redirect(url_for("main.app_detail", app_id=app.id))

    try:
        trigger_deployment(app)
        log_activity("app.redeploy", "application", app.id)
        flash("Redeployment triggered for %s." % app.name, "success")
    except (RenderError, Exception) as exc:
        flash("Redeploy failed: %s" % exc, "error")
    return redirect(url_for("main.app_detail", app_id=app.id))


@main_bp.route("/apps/<int:app_id>/delete", methods=["POST"])
@login_required
@user_active_required
def app_delete(app_id):
    app = _own_app_or_404(app_id)
    confirm = (request.form.get("confirm") or "").strip()
    if confirm != app.name:
        flash("Confirmation name did not match. Application not deleted.", "error")
        return redirect(url_for("main.app_detail", app_id=app.id))

    if app.source == "upload":
        hosting.delete(app)
        log_activity("app.delete", "application", app.id, "Deleted %s" % app.name)
        db.session.delete(app)
        db.session.commit()
        flash("%s was deleted." % app.name, "success")
        return redirect(url_for("main.dashboard"))

    if app.render_service_id:
        try:
            RenderAPI().delete_service(app.render_service_id)
        except RenderError as exc:
            flash("Render service deletion failed: %s" % exc, "error")
            return redirect(url_for("main.app_detail", app_id=app.id))

    log_activity("app.delete", "application", app.id, "Deleted %s" % app.name)
    db.session.delete(app)
    db.session.commit()
    flash("%s was deleted." % app.name, "success")
    return redirect(url_for("main.dashboard"))


# ===========================================================================
# Logs
# ===========================================================================
@main_bp.route("/apps/<int:app_id>/logs")
@login_required
@user_active_required
def app_logs(app_id):
    app = _own_app_or_404(app_id)
    if app.source == "upload":
        logs = hosting.read_logs(app)
        return render_template(
            "apps/logs.html", app=app, logs=logs, error=None,
            deployments=[], active_deployment=None)

    deployment_id = request.args.get("deployment") or app.last_deployment_id
    logs = ""
    error = None
    if app.render_service_id and deployment_id:
        try:
            data = RenderAPI().get_deploy_logs(app.render_service_id, deployment_id)
            logs = data.get("logs") or data.get("error") or ""
        except RenderError as exc:
            error = str(exc)
    deployments = Deployment.query.filter_by(
        application_id=app.id).order_by(Deployment.created_at.desc()).limit(10).all()
    return render_template(
        "apps/logs.html", app=app, logs=logs, error=error,
        deployments=deployments, active_deployment=deployment_id)


# ===========================================================================
# Environment variables
# ===========================================================================
@main_bp.route("/apps/<int:app_id>/env", methods=["GET", "POST"])
@login_required
@user_active_required
def app_env(app_id):
    app = _own_app_or_404(app_id)
    if request.method == "POST":
        action = request.form.get("action")
        key = (request.form.get("key") or "").strip()
        value = request.form.get("value") or ""
        var_id = request.form.get("var_id")

        if action == "add":
            if not key:
                flash("Variable key is required.", "error")
            elif EnvironmentVariable.query.filter_by(
                    application_id=app.id, key=key).first():
                flash("Variable %s already exists. Delete and re-add to update." % key,
                      "error")
            else:
                db.session.add(EnvironmentVariable(
                    application_id=app.id, key=key, value=value))
                db.session.commit()
                _push_env_var_to_render(app, key, value)
                log_activity("app.env_add", "application", app.id, key)
                flash("Environment variable added.", "success")
        elif action == "delete":
            var = db.session.get(EnvironmentVariable, int(var_id or 0))
            if var and var.application_id == app.id:
                db.session.delete(var)
                db.session.commit()
                log_activity("app.env_delete", "application", app.id, key)
                flash("Environment variable removed.", "success")
        elif action == "update":
            var = db.session.get(EnvironmentVariable, int(var_id or 0))
            if var and var.application_id == app.id:
                var.value = value
                db.session.commit()
                _push_env_var_to_render(app, var.key, value)
                log_activity("app.env_update", "application", app.id, var.key)
                flash("Environment variable updated.", "success")
        return redirect(url_for("main.app_env", app_id=app.id))

    env_vars = EnvironmentVariable.query.filter_by(application_id=app.id).all()
    return render_template("apps/env.html", app=app, env_vars=env_vars)


def _push_env_var_to_render(app, key, value):
    if not app.render_service_id:
        return
    try:
        api = RenderAPI()
        existing = api.list_env_vars(app.render_service_id)
        target = next((e for e in existing if e.get("envVarKey") == key), None)
        if target:
            api._request(
                "PUT",
                "/services/%s/envvars/%s" % (app.render_service_id, target.get("id")),
                json={"value": value})
        else:
            api.set_env_vars(app.render_service_id, [{"key": key, "value": value}])
    except RenderError as exc:
        flash("Render env var update failed: %s" % exc, "error")


# ===========================================================================
# JSON API endpoints used by the frontend
# ===========================================================================
@main_bp.route("/api/apps/<int:app_id>/status")
@login_required
def api_app_status(app_id):
    app = _own_app_or_404(app_id)
    if app.source == "upload":
        hosting.status(app)
        db.session.commit()
    else:
        _sync_app_status(app)
    return jsonify({
        "status": app.status,
        "build_status": app.build_status,
        "public_url": app.public_url,
        "last_deployed_at": app.last_deployed_at.isoformat()
        if app.last_deployed_at else None,
        "last_deployment_id": app.last_deployment_id,
    })


@main_bp.route("/api/apps/<int:app_id>/deployments")
@login_required
def api_app_deployments(app_id):
    app = _own_app_or_404(app_id)
    deployments = Deployment.query.filter_by(
        application_id=app.id).order_by(Deployment.created_at.desc()).limit(10).all()
    return jsonify({"deployments": [
        {
            "id": d.id,
            "render_deployment_id": d.render_deployment_id,
            "status": d.status,
            "build_status": d.build_status,
            "commit_message": d.commit_message,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "finished_at": d.finished_at.isoformat() if d.finished_at else None,
        }
        for d in deployments
    ]})


@main_bp.route("/api/host/stats")
@login_required
def api_host_stats():
    return jsonify(_host_stats())


@main_bp.route("/api/dashboard/stats")
@login_required
def api_dashboard_stats():
    apps = Application.query.filter_by(owner_id=current_user.id).all()
    running = sum(1 for a in apps if a.status == "running")
    stopped = sum(1 for a in apps if a.status == "stopped")
    building = sum(1 for a in apps if a.status == "building")
    return jsonify({
        "total": len(apps),
        "running": running,
        "stopped": stopped,
        "building": building,
        "failed": len(apps) - running - stopped - building,
    })


# ===========================================================================
# Admin panel
# ===========================================================================
def _admin_stats():
    users = User.query.count()
    active_users = User.query.filter_by(status="active", approved=True).count()
    pending_users = User.query.filter_by(approved=False).count()
    apps = Application.query.count()
    running_apps = Application.query.filter_by(status="running").count()
    stopped_apps = Application.query.filter_by(status="stopped").count()
    total_deploys = Deployment.query.count()
    return {
        "users": users,
        "active_users": active_users,
        "pending_users": pending_users,
        "apps": apps,
        "running_apps": running_apps,
        "stopped_apps": stopped_apps,
        "total_deploys": total_deploys,
    }


@admin_bp.route("/")
@admin_required
def panel():
    stats = _admin_stats()
    recent_activity = ActivityLog.query.order_by(
        ActivityLog.created_at.desc()).limit(20).all()
    recent_apps = Application.query.order_by(
        Application.created_at.desc()).limit(10).all()
    return render_template(
        "admin/panel.html", stats=stats,
        recent_activity=recent_activity, recent_apps=recent_apps)


@admin_bp.route("/users")
@admin_required
def users():
    users_list = User.query.order_by(User.created_at.desc()).all()
    return render_template("admin/users.html", users=users_list)


@admin_bp.route("/users/<int:user_id>/<action>", methods=["POST"])
@admin_required
def user_action(user_id, action):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if user.id == current_user.id and action in ("delete", "suspend"):
        flash("You cannot %s your own account." % action, "error")
        return redirect(url_for("admin.users"))

    if action == "approve":
        user.approved = True
        user.status = "active"
        flash("%s approved." % user.username, "success")
    elif action == "suspend":
        user.status = "suspended"
        flash("%s suspended." % user.username, "success")
    elif action == "activate":
        user.status = "active"
        user.approved = True
        flash("%s activated." % user.username, "success")
    elif action == "delete":
        log_activity("admin.delete_user", "user", user.id,
                     "Deleted %s" % user.username)
        db.session.delete(user)
        db.session.commit()
        flash("%s deleted." % user.username, "success")
        return redirect(url_for("admin.users"))
    else:
        flash("Unknown action.", "error")
        return redirect(url_for("admin.users"))

    log_activity("admin.user_%s" % action, "user", user.id)
    db.session.commit()
    return redirect(url_for("admin.users"))


@admin_bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        AdminSetting.set("registration_enabled",
                         "1" if request.form.get("registration_enabled") else "0")
        AdminSetting.set("auto_approve_registration",
                         "1" if request.form.get("auto_approve_registration") else "0")
        AdminSetting.set("maintenance_mode",
                         "1" if request.form.get("maintenance_mode") else "0")
        AdminSetting.set("default_app_limit",
                         (request.form.get("default_app_limit") or "5").strip())
        AdminSetting.set("default_deploy_quota",
                         (request.form.get("default_deploy_quota") or "50").strip())
        AdminSetting.set("github_webhook_secret",
                         (request.form.get("github_webhook_secret") or "").strip())
        AdminSetting.set("global_announcement",
                         (request.form.get("global_announcement") or "").strip())
        log_activity("admin.update_settings")
        flash("Settings saved.", "success")
        return redirect(url_for("admin.settings"))

    return render_template(
        "admin/settings.html",
        reg_enabled=AdminSetting.get("registration_enabled", "1") == "1",
        auto_approve=AdminSetting.get("auto_approve_registration", "1") == "1",
        maintenance=AdminSetting.get("maintenance_mode", "0") == "1",
        default_app_limit=AdminSetting.get("default_app_limit", "5"),
        default_deploy_quota=AdminSetting.get("default_deploy_quota", "50"),
        announcement=AdminSetting.get("global_announcement", ""),
    )


@admin_bp.route("/activity")
@admin_required
def activity():
    logs = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(200).all()
    return render_template("admin/activity.html", logs=logs)


@admin_bp.route("/system")
@admin_required
def system():
    from database import is_healthy
    db_ok, db_msg = is_healthy()
    render_key = bool(current_app.config.get("RENDER_API_KEY"))
    return render_template(
        "admin/system.html",
        db_ok=db_ok, db_msg=db_msg,
        render_key=render_key,
        stats=_admin_stats(),
    )


# ===========================================================================
# Misc
# ===========================================================================
@main_bp.route("/about")
@login_required
def about():
    return render_template("about.html")
