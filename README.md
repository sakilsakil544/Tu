# 🤖 SAKIL BotHoster

**Hacker-Level Bot Operations Panel — YOUR CODE, YOUR CLOUD.**

A Python bot hosting platform. **No GitHub, no external host needed** — paste
your Python code or upload a `.zip`/`.py`, and SAKIL BotHoster runs it in an
isolated sandbox with its own process, port, console logs, env vars and
dependency management. Deploy the panel itself on **Railway** in minutes.

---

## ✨ Features

- **User system** — register (request membership), login, profile, change /
  forgot password (JWT reset), account status.
- **Dashboard** — TOTAL BOTS / RUNNING BOTS / HOST CPU / HOST MEMORY live
  stats + per-bot cards (entrypoint, auto-restart, env vars, owner, port).
- **Host New Bot** — two ways to deploy:
  - **📤 ZIP UPLOAD** — upload a `.py` file or `.zip` project.
  - **⌨ PASTE CODE** — paste Python source + optional `requirements.txt`.
  - Auto-detect entry point (`bot.py` → `app.py` → `main.py` → `server.py` →
    `run.py`), auto-install dependencies into a per-bot venv.
- **Bot management** — Start, Stop, Restart, Redeploy, Console Logs, Env Vars,
  Delete — each bot runs in its own isolated folder + process + port.
- **Assign Owner** — admins can assign a bot to any member.
- **Admin panel** — users (approve/suspend/activate/delete), platform settings,
  activity audit logs, system health.
- **Security** — password hashing (Werkzeug), CSRF (Flask-WTF), secure
  sessions, input validation, SQLAlchemy, rate limiting, RBAC, per-app
  isolation.

## 🧱 Tech Stack

| Layer     | Tech                                 |
|-----------|--------------------------------------|
| Frontend  | HTML5, CSS3, Vanilla JS, responsive  |
| Backend   | Python 3, Flask, REST API            |
| Database  | PostgreSQL on Railway (SQLite local) |
| Hosting   | Railway (Procfile / gunicorn)        |

## 📁 Project Structure

```
app.py            # Flask entry point (factory)
config.py         # Configuration (env-driven)
database.py       # SQLAlchemy init + helpers
models.py         # Users, Applications, Deployments, EnvVars, Settings, Logs
auth.py           # Auth blueprint + RBAC + rate limiting
routes.py         # Main + admin blueprints
hosting.py        # Local Python hosting (uploaded/pasted code: isolated process/port)
requirements.txt  # Python dependencies
Procfile          # Railway start command (gunicorn)
templates/        # Jinja2 templates
static/           # Design system + JS
.env.example      # Environment variable template
```

## 🚀 Local Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY, ADMIN_EMAIL/PASSWORD
python app.py                 # creates tables + bootstrap admin automatically
# Open http://localhost:5000  (admin from ADMIN_EMAIL/ADMIN_PASSWORD)
```

## 🚀 Deploy on Railway

1. Create a new project on [Railway](https://railway.app) → **Deploy from
   GitHub** → select this repo (or `railway up` from the CLI).
2. Railway auto-detects Python + `requirements.txt`, and starts with the
   `Procfile`: `gunicorn --bind 0.0.0.0:$PORT --workers 2 app:app`.
3. Add a **PostgreSQL** plugin (Railway injects `DATABASE_URL` — `postgres://`
   is auto-normalised).
4. Set variables:
   ```
   SECRET_KEY=<random long string>
   COOKIE_SECURE=1
   BASE_URL=https://<your-app>.up.railway.app
   BASE_HOST=<your-app>.up.railway.app
   ADMIN_EMAIL=admin@sakilcloud.com
   ADMIN_PASSWORD=<change-me>
   ```
5. Deploy → open the Railway URL. Login with your admin account.

> Telegram bots pasted/uploaded here work on Railway: they only need outbound
> internet (they poll `api.telegram.org`), and each runs in its own process.

## 🔐 Security Notes

- Passwords hashed with Werkzeug; never stored plaintext.
- Every user-hosted bot runs in its **own isolated process + port**; the
  dashboard server never executes user code itself.
- Do not use this platform for SMS/OTP bombing, spam, malware, credential
  theft or abusive apps — such use is refused.

## 📄 License

Provided as-is for educational use. Brand: **SAKIL BotHoster — YOUR CODE, YOUR CLOUD.**
