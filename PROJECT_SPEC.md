# Feeding System — Project Specification

Enterprise RM ordering & warehouse feeding application for Suprajit, modeled on
the PRETTL PAM 360° "Feeding System". Two roles over one shared database:
production team leaders create material demands; logistics fulfills them by
scanning. Stock is sourced from SAP LT10 (no real-time SAP API).

---

## 1. Tech stack

**Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2,
pydantic-settings, OAuth2 + JWT (access + refresh), Argon2 password hashing,
PostgreSQL 16, structlog (JSON logging), Sentry (error tracking), pytest, Ruff,
Uvicorn/Gunicorn.

**Frontend:** Vite, React 18, TypeScript, MUI (Material UI), TanStack Query,
React Hook Form + Zod, React Router, axios (with auth interceptor), dnd-kit,
ESLint + Prettier.

**DevOps:** Docker + docker-compose (db + api + web), GitHub Actions CI
(lint + type-check + test), pre-commit hooks, `.env` files for secrets.

---

## 2. Repository layout (monorepo)

```
feeding-system/
├─ docker-compose.yml
├─ .env.example                 # committed; real .env is gitignored
├─ README.md
├─ backend/
│  ├─ pyproject.toml
│  ├─ Dockerfile
│  ├─ alembic/                  # versioned DB migrations
│  ├─ app/
│  │  ├─ main.py                # app factory, middleware, router registration
│  │  ├─ core/
│  │  │  ├─ config.py           # settings from env
│  │  │  ├─ security.py         # hashing, JWT, get_current_user, require_role
│  │  │  ├─ database.py         # engine + session
│  │  │  └─ logging.py          # structlog + request-id middleware
│  │  ├─ models/                # SQLAlchemy models (one file per table group)
│  │  ├─ schemas/               # Pydantic request/response models
│  │  ├─ routers/               # auth, lines, part_numbers, materials,
│  │  │                         #   requests, warehouse, health
│  │  └─ services/              # business logic (request creation, scan guard)
│  └─ tests/                    # pytest, runs against a disposable test DB
├─ frontend/
│  ├─ package.json
│  ├─ Dockerfile
│  ├─ vite.config.ts
│  └─ src/
│     ├─ main.tsx
│     ├─ theme.ts               # MUI theme (Suprajit colors)
│     ├─ api/                   # axios client + typed endpoint functions
│     ├─ auth/                  # token store, useAuth, ProtectedRoute
│     ├─ hooks/                 # TanStack Query hooks per resource
│     ├─ components/            # shared UI (tables, scan input, etc.)
│     └─ pages/
│        ├─ Login.tsx
│        ├─ ProductionNew.tsx       # line -> part number -> drag -> qty -> Send
│        ├─ ProductionRequests.tsx  # list, cancel, confirm receipt
│        └─ WarehousePrep.tsx       # filter Sent -> scan material + storage unit
└─ scripts/
   └─ ingest_lt10.py            # LT10 Excel -> stock loader (Task Scheduler)
```

---

## 3. Roles & screens

- **team_leader** → Production New + Production Requests
- **logistics** → Warehouse Preparation
- **admin** → manage users, lines, part numbers, BOM

Request line lifecycle: `SENT → IN_PROGRESS → CONFIRMED`, or `CANCELLED`
(only allowed while still `SENT`).

---

## 4. API endpoints

```
POST   /auth/login                      -> {access_token, refresh_token}
POST   /auth/refresh
GET    /me

GET    /production-lines
GET    /part-numbers?line_id=
GET    /materials?part_number_id=        # BOM + current stock per material
POST   /requests                         # creates request + lines (SENT)

GET    /requests/mine?status=
PATCH  /request-lines/{id}/cancel        # only if status = SENT
PATCH  /request-lines/{id}/receive       # -> CONFIRMED + received_at

GET    /warehouse/queue?line_id=         # reads v_open_requests (status SENT)
POST   /warehouse/scan                   # {material_code, storage_unit}

GET    /health                           # liveness/readiness for monitoring
```

---

## 5. Security requirements (non-negotiable)

- Passwords hashed with **Argon2id** — never stored or logged in plaintext.
- Short-lived JWT access tokens + refresh tokens.
- **Role-based access control** enforced with a FastAPI dependency
  (`require_role("logistics")`) on every protected route.
- CORS locked to the frontend origin only.
- All inputs validated by Pydantic (backend) and Zod (frontend).
- SQL only through SQLAlchemy parameterized queries (no string-built SQL).
- Rate limit `/auth/login` (e.g. slowapi) to slow brute-force attempts.
- Secrets only in environment variables; `.env` is gitignored; commit
  `.env.example` with placeholder values.
- HTTPS in production via the company reverse proxy / certificate.

### Concurrency guard (prevents incorrect data)
`POST /warehouse/scan` must run in a transaction that locks the target line
and updates it **only if `status = 'SENT'`**. If two warehouse workers scan the
same material at once, the first succeeds; the second receives
"already prepared" instead of a double-fulfillment.

---

## 6. Maintainability & production debugging

- **Alembic migrations** for every schema change — versioned and reversible.
- **Structured JSON logs** with a per-request ID, so one request can be traced
  end to end in the logs.
- **Sentry** captures unhandled errors with stack traces + context.
- **Consistent error response shape**: `{ "detail": "...", "code": "..." }`.
- **Tests run in CI** on every push; no merge if tests fail.
- **TypeScript + Pydantic** give type safety on both ends.
- **Docker** makes the environment reproducible (kills "works on my machine").
- `/health` endpoint for uptime monitoring.

---

## 7. Data feeds

- **Master data** (production lines, part numbers, BOM): loaded periodically
  from a SAP master-data export. Powers "display all parts material of a part
  number."
- **Stock** (LT10): `scripts/ingest_lt10.py` reads the LT10 Excel export and
  upserts into the `stock` table on a schedule (Windows Task Scheduler, every
  1–2 hours). The UI shows "stock as of HH:MM" from `last_updated`.

---

## 8. Build order

1. Scaffold repo, docker-compose (Postgres), backend skeleton, `.env.example`.
2. Models + Alembic initial migration (matching schema.sql) + DB session.
3. Auth (login, JWT, hashing, RBAC dependency) + `/me` + tests.
4. Read endpoints (lines, part numbers, materials+stock) + tests.
5. Request creation + Production Requests endpoints + tests.
6. Warehouse queue + scan (with concurrency guard) + tests.
7. Logging, Sentry, `/health`, error handlers.
8. Frontend scaffold (Vite + TS + MUI + Router + TanStack Query + axios auth).
9. Login page + protected routing.
10. Production New (line/part/drag/qty/Send), Production Requests, Warehouse Prep.
11. GitHub Actions CI + pre-commit hooks.
12. Dockerize frontend; full docker-compose up; deploy to the on-prem server.
13. Wire `ingest_lt10.py` to Task Scheduler; pilot with one production line.
