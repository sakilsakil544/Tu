# Database setup

The application auto-creates all tables on first start
(`db.create_all()` in `database.py`), so no manual schema setup is needed.

For schema changes in production use Flask-Migrate:

```bash
flask db init        # once
flask db migrate -m "initial"
flask db upgrade
```

## Production (PostgreSQL on Render)

Render injects `DATABASE_URL` automatically. The app converts
`postgres://` -> `postgresql://` and runs migrations/tables on boot.

## Local (SQLite)

Default `DATABASE_URL=sqlite:///sakilcloud.db` works with zero setup.

## Bootstrap admin

On first boot an admin account is created from env vars:
`ADMIN_EMAIL` / `ADMIN_PASSWORD` (see `.env.example`).
