export type Role =
  | 'team_leader'
  | 'preparer'
  | 'logistics'
  | 'procurement'
  | 'planner'
  | 'manager'
  | 'admin';

export type UserStatus = 'pending' | 'active' | 'rejected';

export interface User {
  id: number;
  personnel_id: string;
  full_name: string;
  role: Role;
  status: UserStatus;
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
}

// A user as shown on the admin page, with assigned production lines.
export interface AdminUser extends User {
  last_login_at: string | null;
  last_seen_at: string | null;
  session_started_at: string | null;
  online: boolean;
  active_seconds: number | null;
  lines: ProductionLine[];
}

export interface SignupRequest {
  personnel_id: string;
  full_name: string;
  password: string;
  role: Role;
}

export interface AdminUserCreate {
  personnel_id: string;
  full_name: string;
  password: string;
  role: Role;
}

export interface AdminUserUpdate {
  personnel_id?: string;
  full_name?: string;
  role?: Role;
  status?: UserStatus;
  is_active?: boolean;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

// ---- Catalog / master data ----

export interface ProductionLine {
  id: number;
  name: string;
  is_active: boolean;
  is_zone: boolean;
}

export interface PartNumber {
  id: number;
  part_number: string;
  production_line_id: number;
  description: string | null;
  planned_today: boolean; // has a daily_plan row in the active week -> grouped under "Planned this week"
}

// A part number's BOM material (no plan/stock figures) — used to build an
// UNPLANNED request when the chosen PN isn't planned this week.
export interface BomMaterial {
  material_code: string;
  description: string | null;
  uom: string | null;
  frozen?: boolean; // Stock Control: blocked by admin (freeze is absolute)
  cap_qty?: number | null; // Stock Control: weekly max when capped
  qty_weekly_remaining: number;
  qty_weekly_used: number;
}

export interface MaterialStock {
  material_code: string;
  description: string | null;
  qty_per_unit: number | null;
  qty_in_stock: number; // summed across all storage locations (0 if none)
  stock_last_updated: string | null;
}

export interface DailyPlanItem {
  material_code: string;
  description: string | null;
  uom: string | null;
  qty_planned_today: number; // today's daily plan
  qty_weekly_total: number; // sum of all planned days Mon–Sat this week
  qty_weekly_used: number; // this week's non-cancelled requested quantity
  qty_weekly_remaining: number; // max(weekly_total - weekly_used, 0)
  already_requested_this_week: number;
  weekly_planned: number;
  weekly_remaining: number;
  qty_in_stock: number; // summed across all storage locations (0 if none)
}

// One of a part number's materials with its weekly quantity picture.
// No stock here — team leaders see only planned/remaining (limit is per PN+material).
export interface PartMaterialPlan {
  material_code: string;
  description: string | null;
  uom: string | null;
  qty_planned_today: number;
  qty_weekly_total: number;
  qty_weekly_used: number; // requested this week (non-cancelled)
  qty_weekly_fed: number; // fed this week (warehouse scans)
  qty_weekly_remaining: number;
  frozen?: boolean; // Stock Control: blocked by admin
  cap_qty?: number | null; // Stock Control: weekly max when capped
}

export interface PartMaterialStock {
  material_code: string;
  description: string | null;
  uom: string | null;
  qty_in_wip: number; // WIP/in-hand subset (storage_bin 325*)
}

// ---- Stock Control (admin) ----

export type RestrictionType = 'BLOCK' | 'CAP';

export interface StockRestriction {
  material_code: string;
  material_desc: string | null;
  uom: string | null;
  part_number_id: number | null; // null = applies to All PNs that use the material
  part_number: string | null;
  scope_label: string; // "All PNs" or a specific part number
  restriction_type: RestrictionType;
  cap_qty: number | null;
  qty_weekly_requested: number;
  qty_weekly_fed: number;
  qty_weekly_pending: number;
  comment?: string | null;
}

export interface RestrictionPnOption {
  part_number_id: number;
  part_number: string;
  production_line: string;
}

export interface RestrictionTarget {
  material_code: string;
  description: string | null;
  uom: string | null;
  part_numbers: RestrictionPnOption[];
}

export interface RestrictionCreate {
  material_code: string;
  part_number_id?: number | null;
  restriction_type: RestrictionType;
  cap_qty?: number | null;
  comment?: string | null;
}

// ---- Requests ----

export type RequestLineStatus = 'SENT' | 'IN_PROGRESS' | 'DONE' | 'NO_STOCK' | 'CANCELLED';

export interface RequestLine {
  id: number;
  request_id: number;
  material_code: string;
  uom: string | null;
  quantity: number;
  qty_fed: number; // how much the warehouse has scanned/fed so far
  status: RequestLineStatus;
  storage_unit: string | null;
  prepared_at: string | null;
  received_at: string | null;
  created_at: string;
}

// Procurement gate for an unplanned request (null for planned requests).
export type UnplannedStatus = 'PENDING' | 'APPROVED' | 'REJECTED';

export interface ProductionRequest {
  id: number;
  production_line_id: number;
  part_number_id: number | null;
  requested_by: number;
  requested_by_name?: string | null;
  requested_by_personnel_id?: string | null;
  note: string | null;
  is_planned: boolean; // false = unplanned request (PN not in this week's plan)
  unplanned_status: UnplannedStatus | null; // procurement gate (unplanned only)
  approved_at: string | null;
  rejected_reason: string | null;
  is_return: boolean;
  source_request_line_id: number | null;
  created_at: string;
  lines: RequestLine[];
}

export interface RequestLineCreate {
  material_code: string;
  quantity: number;
}

export interface RequestCreate {
  production_line_id: number;
  part_number_id?: number | null; // optional: production flow drives off the daily plan
  note?: string | null;
  lines: RequestLineCreate[];
}

export interface ReturnRequestCreate {
  qty_to_return: number;
  cause: string;
  vda_hu_object: string;
  note?: string | null;
}

export interface PreparationRequestCreate {
  production_line_id?: number | null;
  material_code: string;
  quantity: number;
  note?: string | null;
}

export interface MaterialReference {
  material_code: string;
  description: string | null;
  uom: string | null;
}

// ---- Warehouse ----

export interface WarehouseQueueItem {
  request_line_id: number;
  request_id: number;
  production_line_id: number;
  production_line: string;
  part_number_id: number | null;
  part_number: string | null;
  material_code: string;
  material_desc: string | null;
  uom: string | null;
  qty_requested: number;
  qty_fed: number; // fed so far (sum of non-voided scans)
  qty_in_stock: number;
  qty_in_wip: number; // WIP/in-hand subset (storage_bin 325*)
  // Plan context for this material+line+PN, to flag abnormal requests before feeding.
  qty_planned_today: number | null;
  qty_weekly_total: number | null;
  requested_at: string;
  requested_by_name: string; // who raised the request (traceability)
  requested_by_personnel_id: string;
  requested_by_role: Role | null;
  status: RequestLineStatus;
  received_at: string | null;
  is_planned: boolean; // false = unplanned request (PN not in this week's plan)
  // Procurement gate for unplanned rows: PENDING (locked), APPROVED (feedable,
  // timer from approved_at), REJECTED (greyed, with reason). Null for planned rows.
  unplanned_status: UnplannedStatus | null;
  approved_at: string | null;
  rejected_reason: string | null;
  is_return: boolean;
  source_request_line_id: number | null;
  note: string | null;
  actioned_by_name: string | null;
  actioned_at: string | null;
  no_stock_reason: string | null;
  no_stock_by_name: string | null;
  no_stock_at: string | null;
}

export interface NoStockMarkRequest {
  reason: string;
}

export interface NoStockHistoryItem {
  request_line_id: number;
  request_id: number;
  production_line_id: number;
  production_line: string;
  part_number: string | null;
  material_code: string;
  material_desc: string | null;
  uom: string | null;
  qty_requested: number;
  qty_fed: number;
  requested_by_name: string;
  requested_by_personnel_id: string;
  requested_at: string;
  no_stock_reason: string;
  no_stock_by_name: string | null;
  no_stock_at: string;
}

export interface MaterialKpi {
  stock_qty: number;
  week_planned: number;
  requested_today: number;
  fed_this_week: number;
  still_to_feed: number;
}

// Scan one HU box. Material/qty/bin are read from stock by HU on the backend.
export interface ScanRequest {
  hu: string;
  qty?: number | null; // optional partial; defaults to the whole box
  line_id?: number | null; // disambiguate when the material is open on several lines
  part_number_id?: number | null;
  allow_over_feed?: boolean; // MOQ override: feed past what the line still needs
}

export interface ScanResult {
  scan_id: number;
  request_line_id: number;
  material_code: string;
  hu: string;
  storage_bin: string | null;
  qty_scanned: number; // what was actually fed (capped to the remaining need)
  qty_fed: number; // line total fed so far
  qty_requested: number;
  status: RequestLineStatus;
  over_fed_capped: boolean; // true when the scan was capped to avoid over-feeding
  qty_left_in_box: number; // excess not fed, still in the box
  capped: boolean;
  capped_from?: number;
  capped_to?: number;
  cap_message?: string;
}

// Feed a manually-entered box (HU + qty) into a request line — for old/leftover
// stock not in the latest LT10 import. Still capped by the over-feed guard.
export interface ManualBoxRequest {
  hu: string;
  batch: string;
  qty: number;
}

// One available HU box for a material, in FIFO pick order (oldest batch first).
export interface StockBox {
  hu: string;
  batch: string | null;
  storage_bin: string | null;
  storage_type: string | null;
  quantity: number;
  take_first: boolean; // the box to take first per FIFO
}

export interface ScanRecord {
  scan_id: number;
  request_line_id: number;
  hu: string;
  qty_scanned: number;
  storage_bin: string | null;
  scanned_at: string;
  edited_at: string | null; // set when the qty was corrected in place (audit)
}

// Correct a scan's quantity in place. The backend adjusts stock by the delta and
// stamps who/when; the scan is kept (never hard-deleted) and the over-feed guard
// still applies.
export interface ScanEditRequest {
  qty: number;
}

export interface UndoResult {
  scan_id: number;
  request_line_id: number;
  qty_fed: number;
  qty_requested: number;
  status: RequestLineStatus;
}

// ---- Procurement loop (Stage C) ----

export type ProcurementStatus = 'PENDING' | 'APPROVED' | 'REJECTED';

// A team leader's request for more than the weekly quantity, decided by procurement.
export interface ProcurementRequest {
  id: number;
  production_line_id: number;
  production_line: string;
  part_number_id: number;
  part_number: string;
  material_code: string;
  material_desc: string | null;
  uom: string | null;
  qty_requested: number;
  qty_approved: number | null;
  status: ProcurementStatus;
  requested_by_name: string;
  requested_by_personnel_id: string;
  accepted_by: number | null; // user id of the claimer (null until accepted)
  accepted_by_name: string | null; // who claimed it (null until accepted)
  requester_comment: string | null;
  procurement_comment: string | null; // reason / note back
  created_at: string;
  decided_at: string | null;
}

export interface ProcurementRequestCreate {
  production_line_id: number;
  part_number_id: number;
  material_code: string;
  qty_requested: number;
  requester_comment?: string | null;
}

// ---- Control / freeze list (Stage C) ----

export type ControlFlag = 'OVER' | 'AT_LIMIT' | 'NEAR';

export interface ControlMaterialRow {
  production_line_id: number;
  production_line: string;
  part_number_id: number;
  part_number: string;
  material_code: string;
  material_desc: string | null;
  uom: string | null;
  qty_weekly_total: number;
  qty_weekly_used: number;
  qty_weekly_fed: number;
  qty_weekly_remaining: number;
  manual_adjustment: number;
  frozen: boolean;
  flag: ControlFlag;
}

// ---- Freeze by material (V1 Step 7) ----

// A raw material (used in some BOM), for the freeze-by-material picker.
export interface MaterialSearchRow {
  material_code: string;
  description: string | null;
  uom: string | null;
}

// One (line, PN) whose BOM uses a material, with its current freeze state.
export interface MaterialUsageRow {
  production_line_id: number;
  production_line: string;
  part_number_id: number;
  part_number: string;
  qty_per_unit: number | null;
  frozen: boolean;
}

// Everywhere a material is used, plus its current freeze state per PN.
export interface MaterialUsage {
  material_code: string;
  description: string | null;
  uom: string | null;
  usage: MaterialUsageRow[];
}

// Freeze/unfreeze a material — everywhere (part_number_id omitted) or on one PN.
export interface MaterialFreezeSet {
  material_code: string;
  frozen: boolean;
  part_number_id?: number | null;
  comment?: string | null;
}

// ---- Imports (Stage E) ----

export type ImportType = 'plan' | 'lt10' | 'materials';

// Result of one successful upload.
export interface ImportResult {
  import_type: ImportType;
  source_file: string;
  status: string; // "OK"
  rows_loaded: number;
  message: string;
}

// 202 response when a weekly-plan upload is accepted for background import.
export interface PlanImportJob {
  job_id: number;
  status: string; // "PENDING"
}

// Poll response for a background plan import.
export interface PlanImportStatus {
  job_id: number;
  status: string | null; // PENDING | OK | FAILED
  rows_loaded: number | null;
  message: string | null;
  source_file: string | null;
}

// One row of the import history (plan + LT10), newest first.
export interface ImportLogRow {
  id: number;
  import_type: ImportType | null;
  source_file: string | null;
  rows_loaded: number | null;
  status: string | null; // OK | FAILED
  message: string | null;
  imported_by_name: string | null;
  imported_at: string;
}

export interface MaterialCatalogHealth {
  total_materials: number;
  missing_descriptions: number;
  missing_uom: number;
  references_in_operations: number;
  missing_in_catalog: number;
  last_import_at: string | null;
}

export interface MaterialCatalogRebuildResult {
  created: number;
  updated_from_history: number;
  total_references_seen: number;
}

export interface StockManageRow {
  id: number;
  hu: string;
  material_code: string;
  description: string | null;
  storage_bin: string | null;
  storage_type: string | null;
  batch: string;
  quantity: number;
  last_updated: string;
}

export interface StockManageList {
  items: StockManageRow[];
  total: number;
  page: number;
  page_size: number;
}

export interface StockManageCreate {
  material_code: string;
  hu: string;
  storage_bin?: string | null;
  storage_type?: string | null;
  batch?: string;
  quantity: number;
}

export interface StockManageUpdate {
  quantity: number;
  storage_bin?: string | null;
  batch?: string;
}

export type MaterialType = 'FERT' | 'HALB' | 'ROH';
export type RequestScope = 'PREP' | 'TL' | 'BOTH';

export interface MaterialManageRow {
  material_code: string;
  description: string | null;
  uom: string | null;
  material_type: MaterialType | null;
  request_scope: RequestScope | null;
}

export interface MaterialManageList {
  items: MaterialManageRow[];
  total: number;
  page: number;
  page_size: number;
}

export interface MaterialManageUpdate {
  description?: string | null;
  uom?: string | null;
  material_type?: MaterialType | null;
  request_scope?: RequestScope | null;
}

export interface PlanManageRow {
  id: number;
  plan_date: string;
  line_id: number;
  line_name: string;
  part_number_id: number | null;
  part_number: string | null;
  material_code: string;
  description: string | null;
  qty_needed_today: number;
}

export interface PlanManageList {
  week_start: string;
  week_end: string;
  items: PlanManageRow[];
}

export interface PlanManageCreate {
  plan_date: string;
  line_id: number;
  part_number_id: number;
  material_code: string;
  qty_needed_today: number;
}

export interface PlanManageUpdate {
  qty_needed_today: number;
}

// ---- Stock history (Stage E) ----

// Per material, per week: starting − fed = remaining, vs the weekly plan.
export interface StockHistoryRow {
  material_code: string;
  description: string | null;
  uom: string | null;
  qty_planned: number; // weekly plan total (all lines/PNs)
  qty_starting: number; // remaining + fed (back-calculated)
  qty_fed: number; // scanned/fed this week
  qty_remaining: number; // live stock (latest LT10 snapshot)
  flag: 'OVER' | 'UNDER' | null; // vs plan: over = flagged, under = saved
}

export interface StockHistory {
  week_start: string; // Monday of the covered week (YYYY-MM-DD)
  rows: StockHistoryRow[];
}

// One processed request line for the traceability history (read-only).
export interface HistoryItem {
  request_line_id: number;
  request_id: number;
  material_code: string;
  material_desc: string | null;
  uom: string | null;
  production_line: string;
  part_number: string | null;
  qty_requested: number;
  qty_fed: number;
  requested_by_name: string;
  requested_by_personnel_id: string;
  fed_by: string[]; // who physically scanned/fed it
  hus: string[]; // HUs scanned/fed for this line
  batches: string[]; // batch numbers fed
  requested_at: string;
  fed_at: string | null; // time of the last scan (~ when feeding finished)
  received_at: string | null; // destination acknowledgement timestamp
  time_taken_seconds: number | null; // request -> last scan; null if never fed
  result: 'ON_TIME' | 'LATE' | null;
  status: RequestLineStatus;
  is_planned: boolean; // false = unplanned request (shown with an "Unplanned" badge)
}

// Unplanned (Plan B) request item for procurement approval queue.
export interface UnplannedApprovalLine {
  request_line_id: number;
  material_code: string;
  description: string | null;
  uom: string | null;
  quantity: number;
}

export interface UnplannedApprovalLineUpdate {
  request_line_id: number;
  quantity: number;
}

export interface UnplannedApproveRequest {
  lines: UnplannedApprovalLineUpdate[];
}

export interface UnplannedApprovalItem {
  request_id: number;
  requested_by_name: string;
  requested_by_personnel_id: string;
  production_line: string;
  part_number: string | null;
  reason: string | null;
  lines: UnplannedApprovalLine[];
  created_at: string;
}
