"""Warehouse/logistics business logic: the open-request queue and the scan.

The scan's concurrency guard is written to be correct on SQLite now and SQL
Server later: a single conditional ``UPDATE ... WHERE status='SENT' ... RETURNING``
claims the line atomically, and we react to rows-affected. No ``SELECT ... FOR
UPDATE`` (unsupported on SQLite) is used.
"""

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.master_data import Material, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.stock import Stock
from app.models.users import User
from app.schemas.warehouse import WarehouseQueueItem


def _utcnow_naive() -> datetime:
    # Naive UTC to match the naive DateTime columns / SQLite CURRENT_TIMESTAMP.
    return datetime.now(UTC).replace(tzinfo=None)


def get_queue(
    db: Session,
    line_id: int | None = None,
    status: RequestLineStatus = RequestLineStatus.SENT,
) -> list[WarehouseQueueItem]:
    """Request lines with current aggregated stock, filtered by status.

    Defaults to SENT (the open preparation queue); pass IN_PROGRESS to see what's
    already been prepared, or CONFIRMED for history.
    """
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
            stock_summary.c.qty_in_stock.label("qty_in_stock"),
            Request.created_at.label("requested_at"),
            RequestLine.status.label("status"),
        )
        .join(Request, Request.id == RequestLine.request_id)
        .join(ProductionLine, ProductionLine.id == Request.production_line_id)
        .outerjoin(PartNumber, PartNumber.id == Request.part_number_id)
        .join(Material, Material.material_code == RequestLine.material_code)
        .outerjoin(stock_summary, stock_summary.c.material_code == RequestLine.material_code)
        .where(RequestLine.status == status)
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
            qty_in_stock=float(row.qty_in_stock) if row.qty_in_stock is not None else 0.0,
            requested_at=row.requested_at,
            status=row.status,
        )
        for row in rows
    ]


def scan_material(
    db: Session, user: User, material_code: str, storage_unit: str
) -> RequestLine:
    """Claim the oldest open (SENT) line for a material and mark it IN_PROGRESS.

    Concurrency guard: the claim is a single conditional UPDATE gated on
    ``status = 'SENT'``. If two scans race, the conditional UPDATE matches the
    row for exactly one of them; the other affects 0 rows and gets a clean
    "already prepared" 409 — never a double-fulfillment.
    """
    user_id = user.id  # capture before we end the transaction

    # Release any read lock opened by the auth dependency so the UPDATE can take
    # the write lock directly (avoids a SQLite read->write upgrade deadlock).
    db.commit()

    prepared_at = _utcnow_naive()

    oldest_sent = (
        select(RequestLine.id)
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            RequestLine.material_code == material_code,
            RequestLine.status == RequestLineStatus.SENT,
        )
        .order_by(Request.created_at, RequestLine.id)
        .limit(1)
        .scalar_subquery()
    )

    claimed_id = db.execute(
        update(RequestLine)
        .where(
            RequestLine.id == oldest_sent,
            RequestLine.status == RequestLineStatus.SENT,  # the atomic guard
        )
        .values(
            status=RequestLineStatus.IN_PROGRESS,
            prepared_by=user_id,
            storage_unit=storage_unit,
            prepared_at=prepared_at,
        )
        .returning(RequestLine.id)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()
    db.commit()

    if claimed_id is not None:
        return db.get(RequestLine, claimed_id)

    # Nothing claimed. Distinguish "already prepared" from "never requested".
    any_line = db.scalar(
        select(RequestLine.id).where(RequestLine.material_code == material_code).limit(1)
    )
    if any_line is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Material {material_code} is already prepared — no open request line to claim",
        )
    raise HTTPException(
        status.HTTP_404_NOT_FOUND,
        f"No open request line found for material {material_code}",
    )
