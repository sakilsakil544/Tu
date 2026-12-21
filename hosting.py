# ===========================================================================
# SAKIL CLOUD HOST - Local Python hosting (file upload apps)
# Runs uploaded Python code in its own directory + process + port, fully
# isolated from the dashboard server. Logs are captured to files.
# ===========================================================================

import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from flask import current_app

ALLOWED_EXT = {".py", ".zip", ".txt", ".md", ".json", ".html", ".css", ".js",
               ".toml", ".cfg", ".ini", ".env", ".sh", ".sql"}

ENTRY_FILES = ["app.py", "main.py", "server.py", "run.py", "wsgi.py", "index.py"]


def uploads_root():
    return Path(current_app.instance_path) / "uploads"


def app_dir(app_id):
    return uploads_root() / str(app_id)


def app_log_file(app_id):
    return app_dir(app_id) / "app.log"


# ---------------------------------------------------------------------------
# Upload / extraction
# ---------------------------------------------------------------------------
def _sanitize_filename(name):
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return name


def save_pasted_code(code, entry, requirements, app_id):
    """Save pasted Python source (and optional requirements) for an app.
    Returns (error_message | None)."""
    root = app_dir(app_id)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    fname = _sanitize_filename(entry) if entry else "main.py"
    if not fname.endswith(".py"):
        fname += ".py"
    (root / fname).write_text(code, encoding="utf-8")
    if requirements and requirements.strip():
        (root / "requirements.txt").write_text(
            requirements.strip() + "\n", encoding="utf-8")
    return None


def extract_upload(upload, app_id):
    """Extract an uploaded .zip or store a single .py file for an app.
    Returns (error_message | None)."""
    root = app_dir(app_id)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)

    fname = _sanitize_filename(upload.filename)
    if not fname.endswith(".zip"):
        if not fname.endswith(".py"):
            return "Only .zip archives or single .py files are supported."
        upload.save(str(root / "app.py"))
        return None

    zip_path = root / "upload.zip"
    upload.save(str(zip_path))
    try:
        with zipfile.ZipFile(zip_path) as zf:
            # Prevent zip-slip: reject members that escape the target dir.
            for member in zf.namelist():
                target = (root / member).resolve()
                if not str(target).startswith(str(root.resolve())):
                    return "Archive contains unsafe paths."
            zf.extractall(root)
    except zipfile.BadZipFile:
        return "Invalid zip archive."
    finally:
        try:
            zip_path.unlink()
        except OSError:
            pass
    return None


def find_entry(app):
    root = app_dir(app.id)
    if not root.exists():
        return None
    if app.start_command:
        cmd = app.start_command.strip()
        if cmd.endswith(".py"):
            candidate = root / cmd
            if candidate.exists():
                return candidate
    for name in ENTRY_FILES:
        candidate = root / name
        if candidate.exists():
            return candidate
    # Walk one level deep (ignore venv/deps).
    for child in sorted(root.iterdir()):
        if child.is_file() and child.suffix == ".py" and child.name != "app.log":
            return child
    return None


def has_requirements(app):
    return (app_dir(app.id) / "requirements.txt").exists()


def venv_python(app):
    return app_dir(app.id) / ".venv" / "bin" / "python"


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------
def _free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _is_alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False


def _run(cmd, cwd, timeout=600):
    """Run a build command (e.g. pip install) capturing output to app.log."""
    log_path = app_log_file(cwd.name)
    with open(log_path, "a") as log:
        log.write("\n$ %s\n" % " ".join(cmd))
        log.flush()
        try:
            subprocess.run(cmd, cwd=str(cwd), stdout=log, stderr=log,
                           timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            pass


def install_dependencies(app):
    """Create a venv and install requirements.txt if present."""
    root = app_dir(app.id)
    if not has_requirements(app):
        return
    py = venv_python(app)
    if not py.exists():
        _run([sys.executable, "-m", "venv", str(root / ".venv")], root)
    _run([str(py), "-m", "pip", "install", "-r", "requirements.txt"], root)


def start(app):
    """Start the uploaded app in its own process on a free port."""
    root = app_dir(app.id)
    entry = find_entry(app)
    if entry is None:
        return "No entry point found (looked for %s)." % ", ".join(ENTRY_FILES)

    stop(app)

    port = _free_port()
    python = str(venv_python(app)) if venv_python(app).exists() else sys.executable
    log_path = app_log_file(app.id)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["PORT"] = str(port)
    env["SAKIL_APP_ID"] = str(app.id)
    env["PYTHONUNBUFFERED"] = "1"
    # Never let dashboard/debug settings leak into the hosted app: debug +
    # reloader breaks Werkzeug subprocesses on some platforms.
    for key in ("FLASK_DEBUG", "FLASK_RUN_RELOAD", "WERKZEUG_RUN_MAIN",
                "FLASK_ENV", "FLASK_RUN_PORT", "FLASK_RUN_HOST"):
        env.pop(key, None)
    # Inject the application's own environment variables.
    try:
        for ev in app.env_vars:
            env[ev.key] = ev.value
    except Exception:
        pass

    with open(log_path, "w") as log:
        log.write("Starting %s on port %d\n" % (entry.name, port))
        log.flush()
        proc = subprocess.Popen(
            [python, str(entry)],
            cwd=str(root),
            env=env,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )

    # Wait up to 8s for the process to stay alive and the port to open.
    for _ in range(16):
        if proc.poll() is not None:
            break
        if _port_open(port):
            break
        time.sleep(0.5)

    if proc.poll() is not None:
        return "Application exited during startup (see logs)."
    if not _port_open(port):
        # Process alive but not listening yet; still mark running.
        pass

    app.local_pid = proc.pid
    app.local_port = port
    app.status = "running"
    app.build_status = "succeeded"
    base = (current_app.config.get("BASE_URL") or "").rstrip("/")
    app.public_url = "%s/p/%d/" % (base, app.id)
    return None


def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def stop(app):
    pid = app.local_pid
    if pid and _is_alive(pid):
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        time.sleep(0.6)
        if _is_alive(pid):
            try:
                os.killpg(os.getpgid(pid), signal.SIGKILL)
            except (OSError, ProcessLookupError):
                pass
    app.local_pid = None
    app.status = "stopped"
    return None


def restart(app):
    stop(app)
    return start(app)


def status(app):
    if app.status == "running" and not _is_alive(app.local_pid):
        app.status = "stopped"
        app.local_pid = None
    return app.status


def read_logs(app, tail=200):
    log = app_log_file(app.id)
    if not log.exists():
        return ""
    lines = log.read_text(errors="replace").splitlines()
    return "\n".join(lines[-tail:])


def delete(app):
    stop(app)
    root = app_dir(app.id)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
