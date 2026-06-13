# Feeding System — Master Plan & Build Guide

## ⭐ FIRST DEPLOYMENT (V1) — current focus, build in these small ordered steps

Manager's guidance: smaller steps, deploy a simple controlled version first, then scale.
MOST of this is already built across Stages A–E — V1 is mostly ADJUSTING the existing app,
not rebuilding. Each step: Claude Code builds → user tests in browser → commit → next step.

V1 mirrors daily reality: team leader requests what's needed, warehouse feeds it, a timer
keeps it honest, and unplanned material (machine down → Plan B) goes through procurement —
all traceable, feeding ONLY what's truly needed.

### Confirmed V1 rules
- **Team leader does NOT see weekly/stock quantities.** They type the exact qty they need
  (they can see their WIP at the line). Only the warehouse sees stock/quantities while feeding.
- **My requests shows requested vs fed side by side.** If fed < requested, that reflects
  reality (leftover stock, over-feed guard). TL needs more → asks again (normal) until the
  weekly limit stops them.
- **Day overage is fine** (like reserving a bit more); **full weekly limit STOPS the request**
  → then the "request more from procurement" button appears.
- **Two separate flows, never mixed:** Planned (page 1) and Plan B (page 2, unplanned material).
- **Plan B:** material + qty + line + reason (dropdown) + optional comment → procurement
  accepts (adjust qty) or rejects (reason + comment) → warehouse sees approved ones on a
  separate Plan B page and prepares only those.
- **Timer:** planned request → starts at send. Plan B → starts WHEN PROCUREMENT APPROVES
  (waiting for approval is not counted against the warehouse). Plan B records both times:
  when requested, and when approved.
- **Warehouse:** Coming requests = default page (the TV). Boxes shown FIFO (INV- first, then
  smallest batch); warehouse can pick any box, or ADD AN HU MANUALLY (HU + qty) for leftover/
  old stock not in the list.
- **Never feed more than needed:** if a box/scan would exceed the remaining needed qty, the
  app REJECTS the over-feed — only the needed amount is fed (the box may hold more).
- **Warehouse can correct mistakes:** undo / edit / remove any scan. Removing restores stock.
  History keeps the full trail (voided, never truly deleted).
- **Freeze page (procurement/planner):** pick an RM → see lines + PNs using it → freeze
  EVERYWHERE or freeze only on a chosen PN; easy unfreeze. Frozen = TL cannot request it.
- **Admin** creates users + assigns lines. Start with ONE team leader + their line, scale daily.
- **Undo/edit/remove on EVERY action** (requests cancel, Plan B withdraw, freeze lift, approval
  reverse) — every reversal logged, nothing truly deleted.

### Data-safety rules (critical — must hold)
- **feed_history table:** every feed frozen by date (who, material, batch, HU, qty, line, PN).
  Permanent. Re-import NEVER changes or deletes a past feed.
- **LT10 re-import** mid-week refreshes ONLY the current stock snapshot. Already-fed lines stay fed.
- **Plan re-import mid-week** (PN switched) affects ONLY today + future days. Past days stay fed
  against the old plan. Week's used total carries over (adds, never resets).
- **Imports are date-scoped:** a file only affects the dates inside it. Re-importing week 25
  never touches week 24. Each week is its own record by date.
- **Stays fast:** ~100–300k rows/year is tiny for SQL; index on (date, line, material). Live
  screens read only today's open requests.

### V1 build steps (ordered — stop for review + commit after each)
1. **Hide quantities from team leader.** Remove weekly/stock numbers from the TL request screen.
   Keep requested-vs-fed on My requests. (One screen.)
2. **Over-feed guard.** Block feeding more than the remaining needed qty; feed only what's needed.
3. **Manual HU add.** Warehouse can add a box by HU + qty when not in the FIFO list (old/leftover).
4. **Scan corrections.** Undo / edit / remove a scan; removing restores stock; log the change.
5. **feed_history table.** Freeze every feed by date in its own table, untouched by re-imports.
6. **Plan B flow.** TL Plan B page (material/qty/line/reason/comment) → procurement accept/reject
   (adjust qty) → warehouse Plan B page (prepare approved only). Timer starts at approval; record
   requested-at + approved-at.
7. **Freeze-by-PN page.** Procurement/planner: pick RM → see lines+PNs → freeze everywhere or
   per-PN; unfreeze. Builds on existing freeze control.
8. **Import safety.** Verify/enforce: mid-week re-import touches only today+future, never past days
   or other weeks; fed history untouched. Add tests for these rules.

### V1 screens (10 total — most already exist)
1 TL Planned request (no qty shown) · 2 TL Plan B · 3 TL My requests (requested vs fed) ·
4 WH Coming requests (TV default) · 5 WH Scan to feed (FIFO + manual HU + over-feed guard) ·
6 WH Plan B page · 7 Procurement Plan B approvals · 8 Admin add users + assign lines ·
9 Procurement/Planner freeze page (whole/per-PN) · 10 WH scan corrections (+ undo everywhere).

---

## The warehouse live screen — the heart of the app (NEW PRIMARY FOCUS)

The single most important feature: a **live "Coming requests" screen** shown on a TV in
the warehouse. It auto-updates (no Submit, no refresh) — new requests appear instantly.
Purpose: make feeding on-time and visible, stop the chaos of everyone shouting "urgent",
and PROVE via traceability that the warehouse works correctly (defends them from unfair
blame by production).

### Page 1 — Coming requests (the TV screen)
- Live, auto-refreshing table. New requests appear at the top the moment they're sent.
- **Countdown timer per row:** starts when the request is sent. Green (time left) →
  orange (getting close) → red/negative (LATE). Fixed limit to start (e.g. 2h); refine
  per line/material later.
- Sorted so the most urgent (most overdue) is at the TOP — nothing falls off the bottom.
- Columns: timer, material (code + desc), line / PN, qty, requested by + time, status.
- **Status** = SENT (nobody started) vs PREPARING (warehouse scanning) — shows what's
  untouched vs in progress. A SENT row going red = nobody picked it up = problem.
- When a request is marked done (fed), it DISAPPEARS from this screen.
- **Smart search:** type an RM code or name → filters live (Excel-style autocomplete).
- Filters: line, status (not-fed / preparing / all).
- Counter: "5 waiting · 2 late".
- A full red screen = warehouse behind OR too many requests at once — the data shows which.
- Do NOT show TL ack here (keep the screen clean); TL ack lives in History only.

### Page 2 — Scan to feed (FIFO)
- Click a request row → opens this. Scan the HU box → app reads material/qty/bin from
  stock → fed-so-far updates → undo if wrong → Mark done.
- **FIFO ordering:** boxes for the material are listed OLDEST FIRST by Batch number:
  any batch starting with "INV-" comes first (always feed first), then numeric batches
  smallest-first (smallest = oldest). The first box is marked "take this first". The batch
  number shows on every box for traceability. Requires importing the `Batch` column.
- Warehouse sees stock; team leader does not.

### Page 3 — Traceability history
- Every feeding by date: requested vs fed, who, when, feed time, on-time vs LATE.
- Filters (date, line, result) + RM search. TL ack shown here.
- This is the record that proves the warehouse worked correctly.

All three pages are connected (same nav): Coming requests → Scan to feed → History.

### Control / freeze list (admin + procurement)
- A table of materials at 0 left / near 0 / over-consumed (used beyond weekly plan).
- "Open" = team leader can still request but SEES it's over plan (the KPI, shown in a
  non-accusatory way — proves uncontrolled "request without thinking", not warehouse fault).
- "Freeze" = blocked from team leader entirely. Easy Freeze / Unfreeze buttons.
- Only admin + procurement can freeze/unfreeze. (Soft control: if 0 left and NOT frozen,
  the team leader can still request and warehouse can still feed — no hard block.)

### Admin — team leaders & lines
- Add a team leader, assign their lines (tags). "Edit lines" to change which lines someone
  covers when they move. Flexible, anytime. Stored in `user_lines`.

---

## Data storage strategy

- **SQL Server (production) / SQLite (dev)** holds everything: live data + all history by
  date (plans, stock snapshots, requests, scans, who fed what when). This is the brain —
  it powers every screen, the traceability, and the future dashboard. Keep every week
  forever. (Dev is on SQLite; switching to SQL Server at deploy = one .env line.)
- **Excel source files** kept by the team in weekly folders (Feeding_Data/Week_NN/ with
  feeding_plan_WNN.xlsx + lt10_WNN.xlsx). One LT10 per week; if stock changes mid-week,
  re-export from SAP and re-upload (replaces snapshot). The app can EXPORT data back to
  Excel anytime (admin only) for reports.
- **Stock movement is calculated, not entered:** Monday LT10 = starting stock → scans
  reduce it during the week → app always knows starting / fed / remaining per material.
  A "Stock history" page shows this per week (under plan = saved, over plan = flagged).
  This is the proof of consumption control over time. Nothing extra to upload.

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
  Re-upload a fresh LT10 anytime stock changes mid-week — it REPLACES the snapshot
  (SAP is always the truth; the app stock = the latest LT10 uploaded).
- Use the existing `ingest_lt10.py`. Material codes MUST be read as strings (leading zeros).
- Stock import uses these 7 LT10 columns ONLY (ignore the rest):
  Material, Storage Type, Storage Bin, Storage Unit, Available stock,
  Base Unit of Measure, Batch.
- Each row = one HU box. Add a `batch` column to the stock table for FIFO + traceability.
- Do NOT add columns like "fed" or "remaining" to the file — the app CALCULATES those in
  SQL (starting stock − fed = remaining). The planner only uploads the raw LT10.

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

### STAGE B — HU-based scanning + qty_fed + FIFO
1. Add `scans` table (migration). Add `batch` (text) to the stock table; update
   ingest_lt10.py to import the `Batch` column from LT10.
2. Change warehouse scan: scan HU barcode → look up material/qty/bin/batch from stock →
   create a scan row → increment request_line.qty_fed → reduce stock for that HU.
3. **FIFO by Batch number** — when showing a request's boxes, sort each material's boxes:
   FIRST any batch starting with "INV-" (always feed these first), THEN normal numeric
   batches sorted ASCENDING (smallest number = oldest = next). Mark the first box "take
   this first"; show the batch number on every box for traceability.
4. One request line, many scans. Keep an Add button for flexibility. "Mark done" closes
   the line; do not auto-close after one scan.
5. Make team-leader receipt confirmation optional (scan = proof).
6. **Undo / remove a scan:** the warehouse can remove a scan made by mistake (wrong box,
   double scan). Removing a scan restores that HU's stock and decrements qty_fed.
7. **Never hard-delete:** removed scans, cancelled requests, and overrides stay in the
   database as history (use a status/voided flag, not DELETE).
Commit after review.

### STAGE B2 — The live "Coming requests" TV screen
1. Live auto-updating table of not-yet-done requests (poll every few seconds or use the
   existing auto-refresh; no Submit button). New requests appear at top.
2. Countdown timer per row from sent-time, fixed limit (2h) to start: green/orange/red,
   sorted most-overdue first. Status SENT vs PREPARING. Counter "N waiting · N late".
3. Smart RM search (type to filter live) + line/status filters. No TL ack column here.
4. Click a row → opens the Scan to feed page (Stage B) for that request.
5. When marked done, the row disappears.
Commit after review.

### STAGE B3 — Traceability history page
1. Full history by date: requested vs fed, who, when, feed time, on-time vs late, TL ack.
2. Filters (date, line, result) + RM search. Read from the recorded requests/scans.
Commit after review.

### STAGE C — Procurement loop + control/freeze list
1. Add `procurement_requests` table (migration) + role `procurement`.
2. Team leader: when weekly remaining = 0, "Request more from procurement" (qty + comment).
3. All procurement users see pending requests; first to accept claims it (record
   accepted_by); approve (set qty_approved → added to weekly remaining) or reject (reason);
   optional comment back to requester.
4. Team leader sees the approved qty reflected in weekly remaining automatically.
5. **Control / freeze list page** (admin + procurement): table of materials at 0/near/over
   the weekly plan, with Freeze / Unfreeze buttons (uses the manual_adjustment + frozen
   field from Stage A). Open = requestable but flagged over-plan; Frozen = blocked from TL.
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
