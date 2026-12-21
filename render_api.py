# ===========================================================================
# SAKIL CLOUD HOST - Render.com API client
# Every hosting action (create service, deploy, status, restart, logs,
# env vars, delete) talks to the real Render API. The API key lives only in
# server-side environment variables.
# ===========================================================================

import re
import time

import requests
from flask import current_app


class RenderError(Exception):
    """Raised when Render rejects an operation. `status` holds HTTP code."""

    def __init__(self, message, status=None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload


class RenderAPI:
    def __init__(self, api_key=None):
        self.api_key = api_key or current_app.config.get("RENDER_API_KEY", "")
        self.base = current_app.config.get("RENDER_API_URL")
        self._last_request = 0.0
        self._min_interval = 0.7  # gentle throttle to respect rate limits

    # ------------------------------------------------------------------
    # low-level
    # ------------------------------------------------------------------
    def _request(self, method, path, **kwargs):
        if not self.api_key:
            raise RenderError(
                "Render API key is not configured on the server.", 500)

        now = time.time()
        wait = self._min_interval - (now - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.time()

        url = self.base + path
        headers = {
            "Authorization": "Bearer %s" % self.api_key,
            "Accept": "application/json",
        }
        if method in ("POST", "PUT", "PATCH"):
            headers["Content-Type"] = "application/json"

        resp = requests.request(method, url, headers=headers, timeout=30, **kwargs)
        try:
            data = resp.json() if resp.content else None
        except ValueError:
            data = None

        if resp.status_code >= 400:
            message = self._extract_error(data, resp)
            raise RenderError(message, resp.status_code, data)
        return data

    @staticmethod
    def _extract_error(data, resp):
        if isinstance(data, dict):
            if data.get("message"):
                return data["message"]
            if data.get("error"):
                return str(data["error"])
        return "Render API error (HTTP %d)" % resp.status_code

    # ------------------------------------------------------------------
    # owner
    # ------------------------------------------------------------------
    def default_owner_id(self):
        owner = current_app.config.get("RENDER_OWNER_ID", "")
        if owner:
            return owner
        data = self._request("GET", "/owner")
        owner = data.get("id") or data.get("userId")
        if not owner:
            raise RenderError("Could not determine Render owner id.", 500)
        return owner

    # ------------------------------------------------------------------
    # services
    # ------------------------------------------------------------------
    def list_services(self):
        owner = current_app.config.get("RENDER_OWNER_ID", "")
        path = "/services?limit=50"
        if owner:
            path += "&ownerId=" + owner
        data = self._request("GET", path)
        return data or []

    def get_service(self, service_id):
        return self._request("GET", "/services/%s" % service_id)

    def delete_service(self, service_id):
        return self._request("DELETE", "/services/%s" % service_id)

    def restart_service(self, service_id):
        return self._request("POST", "/services/%s/restart" % service_id)

    # ------------------------------------------------------------------
    # create
    # ------------------------------------------------------------------
    def create_web_service(self, name, repo_url, branch, env, owner_id,
                           build_command=None, start_command=None,
                           dockerfile_path=None, health_check_path="/"):
        details = {"healthCheckPath": health_check_path}
        env_details = {}
        if env == "python":
            env_name = "python"
            env_details = {
                "buildCommand": build_command or "pip install -r requirements.txt",
                "startCommand": start_command or "gunicorn app:app",
            }
        elif env == "docker":
            env_name = "docker"
            if dockerfile_path:
                env_details = {"dockerfilePath": dockerfile_path}
        elif env == "php":
            # PHP is served through the Docker runtime on Render.
            env_name = "docker"
            if dockerfile_path:
                env_details = {"dockerfilePath": dockerfile_path}
        else:
            raise RenderError("Unsupported environment: %s" % env, 400)

        details["envSpecificDetails"] = env_details

        payload = {
            "type": "web_service",
            "name": name,
            "env": env_name,
            "ownerId": owner_id,
            "repo": repo_url,
            "branch": branch,
            "autoDeploy": False,
            "serviceDetails": details,
        }
        return self._request("POST", "/services", json=payload)

    def list_env_vars(self, service_id):
        data = self._request("GET", "/services/%s/envvars" % service_id)
        return data or []

    def set_env_vars(self, service_id, env_vars):
        """env_vars: list of {'key','value'} -> POST create env var."""
        created = []
        for item in env_vars:
            payload = {"key": item["key"], "value": item["value"]}
            created.append(self._request(
                "POST", "/services/%s/envvars" % service_id, json=payload))
        return created

    # ------------------------------------------------------------------
    # deploys
    # ------------------------------------------------------------------
    def create_deploy(self, service_id, commit_id=None):
        payload = {}
        if commit_id:
            payload["commitId"] = commit_id
        return self._request("POST", "/services/%s/deploys" % service_id, json=payload)

    def list_deploys(self, service_id, limit=10):
        data = self._request("GET", "/services/%s/deploys?limit=%d" % (service_id, limit))
        return data or []

    def get_deploy(self, service_id, deploy_id):
        return self._request(
            "GET", "/services/%s/deploys/%s" % (service_id, deploy_id))

    def get_deploy_logs(self, service_id, deploy_id):
        data = self._request(
            "GET", "/services/%s/deploys/%s/logs?limit=2000" % (service_id, deploy_id))
        return data

    def get_service_events(self, service_id, limit=200):
        data = self._request(
            "GET", "/services/%s/events?limit=%d" % (service_id, limit))
        return data or []


def build_service_name(app):
    """Render service names must be lowercase, alnum + dashes, <=40 chars."""
    base = re.sub(r"[^a-z0-9-]", "-", app.name.lower())
    base = re.sub(r"-+", "-", base).strip("-")
    return ("sakil-%s-%d" % (base, app.id))[:40]
