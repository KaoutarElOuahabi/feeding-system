# Feeding System — Frontend

Vite + React + TypeScript + MUI + TanStack Query + React Router + axios + dnd-kit.

> **Status: Phase 8 scaffold.** Routing, auth, theme, nav bar, and a fully wired
> **Login** page are in place. The Production/Warehouse pages are placeholders
> (built in later phases).

## Prerequisites

**Node.js 18+** (includes npm). It is not currently installed on this machine —
install from <https://nodejs.org/> (LTS), then reopen the terminal.

## Run (dev)

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173
```

The backend must be running on **http://localhost:8000** (see the root README).
Vite proxies `/api/*` to it (stripping `/api`), so there are no CORS issues in
dev. Override the API base with `VITE_API_BASE_URL` if needed.

Seeded logins (from `backend/scripts/seed_users.py`):

| personnel_id | password       | lands on            |
| ------------ | -------------- | ------------------- |
| 5260         | `TeamLeader#1` | /production/new     |
| 9001         | `Logistics#1`  | /warehouse          |
| 1000         | `Admin#1`      | / (welcome)         |

## Scripts

```bash
npm run build     # type-check (tsc) + production build
npm run lint      # ESLint
npm run format    # Prettier
npm run preview   # serve the production build
```

## Structure

```
src/
├─ main.tsx            # providers: Theme, QueryClient, Router, Auth
├─ App.tsx             # routes
├─ theme.ts            # MUI theme (teal #1D9E75)
├─ api/                # axios client (JWT + 401 interceptors) + types
├─ auth/               # token storage, AuthContext/useAuth, ProtectedRoute, roles
├─ components/         # NavBar, AppLayout
└─ pages/              # Login (built), Home, ProductionNew, ProductionRequests, WarehousePrep
```

Routes: `/login`, `/` (index, role-redirect), `/production/new` (team_leader),
`/production/requests` (team_leader), `/warehouse` (logistics). `ProtectedRoute`
redirects unauthenticated users to `/login` and wrong-role users to `/`.
