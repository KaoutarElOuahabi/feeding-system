# Feeding System — Master Plan & Build Guide

## What this app is for (the real purpose)

This app controls and proves **raw material (RM) consumption** on the production
floor at Suprajit. It is NOT a SAP replacement. SAP stays the system of record.

**The core problem it solves:** Production often produces off-plan and
over-consumes shared RMs to maximise daily output value. This drains RMs that
other planned part numbers need, causing shortages before the supplier can
re-deliver (9+ week lead time). Procurement gets blamed for shortages that were
actually caused by uncontrolled consumption.

**The two core jobs of the app:**
1. **Coordinate feeding** — team leader requests RMs, warehouse prepares/scans, done.
2. **Control consumption** — enforce a weekly quantity limit per material; to
   exceed it, procurement must approve. Every gram fed is recorded against the plan.

The feeding/scanning flow is just *how the app captures the consumption data*.
The weekly limit + procurement approval is *the control*. Both are the heart of the app.

---

## Roles

- **team_leader** — assigned to one or more production lines (their area). Sees only
  their lines. Creates feeding requests.
- **warehouse** (logistics) — sees the request queue, scans HU boxes to fulfil.
  Uses judgment: if a situation is abnormal, can allow-but-flag and recuperate later.
- **procurement** — approves requests to exceed the weekly limit, sets the approved qty.
- **planner** (feeding person) — uploads the weekly plan Excel and the LT10 stock
  Excel through the in-app Import page. Responsible for loading the new week on Saturday.
- **manager** — read-only overview (future dashboard).
- **admin** — manages users, lines, approves signups; can also upload plan/LT10.

Users have a `role` and a `status` (active / pending). Admin creates accounts directly,
or people sign up and wait for admin approval.

---

## Data model (tables)

- **users** — id, personnel_id, full_name, role, status, password_hash
- **user_lines** — user_id, line_id  (which lines a team leader is assigned to)
- **production_lines** — id, name, area
- **part_numbers** — id, part_number (FERT), line_id
- **materials** — material_code (PK), description, uom
- **bom** — part_number_id, material_code, qty_per_unit  (which RMs a FERT needs)
- **stock** — material_code, hu, bin, storage_type, quantity  (from LT10, per box/HU)
- **daily_plan** — plan_date, line_id, material_code, qty_needed_today  (from weekly Excel)
- **requests** — id, line_id, part_number_id, created_by, created_at
- **request_lines** — id, request_id, material_code, qty_requested, qty_fed, status
  (status: SENT, IN_PROGRESS, DONE, CANCELLED)
- **scans** — id, request_line_id, hu, qty_scanned, scanned_by, scanned_at
  (each HU box scan is its own record; one request_line can have many scans)
- **procurement_requests** — id, material_code, line_id, qty_requested, qty_approved,
  requested_by, accepted_by, status (PENDING/APPROVED/REJECTED), requester_comment,
  procurement_comment, created_at
- **stock_import_log** / **plan_import_log** — source_file, rows_loaded, status, message, ts

---

## Key rules / logic

### Weekly quantity control (the heart)
- Each material on a line has a **weekly total** = sum of the 6 planned days (Mon–Sat).
- Team leaders request **daily** (default = today's planned qty), but may exceed today's
  plan with a soft amber warning — AS LONG AS the weekly total isn't exhausted.
- Hard block only when **weekly remaining = 0** → message "Weekly quantity reached".
- To get more than the weekly total → team leader raises a **procurement_request**.
  Procurement approves a quantity → that qty is added to the weekly remaining →
  material becomes requestable again. Recorded with who approved + comment.
- Week = Monday–Saturday. Resets every Monday when the new plan is imported.
- "Used this week" = sum of non-CANCELLED request_lines created this week for that
  material + line. (Already implemented in commit 26cbfcd.)

### Request flow (team leader)
- Select line → select part number (FERT) → its materials (from BOM) appear with:
  material code, description, uom, planned today, week remaining, stock dot.
- Add materials (click "+" or drag) to the request basket, or "Feed all" to add the
  whole list at once. Adjust quantities. One **Send** = one request.
- **Double-send guard:** after sending for a PN, that PN is locked as "already sent
  today". Trying again warns: add to existing request or cancel it first.

### Warehouse flow (HU scanning)
- Warehouse opens the queue for a line (default status SENT), submits to load it.
- A box arrives → warehouse scans its **HU barcode** → app reads material + qty + bin
  from the `stock` (LT10) data → adds it as a scan row → increments "fed so far".
- One request line can need MANY boxes. Keep an Add button for flexibility (stop at
  1300 of 1800, or scan more if needed).
- `qty_fed` is tracked separately from `qty_requested` — warehouse can feed a
  different amount than requested (whole boxes; small overage recorded).
- The request line closes only when warehouse clicks **Mark done** — NOT automatically
  after one scan.
- Each scanned HU reduces the app's stock. Next LT10 import re-syncs to SAP truth.
- Warehouse uses judgment: if abnormal, allow-but-flag and recuperate later.

### Team leader confirmation
- OPTIONAL. The **warehouse scan is the proof of feeding** (recorded with HU, qty,
  who, when). Team leader does not need to confirm receipt for the loop to close.
  (Solves the "team leaders forget to confirm" problem.)

### Weekly plan import
- The feeding person uploads the weekly Excel (ROH Planning sheet) on Saturday for the
  next week, using the existing `ingest_weekly_plan.py` importer.
- Previous weeks are KEPT in the database by plan_date (history for future dashboard).
- **No-plan-loaded rule:** if the current week's plan isn't loaded, show a clear
  banner to everyone and a reminder to the feeding person. For now, ALLOW requests but
  FLAG them as "fed without plan" in red so abnormal feeding is recorded, not hidden.
  (Warehouse uses judgment; we recuperate later.)

### Stock import
- LT10 is re-extracted from SAP at the start of each production week = starting stock.
- Use the existing `ingest_lt10.py`. Material codes MUST be read as strings (leading
  zeros). Each row = one HU box with material, qty, bin, storage type.

---

## What is ALREADY built (do not rebuild)

- FastAPI backend, SQLAlchemy, Alembic, SQLite dev DB. JWT auth + RBAC.
- Login, role-based redirect, protected routes, nav bar (React + Vite + MUI + TanStack Query).
- Read endpoints: production-lines, part-numbers, materials + stock.
- Request creation + production request endpoints (cancel when SENT, receive flow).
- Warehouse queue + scan endpoint (material + storage unit), concurrency guard,
  status filter (SENT/IN_PROGRESS/CONFIRMED/CANCELLED).
- daily_plan table + GET /daily-plan/today?line_id= with weekly tracking:
  qty_planned_today, qty_weekly_total, qty_weekly_used, qty_weekly_remaining.
  Weekly limit enforced (block at 0, soft warning when exceeding today's plan).
- Production New screen: pick line → materials load from daily plan → add/adjust/send.
- My Requests screen: filters, status badges, cancel/receive, auto-refresh.
- materials.uom column (PC/KG/M/L) added (migration 0003).
- Importers working: ingest_weekly_plan.py (lines + part numbers + materials + BOM +
  daily_plan), ingest_lt10.py (stock per HU). Real data loaded: 35 lines, 444+
  materials, 1970 daily_plan rows, 2483 materials with stock.

---

## What to build next — IN ORDER (stop after each stage for review)

### STAGE A — User–line assignment + part-number step
1. Add `user_lines` table (migration). user_id + line_id.
2. Team leaders see ONLY their assigned lines in the line dropdown.
3. Bring back the part-number step on Production New:
   line → part number (FERT) → materials from BOM for that PN (with the existing
   daily/weekly quantity display + stock dots).
4. Keep "Feed all" and add drag-and-drop (dnd-kit) alongside the "+" click button.
5. Double-send guard: lock a PN once sent today; warn on retry (add or cancel).
Commit after review.

### STAGE B — HU-based scanning + qty_fed
1. Add `scans` table (migration).
2. Change warehouse scan: scan HU barcode → look up material/qty/bin from stock →
   create a scan row → increment request_line.qty_fed → reduce stock for that HU.
3. One request line, many scans. Keep an Add button for flexibility. "Mark done" closes
   the line; do not auto-close after one scan.
4. Make team-leader receipt confirmation optional (scan = proof).
5. **Undo / remove a scan:** the warehouse can remove a scan made by mistake (wrong box,
   double scan). Removing a scan restores that HU's stock and decrements qty_fed.
6. **Never hard-delete:** removed scans, cancelled requests, and overrides stay in the
   database as history (use a status/voided flag, not DELETE). This history is the
   backbone for proving what happened.
Commit after review.

### STAGE C — Procurement loop
1. Add `procurement_requests` table (migration) + role `procurement`.
2. Team leader: when weekly remaining = 0, "Request more from procurement" (qty + comment).
3. All procurement users see pending requests; first to accept claims it (record
   accepted_by); approve (set qty_approved → added to weekly remaining) or reject (reason);
   optional comment back to requester.
4. Team leader sees the approved qty reflected in weekly remaining automatically.
Commit after review.

### STAGE D — Accounts, roles, admin
1. Signup flow (status = pending). Admin approves/rejects, or creates accounts directly.
2. Role-based screens: team_leader, warehouse, procurement, planner, manager, admin.
3. Admin: manage users, assign lines to team leaders, approve pending signups.
Commit after review.

### STAGE E — In-app file upload (plan + LT10)
Build an **Import page** inside the app so files are uploaded through the browser —
no terminal. Accessible to roles `planner` (feeding person) and `admin`.
1. New route `/import` with two upload cards:
   - "Upload weekly plan" → pick the ROH Planning Excel → backend runs the
     ingest_weekly_plan logic → shows result (e.g. "1970 rows, week Jun 8–13, 35 lines").
   - "Upload LT10 stock" → pick the LT10 Excel → backend runs the ingest_lt10 logic →
     shows result (e.g. "2483 materials, 6863 stock rows updated").
2. Backend: two POST endpoints that accept an uploaded .xlsx file, save it to a temp
   path, run the SAME import logic the scripts use (refactor ingest_weekly_plan.py and
   ingest_lt10.py so their core functions can be called from the API, not just CLI),
   and return a summary. Material codes read as strings (leading zeros).
3. Show import history from the import-log tables: file name, when, by whom, OK/FAILED.
4. Validate the upload: correct sheet present, expected columns; on error show a clear
   message and do not partially import.
Commit after review.

### STAGE F — Plan import polish
1. "No plan loaded for week X" banner + feeding-person (planner) reminder.
2. Allow-but-flag requests made with no plan (red "fed without plan").
3. Keep historical weeks by plan_date.
Commit after review.

### STAGE G — Dashboard (LATER, not now)
Plan adherence, over-consumption alerts, shared-RM risk, shortage origin, savings.
Data is being captured now so it's ready when we build this.

---

## Future considerations (note now, build at the right stage — do NOT widen current stages)

- **Returns / reversal** (after Stage B): material fed but not used, sent back to the
  warehouse. The `scans` table should allow a return entry (negative) so stock recovers.
- **Carry-over across the Monday reset** (Stage E/F): a request sent Saturday but not yet
  fed must NOT vanish when the new week's plan is imported. Open requests survive the reset.
- **FIFO / expiry** (later): RMs like plastics, adhesives, foams expire. If LT10 has
  batch/date, feed oldest first and warn on expired stock. Keep batch/date data if present.
- **Notifications** (later): warehouse alerted when a request arrives; team leader alerted
  when procurement approves. For now everyone checks the screen.

## Working rhythm
Build ONE stage → user tests in browser → commit with a clear message → next stage.
Verify in the browser (run the dev server and click through), not just build/test checks.
Material codes are always strings (leading zeros). Week = Mon–Sat, resets Monday.
