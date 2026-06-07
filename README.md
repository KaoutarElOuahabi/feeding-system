# Feeding System

Enterprise RM ordering & warehouse feeding application for Suprajit, modeled on
the PRETTL PAM 360° "Feeding System". See [`PROJECT_SPEC.md`](./PROJECT_SPEC.md)
and [`schema.sql`](./schema.sql) — they are the source of truth.

> **Status: Phase 1 + 2 complete.** Repo layout, FastAPI backend skeleton,
> SQLAlchemy models, and the initial Alembic migration. **No auth and no
> business endpoints yet** — those come in Phase 3+.
>
> **Database:** runs natively on a local **SQLite** file (`backend/feeding.db`)
> — no Docker, no DB server. The code is database-agnostic; switching to SQL
> Server / PostgreSQL later only requires changing `DATABASE_URL` (and
> installing the matching driver). All dialect-specific wiring is isolated in
> `app/core/config.py` and `app/core/database.py`.

## Layout (so far)

```
feeding-system/
├─ .env.example            # copy to .env (gitignored)
└─ backend/
   ├─ pyproject.toml       # deps + Ruff + pytest config
   ├─ alembic.ini
   ├─ alembic/             # env.py + versions/0001_initial_schema.py
   ├─ app/
   │  ├─ main.py           # app factory, CORS + request-id middleware
   │  ├─ core/             # config, database (engine/session/Base), logging
   │  └─ models/           # SQLAlchemy models matching schema.sql
   └─ tests/               # pytest smoke tests (no DB required)
```

## Run it natively (SQLite)

All commands are run from the **`backend/`** folder (so `feeding.db` and the
SQLite URL resolve to the same place).

### Windows (PowerShell)

```powershell
# 1. From the repo root, set up your environment file
Copy-Item .env.example .env

# 2. Create + activate a virtual environment
#    (py -3.11 pins Python 3.11; the bare `py` launcher may default to 3.14)
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies (app + dev tools)
python -m pip install --upgrade pip
pip install -e ".[dev]"

# 4. Create the tables in feeding.db
alembic upgrade head

# 5. Start the API (http://localhost:8000)
uvicorn app.main:app --reload
```

### macOS / Linux (bash)

```bash
cp .env.example .env
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

> **Note:** `.env` is optional — the defaults already point at
> `sqlite:///./feeding.db`. Copying it just makes settings explicit/editable.

Verify it's alive:

```bash
curl http://localhost:8000/        # -> {"service":"Feeding System API","status":"ok"}
```

Interactive API docs (currently just the temporary root route):
**http://localhost:8000/docs**

> The root `/` route is a temporary boot check. The real `/health` endpoint is
> added in Phase 7.

## Database migrations

Run from `backend/` with the virtualenv active:

```bash
alembic upgrade head      # apply all migrations (creates feeding.db tables + view)
alembic downgrade -1      # roll back one
alembic current           # show current revision
```

The migration is hand-written to match `schema.sql`, using dialect-aware
server defaults (`func.now()`, `true()`) so the same migration runs on SQLite,
PostgreSQL, and SQL Server. To start over locally, stop the API and delete
`backend/feeding.db`, then `alembic upgrade head` again.

## Switching to SQL Server later

1. Install a driver:  `pip install pyodbc`
2. Set in `.env`:
   `DATABASE_URL=mssql+pyodbc://user:pass@host/feeding?driver=ODBC+Driver+18+for+SQL+Server`
3. `alembic upgrade head` against the new database.

No application code changes are needed. (One caveat for the SQL Server move: the
`v_open_requests` view ends with `ORDER BY`, which SQL Server disallows in a
view — drop that clause in a follow-up migration when you switch.)

## Quality gates

```bash
cd backend
ruff check .        # lint
ruff format .       # format
pytest              # tests (both suites here need no database)
```

## Not built yet (next phases)

Phase 3 auth (Argon2id, JWT, RBAC) · read endpoints · request creation ·
warehouse scan + concurrency guard · Sentry + `/health` · frontend · CI.
Seed users will be inserted by a dedicated script once Argon2id hashing exists
(the bcrypt placeholders in `schema.sql` are intentionally not migrated).
