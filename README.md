# Feeding System

Enterprise RM ordering & warehouse feeding application for Suprajit, modeled on
the PRETTL PAM 360° "Feeding System". See [`PROJECT_SPEC.md`](./PROJECT_SPEC.md)
and [`schema.sql`](./schema.sql) — they are the source of truth.

> **Status: backend Phases 1–7 complete; frontend scaffolded (Phase 8).**
> FastAPI backend with SQLAlchemy models + Alembic, **authentication** (Argon2id,
> JWT access/refresh, RBAC, login rate limiting), the **read endpoints**
> (production lines, part numbers, materials + stock), the **production request
> endpoints** (create / list mine / cancel / receive — team_leader), the
> **warehouse endpoints** (queue + concurrency-safe scan — logistics), a
> **`/health`** endpoint, and consistent `{detail, code}` error responses. The
> **React frontend** (`frontend/`) is scaffolded with routing, auth, theme, nav,
> and a working Login page. (Sentry and the remaining UI pages are later phases.)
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
├─ backend/
│  ├─ pyproject.toml       # deps + Ruff + pytest config
│  ├─ alembic/             # env.py + versions/0001_initial_schema.py
│  ├─ app/
│  │  ├─ main.py           # app factory, middleware, error handlers, routers
│  │  ├─ core/             # config, database, logging, security, rate_limit, errors
│  │  ├─ models/           # SQLAlchemy models matching schema.sql
│  │  ├─ schemas/          # Pydantic request/response models
│  │  ├─ routers/          # health, auth, users, lines, part_numbers, materials, requests, warehouse
│  │  └─ services/         # request + warehouse business logic
│  ├─ scripts/             # seed_users.py (users + sample catalog; not a migration)
│  └─ tests/               # pytest (isolated in-memory DB + a threaded concurrency test)
└─ frontend/               # Vite + React + TS + MUI (see frontend/README.md)
   └─ src/                 # api, auth, components, pages (Login built; rest scaffolded)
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
curl http://localhost:8000/health   # -> {"service":"...","version":"0.1.0","db":"ok"}
```

Interactive API docs: **http://localhost:8000/docs**

> Every error response has a consistent shape: `{"detail": "...", "code": "..."}`
> (e.g. `code: "unauthorized"`, `"forbidden"`, `"not_found"`, `"conflict"`,
> `"validation_error"`, `"rate_limited"`).

## Frontend

A scaffolded React app lives in [`frontend/`](./frontend) (Vite + React + TS +
MUI + TanStack Query + React Router + axios + dnd-kit). It needs **Node.js 18+**
(not yet installed on this machine). Run the backend first, then:

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173 (proxies /api -> :8000)
```

See [`frontend/README.md`](./frontend/README.md) for details and seeded logins.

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

## Authentication (Phase 3)

Endpoints: `POST /auth/login`, `POST /auth/refresh`, `GET /me`. Passwords are
Argon2id-hashed; tokens are JWT (access ~15 min, refresh ~7 days). `/auth/login`
is rate-limited (default `5/minute` per client IP). Roles: `team_leader`,
`logistics`, `admin`, enforced via the `require_role(...)` dependency
(matched exactly — admin is not an implicit superuser).

> Override `JWT_SECRET_KEY` in `.env` for anything beyond local dev.

### Seed test users

After `alembic upgrade head`, with the venv active, from `backend/`:

```bash
python scripts/seed_users.py
```

Creates one user per role (idempotent — safe to re-run):

| personnel_id | password       | role        |
| ------------ | -------------- | ----------- |
| 5260         | `TeamLeader#1` | team_leader |
| 9001         | `Logistics#1`  | logistics   |
| 1000         | `Admin#1`      | admin       |

### Test login with curl

```bash
# 1. Log in -> { access_token, refresh_token, token_type }
curl -s -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"personnel_id":"5260","password":"TeamLeader#1"}'

# 2. Call /me with the access token
curl -s http://localhost:8000/me \
  -H "Authorization: Bearer <ACCESS_TOKEN>"

# 3. Get fresh tokens from the refresh token
curl -s -X POST http://localhost:8000/auth/refresh \
  -H "Content-Type: application/json" \
  -d '{"refresh_token":"<REFRESH_TOKEN>"}'
```

A wrong password, missing/invalid token, or expired token returns `401`; a
valid token with the wrong role returns `403`.

## Read endpoints (Phase 4)

All require a Bearer token (any role). After seeding:

- `GET /production-lines` — active production lines
- `GET /part-numbers?line_id=<id>` — part numbers for a line
- `GET /materials?part_number_id=<id>` — BOM materials with aggregated current
  stock (`qty_in_stock` summed across storage locations; `0` / `null` when none)

PowerShell (uses `curl.exe`, not the `curl` alias; each is one line):

```powershell
$tok = (curl.exe -s -X POST http://localhost:8000/auth/login -H "Content-Type: application/json" -d '{"personnel_id":"5260","password":"TeamLeader#1"}' | ConvertFrom-Json).access_token
curl.exe -s http://localhost:8000/production-lines -H "Authorization: Bearer $tok"
curl.exe -s "http://localhost:8000/part-numbers?line_id=1" -H "Authorization: Bearer $tok"
curl.exe -s "http://localhost:8000/materials?part_number_id=1" -H "Authorization: Bearer $tok"
```

## Production requests (Phase 5)

team_leader role only. Lifecycle per line: `SENT → IN_PROGRESS → CONFIRMED`, or
`CANCELLED` (only while `SENT`).

- `POST /requests` — body: `production_line_id`, `part_number_id`, `lines[]`
  (`material_code` + positive `quantity`). Creates a header + one `SENT` line
  per material. Rejects non-positive quantities (422) and materials not in the
  part number's BOM (400).
- `GET /requests/mine?status=` — your requests with their lines (optional status
  filter: returns requests having at least one line in that status).
- `PATCH /request-lines/{id}/cancel` — only when `SENT`, else `409`.
- `PATCH /request-lines/{id}/receive` — sets `CONFIRMED` + `received_at`.

You may only cancel/receive lines on your own requests (else `403`). Wrong role
→ `403`; no token → `401`.

PowerShell (`curl.exe`, one line each; ids/materials come from the seed):

```powershell
$tok = (curl.exe -s -X POST http://localhost:8000/auth/login -H "Content-Type: application/json" -d '{"personnel_id":"5260","password":"TeamLeader#1"}' | ConvertFrom-Json).access_token
curl.exe -s -X POST http://localhost:8000/requests -H "Authorization: Bearer $tok" -H "Content-Type: application/json" -d '{"production_line_id":1,"part_number_id":1,"lines":[{"material_code":"50025804","quantity":10},{"material_code":"10005307","quantity":5}]}'
curl.exe -s "http://localhost:8000/requests/mine" -H "Authorization: Bearer $tok"
curl.exe -s "http://localhost:8000/requests/mine?status=SENT" -H "Authorization: Bearer $tok"
```

## Warehouse / logistics (Phase 6)

logistics role only.

- `GET /warehouse/queue?line_id=` — open (`SENT`) request lines (optionally for
  one production line), each with material, quantity requested, and current
  stock — the `v_open_requests` view logic.
- `POST /warehouse/scan` — body `material_code` + `storage_unit`. Claims the
  oldest open line for that material and marks it `IN_PROGRESS`, recording
  `prepared_by` / `storage_unit` / `prepared_at`.

**Concurrency guard:** the scan claims the line with a single conditional
`UPDATE ... WHERE status='SENT' ... RETURNING` and checks rows-affected. If two
scans race, exactly one wins; the other gets a clean `409` ("already prepared")
— never a double-fulfillment. Correct on SQLite (with `busy_timeout`) and on SQL
Server, no `SELECT ... FOR UPDATE`. Unknown material → `404`.

PowerShell (`curl.exe`, one line each):

```powershell
$lg = (curl.exe -s -X POST http://localhost:8000/auth/login -H "Content-Type: application/json" -d '{"personnel_id":"9001","password":"Logistics#1"}' | ConvertFrom-Json).access_token
curl.exe -s "http://localhost:8000/warehouse/queue?line_id=1" -H "Authorization: Bearer $lg"
curl.exe -s -X POST http://localhost:8000/warehouse/scan -H "Authorization: Bearer $lg" -H "Content-Type: application/json" -d '{"material_code":"50025804","storage_unit":"A-01"}'
```

(The queue needs `SENT` lines — create a request as a team_leader first.)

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

Sentry wiring · frontend pages (Production New drag UI, Production Requests,
Warehouse Prep) · GitHub Actions CI + pre-commit · Dockerized deploy ·
`ingest_lt10.py` wired to Task Scheduler.
