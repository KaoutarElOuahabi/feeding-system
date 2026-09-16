"""Warehouse/logistics business logic: the request queue, HU scanning, mark-done.

Stage B — feeding is captured by scanning HU boxes:
  scan HU -> look up material/qty/bin from stock -> attribute to an open request
  line -> record a scan, add to qty_fed, and reduce that HU's stock.

A request line can take many scans; it closes only when the warehouse marks it
DONE (never automatically). The scan's concurrency guard is a single conditional
``UPDATE stock ... WHERE quantity >= :q`` so the same box can't be fed twice.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.orm import Session, aliased

from app.core.dates import plan_week_range, week_start
from app.models.feed_history import FeedHistory
from app.models.master_data import DailyPlan, Material, PartNumber, ProductionLine
from app.models.requests import (
    Request,
    RequestLine,
    RequestLineStatus,
    Scan,
)
from app.models.stock import Stock
from app.models.users import User
from app.schemas.warehouse import (
    FeedHistoryRow,
    HistoryItem,
    MaterialKpiRead,
    NoStockHistoryItem,
    UnplannedApproveRequest,
    ScanRecord,
    ScanResult,
    StockBox,
    UnplannedApprovalItem,
    UnplannedApprovalLine,
    UndoResult,
    WarehouseQueueItem,
)

# Statuses a scan may still feed into.
_OPEN_STATUSES = (RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS)

# Tolerance so floating-point rounding never trips the over-feed guard on an
# exactly-on-target quantity.
_QTY_EPSILON = 1e-9

# Feeding target: a request fed within this window of being sent counts as on time.
_FEEDING_LIMIT = timedelta(hours=2)
# Request lines that belong on the traceability history (everything past "just sent").
_HISTORY_STATUSES = (
    RequestLineStatus.IN_PROGRESS,
    RequestLineStatus.DONE,
    RequestLineStatus.NO_STOCK,
    RequestLineStatus.CANCELLED,
)


def _utcnow_naive() -> datetime:
    # Naive UTC to match the naive DateTime columns / SQLite CURRENT_TIMESTAMP.
    return datetime.now(UTC).replace(tzinfo=None)


def _validate_hu_not_material_code(db: Session, hu: str) -> None:
    """Reject HUs that are actually material codes.

    Scanning a material code as if it were a box barcode is a common operator/import
    error. It can incorrectly feed a request and make the material appear already
    fully fed.
    """
    normalized = hu.strip()
    if not normalized:
        return

    material_exists = db.scalar(
        select(Material.material_code)
        .where(Material.material_code == normalized)
        .limit(1)
    )
    if material_exists is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"HU '{normalized}' looks like a material code, not a box barcode. "
                "Scan the actual box HU or enter a real HU value."
            ),
        )


def _fifo_key(batch: str | None) -> tuple[int, int, str]:
    """FIFO sort key for a box's batch: oldest first.

    "INV-" batches always feed first; then numeric batches smallest-first (smallest
    number = oldest); blank/non-numeric batches last. The trailing 3 components keep
    the order stable and human-sensible within each group.
    """
    b = (batch or "").strip()
    if b.upper().startswith("INV-"):
        tail = b[4:]
        return (0, int(tail) if tail.isdigit() else 0, b)
    if b.isdigit():
        return (1, int(b), b)
    return (2, 0, b)


# The queue filter accepts the four line statuses plus "OPEN" = SENT + IN_PROGRESS,
# so a line stays on the board (with its live qty_fed) while it's being prepared.
_OPEN_FILTER = "OPEN"


def _statuses_for_filter(status: str) -> list[RequestLineStatus]:
    if status == _OPEN_FILTER:
        return [RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS]
    try:
        return [RequestLineStatus(status)]
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail=f"Unknown status filter '{status}'"
        ) from exc


def get_queue(
    db: Session,
    line_id: int | None = None,
    status: str = _OPEN_FILTER,
    planned: bool | None = None,
) -> list[WarehouseQueueItem]:
    """Request lines with feeding progress and current stock, filtered by status.

    Defaults to OPEN (SENT + IN_PROGRESS) so a line stays visible — and its
    qty_fed updates live — while the warehouse scans boxes into it. Pass a single
    status (e.g. DONE) for history. ``planned`` filters by Request.is_planned:
    True = the planned board/queue, False = the Unplanned view, None = both.
    """
    statuses = _statuses_for_filter(status)
    actioned_by_user = aliased(User)
    no_stock_by_user = aliased(User)
    stock_summary = (
        select(
            Stock.material_code.label("material_code"),
            func.sum(Stock.quantity).label("qty_in_stock"),
            func.sum(
                case((Stock.storage_bin.like("325%"), Stock.quantity), else_=0)
            ).label("qty_in_wip"),
        )
        .group_by(Stock.material_code)
        .subquery()
    )

    # Plan context per (part_number, material), matching how the weekly limit the
    # team leader is held to is tracked. Lets the warehouse compare a requested
    # quantity against today's plan and the whole week's plan before feeding.
    today = datetime.now(UTC).date()
    plan_start, plan_end = plan_week_range(today)
    planned_today = (
        select(
            DailyPlan.part_number_id.label("part_number_id"),
            DailyPlan.material_code.label("material_code"),
            func.sum(DailyPlan.qty_needed_today).label("qty"),
        )
        .where(DailyPlan.plan_date == today)
        .group_by(DailyPlan.part_number_id, DailyPlan.material_code)
        .subquery()
    )
    weekly_total = (
        select(
            DailyPlan.part_number_id.label("part_number_id"),
            DailyPlan.material_code.label("material_code"),
            func.sum(DailyPlan.qty_needed_today).label("qty"),
        )
        .where(DailyPlan.plan_date >= plan_start, DailyPlan.plan_date < plan_end)
        .group_by(DailyPlan.part_number_id, DailyPlan.material_code)
        .subquery()
    )

    stmt = (
        select(
            RequestLine.id.label("request_line_id"),
            Request.id.label("request_id"),
            ProductionLine.id.label("production_line_id"),
            ProductionLine.name.label("production_line"),
            Request.part_number_id.label("part_number_id"),
            PartNumber.part_number.label("part_number"),
            RequestLine.material_code.label("material_code"),
            Material.description.label("material_desc"),
            Material.uom.label("uom"),
            RequestLine.quantity.label("qty_requested"),
            RequestLine.qty_fed.label("qty_fed"),
            stock_summary.c.qty_in_stock.label("qty_in_stock"),
            stock_summary.c.qty_in_wip.label("qty_in_wip"),
            planned_today.c.qty.label("qty_planned_today"),
            weekly_total.c.qty.label("qty_weekly_total"),
            Request.created_at.label("requested_at"),
            User.full_name.label("requested_by_name"),
            User.personnel_id.label("requested_by_personnel_id"),
            User.role.label("requested_by_role"),
            RequestLine.status.label("status"),
            RequestLine.received_at.label("received_at"),
            Request.is_planned.label("is_planned"),
            Request.unplanned_status.label("unplanned_status"),
            Request.approved_at.label("approved_at"),
            Request.rejected_reason.label("rejected_reason"),
            Request.is_return.label("is_return"),
            Request.source_request_line_id.label("source_request_line_id"),
            Request.note.label("note"),
            actioned_by_user.full_name.label("actioned_by_name"),
            RequestLine.prepared_at.label("actioned_at"),
            RequestLine.no_stock_reason.label("no_stock_reason"),
            no_stock_by_user.full_name.label("no_stock_by_name"),
            RequestLine.no_stock_at.label("no_stock_at"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .join(User, User.id == Request.requested_by)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .outerjoin(actioned_by_user, actioned_by_user.id == RequestLine.prepared_by)
        .outerjoin(no_stock_by_user, no_stock_by_user.id == RequestLine.no_stock_by)
        .outerjoin(stock_summary, stock_summary.c.material_code == RequestLine.material_code)
        .outerjoin(
            planned_today,
            and_(
                planned_today.c.part_number_id == Request.part_number_id,
                planned_today.c.material_code == RequestLine.material_code,
            ),
        )
        .outerjoin(
            weekly_total,
            and_(
                weekly_total.c.part_number_id == Request.part_number_id,
                weekly_total.c.material_code == RequestLine.material_code,
            ),
        )
        .where(RequestLine.status.in_(statuses))
        .where(
            # Unplanned requests (is_planned=False) are excluded unless
            # they've been APPROVED by procurement. Planned requests are always included.
            ~(
                (Request.is_planned.is_(False))
                & (Request.unplanned_status != "APPROVED")
            )
        )
        .where(Request.is_return.is_(False))
        .order_by(Request.created_at, RequestLine.id)
    )
    if line_id is not None:
        stmt = stmt.where(Request.production_line_id == line_id)
    if planned is not None:
        stmt = stmt.where(Request.is_planned.is_(planned))

    rows = db.execute(stmt).all()
    return [
        WarehouseQueueItem(
            request_line_id=row.request_line_id,
            request_id=row.request_id,
            production_line_id=row.production_line_id,
            production_line=row.production_line,
            part_number_id=row.part_number_id,
            part_number=row.part_number,
            material_code=row.material_code,
            material_desc=row.material_desc,
            uom=row.uom,
            qty_requested=float(row.qty_requested),
            qty_fed=float(row.qty_fed),
            qty_in_stock=float(row.qty_in_stock) if row.qty_in_stock is not None else 0.0,
            qty_in_wip=float(row.qty_in_wip) if row.qty_in_wip is not None else 0.0,
            qty_planned_today=(
                float(row.qty_planned_today) if row.qty_planned_today is not None else None
            ),
            qty_weekly_total=(
                float(row.qty_weekly_total) if row.qty_weekly_total is not None else None
            ),
            requested_at=row.requested_at,
            requested_by_name=row.requested_by_name,
            requested_by_personnel_id=row.requested_by_personnel_id,
            requested_by_role=row.requested_by_role,
            status=row.status,
            received_at=row.received_at,
            is_planned=row.is_planned,
            unplanned_status=row.unplanned_status,
            approved_at=row.approved_at,
            rejected_reason=row.rejected_reason,
            is_return=row.is_return,
            source_request_line_id=row.source_request_line_id,
            note=row.note,
            actioned_by_name=row.actioned_by_name,
            actioned_at=row.actioned_at,
            no_stock_reason=row.no_stock_reason,
            no_stock_by_name=row.no_stock_by_name,
            no_stock_at=row.no_stock_at,
        )
        for row in rows
    ]


def get_material_kpi(
    db: Session,
    material_code: str,
    line_id: int,
    part_number_id: int | None = None,
) -> MaterialKpiRead:
    """Live warehouse KPIs for one material + line (+ optional part number).

    When a part number is supplied, figures are scoped to (line, PN, material) so
    shared raw materials do not leak demand/feed between different planned PNs.
    """
    today = datetime.now(UTC).date()
    day_start = datetime.combine(today, time.min)
    day_end = day_start + timedelta(days=1)
    week_start_date = week_start(today)
    week_start_dt = datetime.combine(week_start_date, time.min)
    plan_start, plan_end = plan_week_range(today)

    stock_qty = float(
        db.scalar(
            select(func.coalesce(func.sum(Stock.quantity), 0)).where(
                Stock.material_code == material_code
            )
        )
        or 0
    )

    week_plan_stmt = select(func.coalesce(func.sum(DailyPlan.qty_needed_today), 0)).where(
        DailyPlan.material_code == material_code,
        DailyPlan.production_line_id == line_id,
        DailyPlan.plan_date >= plan_start,
        DailyPlan.plan_date < plan_end,
    )
    if part_number_id is not None:
        week_plan_stmt = week_plan_stmt.where(DailyPlan.part_number_id == part_number_id)
    week_planned = float(db.scalar(week_plan_stmt) or 0)

    requested_today_stmt = (
        select(func.coalesce(func.sum(RequestLine.quantity), 0))
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            RequestLine.material_code == material_code,
            Request.production_line_id == line_id,
            Request.created_at >= day_start,
            Request.created_at < day_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
    )
    if part_number_id is not None:
        requested_today_stmt = requested_today_stmt.where(
            Request.part_number_id == part_number_id
        )
    requested_today = float(db.scalar(requested_today_stmt) or 0)

    # Actual fed quantity is the sum of non-voided scans performed this week.
    # This excludes merely requested quantities that have not been physically fed.
    fed_this_week_stmt = (
        select(func.coalesce(func.sum(Scan.qty_scanned), 0))
        .join(RequestLine, RequestLine.id == Scan.request_line_id)
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            RequestLine.material_code == material_code,
            Request.production_line_id == line_id,
            Scan.scanned_at >= week_start_dt,
            Scan.voided.is_(False),
            Request.is_return.is_(False),
        )
    )
    if part_number_id is not None:
        fed_this_week_stmt = fed_this_week_stmt.where(
            Request.part_number_id == part_number_id
        )
    fed_this_week = float(db.scalar(fed_this_week_stmt) or 0)

    still_to_feed = max(week_planned - fed_this_week, 0.0)
    return MaterialKpiRead(
        stock_qty=stock_qty,
        week_planned=week_planned,
        requested_today=requested_today,
        fed_this_week=fed_this_week,
        still_to_feed=still_to_feed,
    )


def get_return_lines(db: Session, status_filter: str = "PENDING") -> list[WarehouseQueueItem]:
    """Return request lines for the returns board (pending + history)."""
    actioned_by_user = aliased(User)
    stock_summary = (
        select(
            Stock.material_code.label("material_code"),
            func.sum(Stock.quantity).label("qty_in_stock"),
            func.sum(
                case((Stock.storage_bin.like("325%"), Stock.quantity), else_=0)
            ).label("qty_in_wip"),
        )
        .group_by(Stock.material_code)
        .subquery()
    )

    stmt = (
        select(
            RequestLine.id.label("request_line_id"),
            Request.id.label("request_id"),
            ProductionLine.id.label("production_line_id"),
            ProductionLine.name.label("production_line"),
            PartNumber.part_number.label("part_number"),
            RequestLine.material_code.label("material_code"),
            Material.description.label("material_desc"),
            Material.uom.label("uom"),
            RequestLine.quantity.label("qty_requested"),
            RequestLine.qty_fed.label("qty_fed"),
            stock_summary.c.qty_in_stock.label("qty_in_stock"),
            stock_summary.c.qty_in_wip.label("qty_in_wip"),
            Request.created_at.label("requested_at"),
            User.full_name.label("requested_by_name"),
            User.personnel_id.label("requested_by_personnel_id"),
            RequestLine.status.label("status"),
            RequestLine.received_at.label("received_at"),
            Request.is_planned.label("is_planned"),
            Request.unplanned_status.label("unplanned_status"),
            Request.approved_at.label("approved_at"),
            Request.rejected_reason.label("rejected_reason"),
            Request.is_return.label("is_return"),
            Request.source_request_line_id.label("source_request_line_id"),
            Request.note.label("note"),
            actioned_by_user.full_name.label("actioned_by_name"),
            RequestLine.prepared_at.label("actioned_at"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .join(User, User.id == Request.requested_by)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .outerjoin(actioned_by_user, actioned_by_user.id == RequestLine.prepared_by)
        .outerjoin(stock_summary, stock_summary.c.material_code == RequestLine.material_code)
        .where(Request.is_return.is_(True))
        .order_by(Request.created_at.desc(), RequestLine.id.desc())
    )

    if status_filter == "PENDING":
        stmt = stmt.where(RequestLine.status == RequestLineStatus.SENT)
    elif status_filter == "HISTORY":
        stmt = stmt.where(
            RequestLine.status.in_([RequestLineStatus.DONE, RequestLineStatus.CANCELLED])
        )
    elif status_filter != "ALL":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "status must be one of: PENDING, HISTORY, ALL",
        )

    rows = db.execute(stmt).all()
    return [
        WarehouseQueueItem(
            request_line_id=row.request_line_id,
            request_id=row.request_id,
            production_line_id=row.production_line_id,
            production_line=row.production_line,
            part_number=row.part_number,
            material_code=row.material_code,
            material_desc=row.material_desc,
            uom=row.uom,
            qty_requested=float(row.qty_requested),
            qty_fed=float(row.qty_fed),
            qty_in_stock=float(row.qty_in_stock) if row.qty_in_stock is not None else 0.0,
            qty_in_wip=float(row.qty_in_wip) if row.qty_in_wip is not None else 0.0,
            qty_planned_today=None,
            qty_weekly_total=None,
            requested_at=row.requested_at,
            requested_by_name=row.requested_by_name,
            requested_by_personnel_id=row.requested_by_personnel_id,
            status=row.status,
            received_at=row.received_at,
            is_planned=row.is_planned,
            unplanned_status=row.unplanned_status,
            approved_at=row.approved_at,
            rejected_reason=row.rejected_reason,
            is_return=row.is_return,
            source_request_line_id=row.source_request_line_id,
            note=row.note,
            actioned_by_name=row.actioned_by_name,
            actioned_at=row.actioned_at,
            no_stock_reason=None,
            no_stock_by_name=None,
            no_stock_at=None,
        )
        for row in rows
    ]


def scan_hu(
    db: Session,
    user: User,
    hu: str,
    qty: float | None = None,
    line_id: int | None = None,
    part_number_id: int | None = None,
    allow_over_feed: bool = False,
) -> ScanResult:
    """Feed one HU box into the open request line for its material.

    Looks the box up in stock by HU (material, quantity, bin), attributes it to
    the oldest open line for that material, records a scan, adds to qty_fed, and
    decrements that HU's stock. Concurrency-safe: the stock decrement is a single
    conditional UPDATE, so two scans of the same box never double-feed.

    ``allow_over_feed`` is an explicit MOQ override: when true, the over-feed
    guard (and the "already fully fed" block) are skipped and the full attempted
    quantity is fed, even past what the line still needs — for packs/boxes that
    can't be split because the requester didn't know the supplier's MOQ.
    """
    user_id = user.id
    now = _utcnow_naive()

    # Release the auth read lock so the write below can take the lock directly.
    db.commit()

    _validate_hu_not_material_code(db, hu)

    # The physical box: pick a positive-qty HU row first. If none exists but the
    # HU is present, it is empty; if no HU rows exist at all, it's unknown.
    box = db.scalar(
        select(Stock)
        .where(Stock.hu == hu, Stock.quantity > 0)
        .order_by(Stock.id.desc())
        .limit(1)
    )
    if box is None:
        hu_exists = db.scalar(select(Stock.id).where(Stock.hu == hu).limit(1))
        if hu_exists is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown HU '{hu}'")
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"HU '{hu}' is empty")
    stock_id = box.id
    material_code = box.material_code
    storage_bin = box.storage_bin
    box_batch = box.batch  # captured now so the scan keeps exact batch traceability
    available = float(box.quantity)
    scan_qty = available if qty is None else float(qty)
    if scan_qty > available:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"HU '{hu}' has only {available} available, cannot feed {scan_qty}",
        )

    # The line to feed: oldest open line for this material (optionally on a line).
    # Planned and unplanned requests are both immediately feedable in V1.
    target_stmt = (
        select(RequestLine.id)
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            RequestLine.material_code == material_code,
            RequestLine.status.in_(_OPEN_STATUSES),
            RequestLine.qty_fed < RequestLine.quantity,
            Request.is_return.is_(False),
            ~(
                (Request.is_planned.is_(False))
                & (Request.unplanned_status != "APPROVED")
            ),
        )
        .order_by(Request.created_at, RequestLine.id)
        .limit(1)
    )
    if line_id is not None:
        target_stmt = target_stmt.where(Request.production_line_id == line_id)
    if part_number_id is not None:
        target_stmt = target_stmt.where(Request.part_number_id == part_number_id)
    target_id = db.scalar(target_stmt)
    if target_id is None:
        completed_stmt = (
            select(RequestLine.id)
            .join(Request, Request.id == RequestLine.request_id)
            .where(
                RequestLine.material_code == material_code,
                RequestLine.status.in_(_OPEN_STATUSES),
                RequestLine.qty_fed >= RequestLine.quantity,
                Request.is_return.is_(False),
                ~(
                    (Request.is_planned.is_(False))
                    & (Request.unplanned_status != "APPROVED")
                ),
            )
            .order_by(Request.created_at, RequestLine.id)
            .limit(1)
        )
        target_id = db.scalar(completed_stmt)
        if target_id is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                f"No open request line for material {material_code}",
            )

    # Over-feed guard (V1 Step 2): never feed more than this line still needs,
    # unless the operator explicitly opts in via ``allow_over_feed`` (MOQ override).
    # Cap the scan to the remaining needed qty (requested - already fed) — the
    # excess stays in the box. A line already fully fed takes nothing more, unless
    # overridden.
    needed = db.execute(
        select(RequestLine.quantity, RequestLine.qty_fed).where(RequestLine.id == target_id)
    ).one()
    remaining_needed = float(needed.quantity) - float(needed.qty_fed)
    if remaining_needed <= _QTY_EPSILON and not allow_over_feed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Request for {material_code} is already fully fed "
            f"({float(needed.qty_fed):g} of {float(needed.quantity):g}) — nothing more needed.",
        )
    attempted_qty = scan_qty
    if allow_over_feed:
        over_fed_capped = False
        qty_left_in_box = 0.0
        capped_from = None
        capped_to = None
        cap_message = None
    else:
        over_fed_capped = scan_qty > remaining_needed + _QTY_EPSILON
        if over_fed_capped:
            scan_qty = remaining_needed
        qty_left_in_box = attempted_qty - scan_qty
        capped_from = attempted_qty if over_fed_capped else None
        capped_to = scan_qty if over_fed_capped else None
        cap_message = None
        if over_fed_capped:
            cap_message = (
                f"Box has {attempted_qty:g} units — fed only {scan_qty:g} "
                f"(remaining needed). {qty_left_in_box:g} units remain in the box."
            )

    db.commit()  # release the read lock before the conditional write

    # Atomic guard: consume the box only if it still holds enough — the loser of a
    # race matches 0 rows and gets a clean 409 instead of a double-feed.
    consumed = db.execute(
        update(Stock)
        .where(Stock.id == stock_id, Stock.quantity >= scan_qty)
        .values(quantity=Stock.quantity - scan_qty, last_updated=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if consumed == 0:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"HU '{hu}' was already scanned or no longer has enough stock",
        )

    db.add(
        Scan(
            request_line_id=target_id,
            hu=hu,
            qty_scanned=scan_qty,
            storage_bin=storage_bin,
            batch=box_batch,
            scanned_by=user_id,
        )
    )
    db.execute(
        update(RequestLine)
        .where(RequestLine.id == target_id)
        .values(
            qty_fed=RequestLine.qty_fed + scan_qty,
            prepared_by=user_id,
            storage_unit=storage_bin,
            status=case(
                (RequestLine.status == RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS),
                else_=RequestLine.status,
            ),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()

    line = db.get(RequestLine, target_id)
    scan = db.scalar(
        select(Scan).where(Scan.request_line_id == target_id).order_by(Scan.id.desc()).limit(1)
    )
    return ScanResult(
        scan_id=scan.id,
        request_line_id=line.id,
        material_code=line.material_code,
        hu=hu,
        storage_bin=storage_bin,
        qty_scanned=scan_qty,
        qty_fed=float(line.qty_fed),
        qty_requested=float(line.quantity),
        status=line.status,
        over_fed_capped=over_fed_capped,
        qty_left_in_box=qty_left_in_box,
        capped=over_fed_capped,
        capped_from=capped_from,
        capped_to=capped_to,
        cap_message=cap_message,
    )


def add_manual_box(
    db: Session,
    user: User,
    request_line_id: int,
    hu: str,
    batch: str,
    qty: float,
) -> ScanResult:
    """Feed a manually-entered box (HU + batch + qty) into a specific request line.

    For old/leftover stock not captured in the latest LT10 import: there's no Stock
    row to look up or decrement — the warehouse vouches for the physical box. The
    feed is still recorded as a Scan (full traceability) and goes through the SAME
    over-feed guard as a normal scan: capped to the line's remaining need, and a
    fully-fed line takes nothing more. (Undoing such a scan will materialise the box
    as tracked stock, which is fine — it physically exists.)
    """
    now = _utcnow_naive()
    if qty <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Quantity must be positive")

    _validate_hu_not_material_code(db, hu)

    cleaned_batch = batch.strip()
    if not cleaned_batch:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Batch is required")

    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    if line.status not in _OPEN_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot feed a {line.status} line"
        )

    # Over-feed guard (same rule as scan_hu): never feed more than still needed.
    remaining_needed = float(line.quantity) - float(line.qty_fed)
    if remaining_needed <= _QTY_EPSILON:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Request for {line.material_code} is already fully fed "
            f"({float(line.qty_fed):g} of {float(line.quantity):g}) — nothing more needed.",
        )
    attempted_qty = float(qty)
    over_fed_capped = attempted_qty > remaining_needed + _QTY_EPSILON
    scan_qty = remaining_needed if over_fed_capped else attempted_qty
    qty_left_in_box = attempted_qty - scan_qty

    db.add(
        Scan(
            request_line_id=line.id,
            hu=hu,
            qty_scanned=scan_qty,
            storage_bin=None,
            batch=cleaned_batch,
            scanned_by=user.id,
        )
    )
    db.execute(
        update(RequestLine)
        .where(RequestLine.id == line.id)
        .values(
            qty_fed=RequestLine.qty_fed + scan_qty,
            prepared_by=user.id,
            status=case(
                (RequestLine.status == RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS),
                else_=RequestLine.status,
            ),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()

    # `line` was loaded before the Core UPDATE; reload it (the session keeps
    # instances on commit, so it would otherwise hold the stale qty_fed).
    db.refresh(line)
    scan = db.scalar(
        select(Scan).where(Scan.request_line_id == line.id).order_by(Scan.id.desc()).limit(1)
    )
    return ScanResult(
        scan_id=scan.id,
        request_line_id=line.id,
        material_code=line.material_code,
        hu=hu,
        storage_bin=None,
        qty_scanned=scan_qty,
        qty_fed=float(line.qty_fed),
        qty_requested=float(line.quantity),
        status=line.status,
        over_fed_capped=over_fed_capped,
        qty_left_in_box=qty_left_in_box,
    )


def _freeze_feed_history(db: Session, line: RequestLine, closed_by: User) -> int:
    """Write a permanent feed_history row per non-voided scan on a closing line.

    Each row is a frozen snapshot of the box as fed (material, batch, HU, qty, the
    line/PN it fed, who fed it and when), filed under the feed date. Labels are
    denormalised so the record stays readable even if master data later changes.

    Idempotent: a scan already in feed_history is skipped, so re-closing a line can
    never duplicate the record. Returns how many rows were written. This table is
    intentionally untouched by the LT10/plan imports — it must survive a re-import.
    """
    scans = db.scalars(
        select(Scan).where(Scan.request_line_id == line.id, Scan.voided.is_(False))
    ).all()
    if not scans:
        return 0  # line closed without feeding anything — nothing to freeze

    already_frozen = set(
        db.scalars(
            select(FeedHistory.scan_id).where(
                FeedHistory.scan_id.in_([s.id for s in scans])
            )
        ).all()
    )

    request = db.get(Request, line.request_id)
    material = db.get(Material, line.material_code)
    line_name: str | None = None
    part_number: str | None = None
    if request is not None:
        if request.production_line_id is not None:
            pl = db.get(ProductionLine, request.production_line_id)
            line_name = pl.name if pl else None
        if request.part_number_id is not None:
            pn = db.get(PartNumber, request.part_number_id)
            part_number = pn.part_number if pn else None

    feeder_cache: dict[int, User | None] = {}
    written = 0
    for s in scans:
        if s.id in already_frozen:
            continue
        if s.scanned_by not in feeder_cache:
            feeder_cache[s.scanned_by] = db.get(User, s.scanned_by)
        feeder = feeder_cache[s.scanned_by]
        db.add(
            FeedHistory(
                feed_date=s.scanned_at.date(),
                material_code=line.material_code,
                material_desc=material.description if material else None,
                batch=s.batch,
                hu=s.hu,
                qty=s.qty_scanned,
                uom=material.uom if material else None,
                production_line_id=request.production_line_id if request else None,
                production_line=line_name,
                part_number_id=request.part_number_id if request else None,
                part_number=part_number,
                fed_by=s.scanned_by,
                fed_by_name=feeder.full_name if feeder else None,
                fed_by_personnel_id=feeder.personnel_id if feeder else None,
                fed_at=s.scanned_at,
                request_id=line.request_id,
                request_line_id=line.id,
                scan_id=s.id,
                qty_requested=line.quantity,
                closed_by=closed_by.id,
            )
        )
        written += 1
    return written


def mark_done(db: Session, user: User, request_line_id: int) -> RequestLine:
    """Close a request line (warehouse judgment) — only an open line can be closed.

    Closing freezes every non-voided scan into ``feed_history`` (the permanent feed
    record), in the same transaction as the status change.
    """
    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    if line.status not in _OPEN_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot mark a {line.status} line done"
        )
    if float(line.qty_fed) <= _QTY_EPSILON and float(line.quantity) > _QTY_EPSILON:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot mark done - nothing has been fed yet for this line. "
            "Scan at least one HU box first.",
        )
    line.status = RequestLineStatus.DONE
    line.prepared_by = user.id
    line.prepared_at = _utcnow_naive()
    _freeze_feed_history(db, line, user)
    db.commit()
    db.refresh(line)
    return line


def mark_no_stock(db: Session, user: User, request_line_id: int, reason: str) -> RequestLine:
    """Mark an open line as no-stock and move it out of the active queue."""
    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    if line.status not in _OPEN_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot mark a {line.status} line as no stock",
        )

    cleaned_reason = reason.strip()
    if not cleaned_reason:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "No-stock reason is required",
        )

    now = _utcnow_naive()
    line.status = RequestLineStatus.NO_STOCK
    line.no_stock_reason = cleaned_reason
    line.no_stock_by = user.id
    line.no_stock_at = now
    # Keep "actioned by/at" consistent with other queue actions.
    line.prepared_by = user.id
    line.prepared_at = now
    db.commit()
    db.refresh(line)
    return line


def list_feed_history(
    db: Session,
    day: date | None = None,
    line_id: int | None = None,
    material: str | None = None,
    limit: int = 500,
) -> list[FeedHistoryRow]:
    """Read the permanent frozen feed record, newest first. Optional date/line/material filter."""
    query = select(FeedHistory)
    if day is not None:
        query = query.where(FeedHistory.feed_date == day)
    if line_id is not None:
        query = query.where(FeedHistory.production_line_id == line_id)
    if material is not None:
        query = query.where(FeedHistory.material_code == material)
    query = query.order_by(
        FeedHistory.feed_date.desc(), FeedHistory.id.desc()
    ).limit(limit)
    rows = db.scalars(query).all()
    return [
        FeedHistoryRow(
            id=r.id,
            feed_date=r.feed_date,
            material_code=r.material_code,
            material_desc=r.material_desc,
            batch=r.batch,
            hu=r.hu,
            qty=float(r.qty),
            uom=r.uom,
            production_line=r.production_line,
            part_number=r.part_number,
            fed_by_name=r.fed_by_name,
            fed_by_personnel_id=r.fed_by_personnel_id,
            fed_at=r.fed_at,
            request_line_id=r.request_line_id,
            qty_requested=float(r.qty_requested) if r.qty_requested is not None else None,
        )
        for r in rows
    ]


def list_scans(db: Session, request_line_id: int) -> list[ScanRecord]:
    """Active (non-voided) scans on a request line, newest first — for review/undo."""
    if db.get(RequestLine, request_line_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    scans = db.scalars(
        select(Scan)
        .where(Scan.request_line_id == request_line_id, Scan.voided.is_(False))
        .order_by(Scan.id.desc())
    ).all()
    return [
        ScanRecord(
            scan_id=s.id,
            request_line_id=s.request_line_id,
            hu=s.hu,
            qty_scanned=float(s.qty_scanned),
            storage_bin=s.storage_bin,
            scanned_at=s.scanned_at,
            edited_at=s.edited_at,
        )
        for s in scans
    ]


def list_boxes(db: Session, request_line_id: int) -> list[StockBox]:
    """Available HU boxes for a request line's material, in FIFO pick order.

    Sorted by batch: "INV-" first, then numeric smallest-first (oldest). The first
    box is flagged ``take_first`` ("take this first"); the batch shows on every box.
    """
    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    boxes = db.scalars(
        select(Stock).where(Stock.material_code == line.material_code, Stock.quantity > 0)
    ).all()
    boxes = sorted(boxes, key=lambda s: _fifo_key(s.batch))
    return [
        StockBox(
            hu=b.hu,
            batch=b.batch or None,
            storage_bin=b.storage_bin,
            storage_type=b.storage_type,
            quantity=float(b.quantity),
            take_first=(i == 0),
        )
        for i, b in enumerate(boxes)
    ]


def undo_scan(db: Session, user: User, scan_id: int) -> UndoResult:
    """Reverse a mis-scan. Never hard-deletes: the scan is marked voided.

    Restores the HU's stock, subtracts qty_scanned from the line's qty_fed, and —
    if the line had no other fed scans left — sends it back to SENT. Only allowed
    while the line is still open (SENT/IN_PROGRESS); close it again afterwards.
    """
    now = _utcnow_naive()

    scan = db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scan not found")
    if scan.voided:
        raise HTTPException(status.HTTP_409_CONFLICT, "Scan already undone")

    line = db.get(RequestLine, scan.request_line_id)
    if line.status not in _OPEN_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot undo a scan on a {line.status} line — reopen it first",
        )

    qty = scan.qty_scanned

    # Put the stock back on the exact box it came from (material + bin + HU + batch).
    restored = db.execute(
        update(Stock)
        .where(
            Stock.hu == scan.hu,
            Stock.material_code == line.material_code,
            Stock.storage_bin == scan.storage_bin,
            Stock.batch == scan.batch,
        )
        .values(quantity=Stock.quantity + qty, last_updated=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if restored == 0:
        # The box row was re-imported away; recreate it so the stock isn't lost.
        db.add(
            Stock(
                material_code=line.material_code,
                storage_bin=scan.storage_bin,
                hu=scan.hu,
                batch=scan.batch,
                quantity=qty,
                last_updated=now,
            )
        )

    scan.voided = True
    scan.voided_by = user.id
    scan.voided_at = now

    new_fed = line.qty_fed - qty
    line.qty_fed = new_fed if new_fed > 0 else 0
    # If nothing is fed anymore, the line is open again as if never touched.
    if line.qty_fed == 0:
        line.status = RequestLineStatus.SENT

    db.commit()
    db.refresh(line)
    return UndoResult(
        scan_id=scan_id,
        request_line_id=line.id,
        qty_fed=float(line.qty_fed),
        qty_requested=float(line.quantity),
        status=line.status,
    )


def edit_scan(db: Session, user: User, scan_id: int, new_qty: float) -> ScanResult:
    """Correct a scan's quantity in place, adjusting stock by the delta.

    Never hard-deletes: the scan row is kept and stamped with edited_by/edited_at.
    Feeding more pulls the delta from the same box; reducing gives it back (a box
    re-imported away, or a manual/untracked box, is materialised on give-back, like
    undo). An edit may not push the line past its requested qty (over-feed guard).
    Only allowed while the line is still open (SENT/IN_PROGRESS).
    """
    now = _utcnow_naive()
    new_qty = float(new_qty)
    if new_qty <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Quantity must be positive")

    scan = db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scan not found")
    if scan.voided:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot edit an undone scan")

    line = db.get(RequestLine, scan.request_line_id)
    if line.status not in _OPEN_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot edit a scan on a {line.status} line — reopen it first",
        )

    old_qty = float(scan.qty_scanned)
    delta = new_qty - old_qty
    if abs(delta) <= _QTY_EPSILON:
        return ScanResult(
            scan_id=scan.id,
            request_line_id=line.id,
            material_code=line.material_code,
            hu=scan.hu,
            storage_bin=scan.storage_bin,
            qty_scanned=old_qty,
            qty_fed=float(line.qty_fed),
            qty_requested=float(line.quantity),
            status=line.status,
        )

    # Over-feed guard: an edit may not push the line past what was requested.
    projected_fed = float(line.qty_fed) - old_qty + new_qty
    if projected_fed > float(line.quantity) + _QTY_EPSILON:
        max_settable = float(line.quantity) - (float(line.qty_fed) - old_qty)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Editing to {new_qty:g} would over-feed {line.material_code} "
            f"({projected_fed:g} of {float(line.quantity):g}); the most you can set "
            f"here is {max_settable:g}.",
        )

    box_filter = (
        Stock.hu == scan.hu,
        Stock.material_code == line.material_code,
        Stock.storage_bin == scan.storage_bin,
        Stock.batch == scan.batch,
    )
    if delta > 0:
        # Feed the delta more — only if the source box still holds it.
        consumed = db.execute(
            update(Stock)
            .where(*box_filter, Stock.quantity >= delta)
            .values(quantity=Stock.quantity - delta, last_updated=now)
            .execution_options(synchronize_session=False)
        ).rowcount
        if consumed == 0:
            # The box exists but lacks stock -> reject; truly missing -> untracked
            # (manual) box, allow the increase (the warehouse vouches for it).
            if db.scalar(select(Stock.id).where(*box_filter)) is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"HU '{scan.hu}' doesn't have {delta:g} more to add.",
                )
    else:
        give_back = -delta
        restored = db.execute(
            update(Stock)
            .where(*box_filter)
            .values(quantity=Stock.quantity + give_back, last_updated=now)
            .execution_options(synchronize_session=False)
        ).rowcount
        if restored == 0:
            db.add(
                Stock(
                    material_code=line.material_code,
                    storage_bin=scan.storage_bin,
                    hu=scan.hu,
                    batch=scan.batch,
                    quantity=give_back,
                    last_updated=now,
                )
            )

    scan.qty_scanned = new_qty
    scan.edited_by = user.id
    scan.edited_at = now
    db.execute(
        update(RequestLine)
        .where(RequestLine.id == line.id)
        .values(qty_fed=RequestLine.qty_fed + delta)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(line)
    db.refresh(scan)
    return ScanResult(
        scan_id=scan.id,
        request_line_id=line.id,
        material_code=line.material_code,
        hu=scan.hu,
        storage_bin=scan.storage_bin,
        qty_scanned=new_qty,
        qty_fed=float(line.qty_fed),
        qty_requested=float(line.quantity),
        status=line.status,
    )


def get_history(
    db: Session,
    day: date | None = None,
    day_from: date | None = None,
    day_to: date | None = None,
    line_id: int | None = None,
    result: str | None = None,
    min_time_taken_hours: float | None = None,
    max_time_taken_hours: float | None = None,
) -> list[HistoryItem]:
    """Traceability history for a day: processed lines with who/when/on-time.

    Covers IN_PROGRESS, DONE and CANCELLED lines whose request was created on
    ``day`` (defaults to today, UTC). For each line it gathers who physically fed
    it (scanners), the batches fed, the time of the last scan as the "fed" time,
    and an ON_TIME / LATE verdict against the 2h target. ``result`` filters to
    ON_TIME or LATE; ``min_time_taken_hours``/``max_time_taken_hours`` restrict to
    a time-taken range (either bound may be omitted); read-only.
    """
    if min_time_taken_hours is not None and min_time_taken_hours < 0:
        raise HTTPException(
            status_code=422,
            detail="min_time_taken_hours must be >= 0",
        )
    if max_time_taken_hours is not None and max_time_taken_hours < 0:
        raise HTTPException(
            status_code=422,
            detail="max_time_taken_hours must be >= 0",
        )
    if (
        min_time_taken_hours is not None
        and max_time_taken_hours is not None
        and min_time_taken_hours > max_time_taken_hours
    ):
        raise HTTPException(
            status_code=422,
            detail="min_time_taken_hours cannot be greater than max_time_taken_hours",
        )

    day_start: datetime | None = None
    day_end: datetime | None = None
    if day is not None:
        day_start = datetime.combine(day, time.min)
        day_end = day_start + timedelta(days=1)
    elif day_from is not None or day_to is not None:
        if day_from is not None and day_to is not None and day_from > day_to:
            raise HTTPException(
                status_code=422,
                detail="day_from cannot be after day_to",
            )
        if day_from is not None:
            day_start = datetime.combine(day_from, time.min)
        if day_to is not None:
            day_end = datetime.combine(day_to, time.min) + timedelta(days=1)

    stmt = (
        select(
            RequestLine.id.label("request_line_id"),
            Request.id.label("request_id"),
            RequestLine.material_code.label("material_code"),
            Material.description.label("material_desc"),
            Material.uom.label("uom"),
            ProductionLine.name.label("production_line"),
            PartNumber.part_number.label("part_number"),
            RequestLine.quantity.label("qty_requested"),
            RequestLine.qty_fed.label("qty_fed"),
            User.full_name.label("requested_by_name"),
            User.personnel_id.label("requested_by_personnel_id"),
            Request.created_at.label("requested_at"),
            RequestLine.received_at.label("received_at"),
            RequestLine.status.label("status"),
            Request.is_planned.label("is_planned"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .join(User, User.id == Request.requested_by)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .where(
            RequestLine.status.in_(_HISTORY_STATUSES),
        )
        .order_by(Request.created_at.desc(), RequestLine.id.desc())
    )
    if day_start is not None:
        stmt = stmt.where(Request.created_at >= day_start)
    if day_end is not None:
        stmt = stmt.where(Request.created_at < day_end)
    if line_id is not None:
        stmt = stmt.where(Request.production_line_id == line_id)
    rows = db.execute(stmt).all()
    if not rows:
        return []

    # One pass over the lines' non-voided scans: who fed, which batches, last scan.
    # Batch is read straight off the scan row (captured at scan time) — exact, with
    # no dependency on the live stock table.
    line_ids = [r.request_line_id for r in rows]
    feeders: dict[int, set[str]] = defaultdict(set)
    hus: dict[int, set[str]] = defaultdict(set)
    batches: dict[int, set[str]] = defaultdict(set)
    last_scan: dict[int, datetime] = {}
    scan_rows = db.execute(
        select(
            Scan.request_line_id,
            Scan.scanned_at,
            User.full_name.label("scanner"),
            Scan.hu,
            Scan.batch,
        )
        .join(User, User.id == Scan.scanned_by)
        .where(Scan.request_line_id.in_(line_ids), Scan.voided.is_(False))
    ).all()
    for s in scan_rows:
        feeders[s.request_line_id].add(s.scanner)
        if s.hu:
            hus[s.request_line_id].add(s.hu)
        if s.batch:
            batches[s.request_line_id].add(s.batch)
        prev = last_scan.get(s.request_line_id)
        if prev is None or s.scanned_at > prev:
            last_scan[s.request_line_id] = s.scanned_at

    items: list[HistoryItem] = []
    min_seconds = (
        float(min_time_taken_hours) * 3600.0 if min_time_taken_hours is not None else None
    )
    max_seconds = (
        float(max_time_taken_hours) * 3600.0 if max_time_taken_hours is not None else None
    )
    normalized_result = result.upper() if result is not None else None
    for r in rows:
        fed_at = last_scan.get(r.request_line_id)
        taken = (fed_at - r.requested_at).total_seconds() if fed_at else None
        if taken is None:
            verdict = None
        else:
            verdict = "LATE" if taken > _FEEDING_LIMIT.total_seconds() else "ON_TIME"
        if normalized_result == "NO_STOCK":
            if r.status != RequestLineStatus.NO_STOCK:
                continue
        elif normalized_result is not None and verdict != normalized_result:
            continue
        if min_seconds is not None and (taken is None or taken < min_seconds):
            continue
        if max_seconds is not None and (taken is None or taken > max_seconds):
            continue
        items.append(
            HistoryItem(
                request_line_id=r.request_line_id,
                request_id=r.request_id,
                material_code=r.material_code,
                material_desc=r.material_desc,
                uom=r.uom,
                production_line=r.production_line,
                part_number=r.part_number,
                qty_requested=float(r.qty_requested),
                qty_fed=float(r.qty_fed),
                requested_by_name=r.requested_by_name,
                requested_by_personnel_id=r.requested_by_personnel_id,
                fed_by=sorted(feeders.get(r.request_line_id, set())),
                hus=sorted(hus.get(r.request_line_id, set())),
                batches=sorted(batches.get(r.request_line_id, set()), key=_fifo_key),
                requested_at=r.requested_at,
                fed_at=fed_at,
                received_at=r.received_at,
                time_taken_seconds=taken,
                result=verdict,
                status=r.status,
                is_planned=r.is_planned,
            )
        )
    return items


def list_no_stock_history(
    db: Session,
    day: date | None = None,
    line_id: int | None = None,
) -> list[NoStockHistoryItem]:
    """History of lines the warehouse explicitly marked as no-stock."""
    no_stock_user = aliased(User)
    stmt = (
        select(
            RequestLine.id.label("request_line_id"),
            Request.id.label("request_id"),
            Request.production_line_id.label("production_line_id"),
            ProductionLine.name.label("production_line"),
            PartNumber.part_number.label("part_number"),
            RequestLine.material_code.label("material_code"),
            Material.description.label("material_desc"),
            Material.uom.label("uom"),
            RequestLine.quantity.label("qty_requested"),
            RequestLine.qty_fed.label("qty_fed"),
            User.full_name.label("requested_by_name"),
            User.personnel_id.label("requested_by_personnel_id"),
            Request.created_at.label("requested_at"),
            RequestLine.no_stock_reason.label("no_stock_reason"),
            RequestLine.no_stock_at.label("no_stock_at"),
            no_stock_user.full_name.label("no_stock_by_name"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .join(User, User.id == Request.requested_by)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .outerjoin(no_stock_user, no_stock_user.id == RequestLine.no_stock_by)
        .where(RequestLine.status == RequestLineStatus.NO_STOCK)
        .order_by(RequestLine.no_stock_at.desc(), RequestLine.id.desc())
    )

    if day is not None:
        day_start = datetime.combine(day, time.min)
        day_end = day_start + timedelta(days=1)
        stmt = stmt.where(
            RequestLine.no_stock_at.is_not(None),
            RequestLine.no_stock_at >= day_start,
            RequestLine.no_stock_at < day_end,
        )
    if line_id is not None:
        stmt = stmt.where(Request.production_line_id == line_id)

    rows = db.execute(stmt).all()
    return [
        NoStockHistoryItem(
            request_line_id=row.request_line_id,
            request_id=row.request_id,
            production_line_id=row.production_line_id,
            production_line=row.production_line,
            part_number=row.part_number,
            material_code=row.material_code,
            material_desc=row.material_desc,
            uom=row.uom,
            qty_requested=float(row.qty_requested),
            qty_fed=float(row.qty_fed),
            requested_by_name=row.requested_by_name,
            requested_by_personnel_id=row.requested_by_personnel_id,
            requested_at=row.requested_at,
            no_stock_reason=row.no_stock_reason or "No stock",
            no_stock_by_name=row.no_stock_by_name,
            no_stock_at=row.no_stock_at,
        )
        for row in rows
        if row.no_stock_at is not None
    ]


def list_pending_unplanned_requests(db: Session) -> list[UnplannedApprovalItem]:
    """Pending unplanned requests for procurement/admin decisioning.

    Returns one row per request with all requested materials/qty lines.
    """
    rows = db.execute(
        select(
            Request.id.label("request_id"),
            Request.created_at.label("created_at"),
            Request.note.label("reason"),
            User.full_name.label("requested_by_name"),
            User.personnel_id.label("requested_by_personnel_id"),
            ProductionLine.name.label("production_line"),
            PartNumber.part_number.label("part_number"),
            RequestLine.id.label("request_line_id"),
            RequestLine.material_code.label("material_code"),
            Material.description.label("material_desc"),
            Material.uom.label("uom"),
            RequestLine.quantity.label("quantity"),
        )
        .join(RequestLine, RequestLine.request_id == Request.id)
        .join(User, User.id == Request.requested_by)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .where(
            Request.is_planned.is_(False),
            Request.unplanned_status == "PENDING",
            RequestLine.status.in_((RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS)),
        )
        .order_by(Request.created_at, Request.id, RequestLine.id)
    ).all()

    grouped: dict[int, UnplannedApprovalItem] = {}
    for r in rows:
        item = grouped.get(r.request_id)
        if item is None:
            item = UnplannedApprovalItem(
                request_id=r.request_id,
                requested_by_name=r.requested_by_name,
                requested_by_personnel_id=r.requested_by_personnel_id,
                production_line=r.production_line,
                part_number=r.part_number,
                reason=r.reason,
                lines=[],
                created_at=r.created_at,
            )
            grouped[r.request_id] = item
        item.lines.append(
            UnplannedApprovalLine(
                request_line_id=r.request_line_id,
                material_code=r.material_code,
                description=r.material_desc,
                uom=r.uom,
                quantity=float(r.quantity),
            )
        )

    return list(grouped.values())


def approve_unplanned_request(
    db: Session,
    user: User,
    request_id: int,
    payload: UnplannedApproveRequest | None = None,
) -> dict:
    """Approve an unplanned request (Plan B) for warehouse visibility.
    
    Sets unplanned_status=APPROVED so the request appears in the warehouse queue.
    Only procurement/admin can approve. Only PENDING unplanned requests can be approved.
    """
    req = db.get(Request, request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
    if req.is_planned or req.unplanned_status != "PENDING":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot approve a request that is not an unplanned pending request",
        )

    if payload and payload.lines:
        line_map = {line.id: line for line in req.lines}
        for override in payload.lines:
            line = line_map.get(override.request_line_id)
            if line is None:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Request line {override.request_line_id} does not belong to this request",
                )
            if line.status not in (RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Cannot edit quantity for line {line.id} in status {line.status}",
                )
            if float(override.quantity) < float(line.qty_fed):
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"Quantity for line {line.id} cannot be below already fed qty ({float(line.qty_fed):g})",
                )
            line.quantity = override.quantity

    req.unplanned_status = "APPROVED"
    req.approved_at = datetime.now(UTC).replace(tzinfo=None)
    req.decided_by = user.id
    db.commit()
    return {"request_id": req.id, "status": "APPROVED"}


def reject_unplanned_request(
    db: Session, user: User, request_id: int, reason: str
) -> dict:
    """Reject an unplanned request (Plan B) — warehouse will not see it.
    
    Sets unplanned_status=REJECTED with a reason. Only PENDING unplanned requests can be rejected.
    """
    req = db.get(Request, request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
    if req.is_planned or req.unplanned_status != "PENDING":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot reject a request that is not an unplanned pending request",
        )

    req.unplanned_status = "REJECTED"
    req.rejected_reason = reason
    req.approved_at = datetime.now(UTC).replace(tzinfo=None)
    req.decided_by = user.id
    db.commit()
    return {"request_id": req.id, "status": "REJECTED", "reason": reason}


def confirm_return(db: Session, request_line_id: int, user: User) -> dict:
    """Confirm a return line and restore stock on the source HU."""
    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")

    req = line.request
    if not req.is_return:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only return request lines can be confirmed",
        )
    if line.status != RequestLineStatus.SENT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot confirm return for a {line.status} line",
        )
    if req.source_request_line_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Return request has no source request line",
        )

    source_scan = db.scalar(
        select(Scan)
        .where(
            Scan.request_line_id == req.source_request_line_id,
            Scan.voided.is_(False),
        )
        .order_by(Scan.scanned_at.desc(), Scan.id.desc())
        .limit(1)
    )
    if source_scan is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No source scan found for the original request line",
        )

    qty_requested = float(line.quantity)
    qty_decimal = Decimal(str(qty_requested))
    now = _utcnow_naive()

    line.status = RequestLineStatus.DONE
    # The returned quantity itself - not 0 - so Feeding History / exports show
    # this row as "fed" the returned amount (it's excluded from fed-based weekly
    # cap sums separately via Request.is_return, so this can't double-count).
    line.qty_fed = qty_decimal
    line.prepared_by = user.id
    line.prepared_at = now

    source_line = db.get(RequestLine, req.source_request_line_id)
    if source_line is not None and source_line.received_at is None:
        source_line.received_at = now

    db.add(
        Scan(
            request_line_id=line.id,
            hu=source_scan.hu,
            qty_scanned=-qty_decimal,
            storage_bin=source_scan.storage_bin,
            batch=source_scan.batch,
            scanned_by=user.id,
            scanned_at=now,
        )
    )

    stock_row = db.scalar(
        select(Stock)
        .where(Stock.hu == source_scan.hu)
        .order_by(Stock.id.desc())
        .limit(1)
    )
    if stock_row is None:
        db.add(
            Stock(
                material_code=line.material_code,
                storage_type=None,
                storage_bin=source_scan.storage_bin,
                hu=source_scan.hu,
                batch=source_scan.batch,
                quantity=qty_decimal,
                last_updated=now,
            )
        )
    else:
        stock_row.quantity = stock_row.quantity + qty_decimal
        stock_row.last_updated = now

    db.commit()
    return {
        "request_line_id": line.id,
        "status": "DONE",
        "restored_hu": source_scan.hu,
        "restored_qty": qty_requested,
    }


def reject_return(db: Session, request_line_id: int, reason: str, user_id: int) -> dict:
    """Reject a return line: cancel it, keep stock unchanged, and log the reason."""
    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")

    req = line.request
    if not req.is_return:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Only return request lines can be rejected",
        )
    if line.status != RequestLineStatus.SENT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot reject return in status {line.status}",
        )

    now = _utcnow_naive()
    line.status = RequestLineStatus.CANCELLED
    line.prepared_by = user_id
    line.prepared_at = now
    req.rejected_reason = reason.strip()
    req.decided_by = user_id
    req.approved_at = now

    db.commit()
    return {
        "request_line_id": line.id,
        "status": "CANCELLED",
        "reason": req.rejected_reason,
    }
