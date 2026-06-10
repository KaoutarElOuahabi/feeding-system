"""Warehouse/logistics business logic: the request queue, HU scanning, mark-done.

Stage B — feeding is captured by scanning HU boxes:
  scan HU -> look up material/qty/bin from stock -> attribute to an open request
  line -> record a scan, add to qty_fed, and reduce that HU's stock.

A request line can take many scans; it closes only when the warehouse marks it
DONE (never automatically). The scan's concurrency guard is a single conditional
``UPDATE stock ... WHERE quantity >= :q`` so the same box can't be fed twice.
"""

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.models.master_data import Material, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine, RequestLineStatus, Scan
from app.models.stock import Stock
from app.models.users import User
from app.schemas.warehouse import (
    ScanRecord,
    ScanResult,
    StockBox,
    UndoResult,
    WarehouseQueueItem,
)

# Statuses a scan may still feed into.
_OPEN_STATUSES = (RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS)


def _utcnow_naive() -> datetime:
    # Naive UTC to match the naive DateTime columns / SQLite CURRENT_TIMESTAMP.
    return datetime.now(UTC).replace(tzinfo=None)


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
) -> list[WarehouseQueueItem]:
    """Request lines with feeding progress and current stock, filtered by status.

    Defaults to OPEN (SENT + IN_PROGRESS) so a line stays visible — and its
    qty_fed updates live — while the warehouse scans boxes into it. Pass a single
    status (e.g. DONE) for history.
    """
    statuses = _statuses_for_filter(status)
    stock_summary = (
        select(
            Stock.material_code.label("material_code"),
            func.sum(Stock.quantity).label("qty_in_stock"),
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
            RequestLine.quantity.label("qty_requested"),
            RequestLine.qty_fed.label("qty_fed"),
            stock_summary.c.qty_in_stock.label("qty_in_stock"),
            Request.created_at.label("requested_at"),
            User.full_name.label("requested_by_name"),
            User.personnel_id.label("requested_by_personnel_id"),
            RequestLine.status.label("status"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .join(User, User.id == Request.requested_by)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .outerjoin(stock_summary, stock_summary.c.material_code == RequestLine.material_code)
        .where(RequestLine.status.in_(statuses))
        .order_by(Request.created_at, RequestLine.id)
    )
    if line_id is not None:
        stmt = stmt.where(Request.production_line_id == line_id)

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
            qty_requested=float(row.qty_requested),
            qty_fed=float(row.qty_fed),
            qty_in_stock=float(row.qty_in_stock) if row.qty_in_stock is not None else 0.0,
            requested_at=row.requested_at,
            requested_by_name=row.requested_by_name,
            requested_by_personnel_id=row.requested_by_personnel_id,
            status=row.status,
        )
        for row in rows
    ]


def scan_hu(
    db: Session,
    user: User,
    hu: str,
    qty: float | None = None,
    line_id: int | None = None,
) -> ScanResult:
    """Feed one HU box into the open request line for its material.

    Looks the box up in stock by HU (material, quantity, bin), attributes it to
    the oldest open line for that material, records a scan, adds to qty_fed, and
    decrements that HU's stock. Concurrency-safe: the stock decrement is a single
    conditional UPDATE, so two scans of the same box never double-feed.
    """
    user_id = user.id
    now = _utcnow_naive()

    # Release the auth read lock so the write below can take the lock directly.
    db.commit()

    # The physical box: an HU stock row that still has quantity.
    box = db.scalar(
        select(Stock).where(Stock.hu == hu, Stock.quantity > 0).limit(1)
    )
    if box is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Unknown or empty HU '{hu}'"
        )
    stock_id = box.id
    material_code = box.material_code
    storage_bin = box.storage_bin
    available = float(box.quantity)
    scan_qty = available if qty is None else float(qty)
    if scan_qty > available:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"HU '{hu}' has only {available} available, cannot feed {scan_qty}",
        )

    # The line to feed: oldest open line for this material (optionally on a line).
    target_stmt = (
        select(RequestLine.id)
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            RequestLine.material_code == material_code,
            RequestLine.status.in_(_OPEN_STATUSES),
        )
        .order_by(Request.created_at, RequestLine.id)
        .limit(1)
    )
    if line_id is not None:
        target_stmt = target_stmt.where(Request.production_line_id == line_id)
    target_id = db.scalar(target_stmt)
    if target_id is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No open request line for material {material_code}",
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
            prepared_at=now,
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
    )


def mark_done(db: Session, user: User, request_line_id: int) -> RequestLine:
    """Close a request line (warehouse judgment) — only an open line can be closed."""
    line = db.get(RequestLine, request_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    if line.status not in _OPEN_STATUSES:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot mark a {line.status} line done"
        )
    line.status = RequestLineStatus.DONE
    db.commit()
    db.refresh(line)
    return line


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

    # Put the stock back on the HU row it came from (same material + bin).
    restored = db.execute(
        update(Stock)
        .where(
            Stock.hu == scan.hu,
            Stock.material_code == line.material_code,
            Stock.storage_bin == scan.storage_bin,
        )
        .values(quantity=Stock.quantity + qty, last_updated=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if restored == 0:
        # The HU row was re-imported away; recreate it so the stock isn't lost.
        db.add(
            Stock(
                material_code=line.material_code,
                storage_bin=scan.storage_bin,
                hu=scan.hu,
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
