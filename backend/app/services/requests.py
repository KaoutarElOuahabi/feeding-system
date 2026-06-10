"""Business logic for production requests (creation + line transitions).

Kept database-agnostic: ORM models and SQLAlchemy Core only, no raw SQL.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.dates import plan_week_range, request_week_range
from app.models.master_data import Bom, DailyPlan, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User
from app.schemas.requests import RequestCreate
from app.services import planning


def _utcnow_naive() -> datetime:
    # Store naive UTC to match the naive DateTime columns / SQLite CURRENT_TIMESTAMP.
    return datetime.now(UTC).replace(tzinfo=None)


def _guard_double_send(db: Session, line_id: int, part_number_id: int) -> None:
    """One open request per part number per day.

    Once a PN has been sent today (any non-cancelled line), block a second send so
    the team leader adds to the existing request or cancels it first.
    """
    today = datetime.now(UTC).date()
    day_start = datetime.combine(today, time.min)
    day_end = day_start + timedelta(days=1)
    existing = db.scalar(
        select(Request.id)
        .join(RequestLine, RequestLine.request_id == Request.id)
        .where(
            Request.production_line_id == line_id,
            Request.part_number_id == part_number_id,
            Request.created_at >= day_start,
            Request.created_at < day_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
        .limit(1)
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Already sent today for this part number — "
            "add to the existing request or cancel it first.",
        )


def _weekly_remaining_by_material(
    db: Session, line_id: int, today: date
) -> dict[str, float]:
    """Per-material quantity still available this week for a line.

    remaining = max(this week's planned total (Mon–Sat) - this week's
    non-cancelled requested quantity, 0). Materials not planned this week are
    absent from the result (callers treat that as 0 remaining).
    """
    plan_start, plan_end = plan_week_range(today)
    req_start, req_end = request_week_range(today)

    totals = dict(
        db.execute(
            select(DailyPlan.material_code, func.sum(DailyPlan.qty_needed_today))
            .where(
                DailyPlan.production_line_id == line_id,
                DailyPlan.plan_date >= plan_start,
                DailyPlan.plan_date < plan_end,
            )
            .group_by(DailyPlan.material_code)
        ).all()
    )
    used = dict(
        db.execute(
            select(RequestLine.material_code, func.sum(RequestLine.quantity))
            .join(Request, Request.id == RequestLine.request_id)
            .where(
                Request.production_line_id == line_id,
                Request.created_at >= req_start,
                Request.created_at < req_end,
                RequestLine.status != RequestLineStatus.CANCELLED,
            )
            .group_by(RequestLine.material_code)
        ).all()
    )
    return {
        code: max(float(total) - float(used.get(code, 0)), 0.0)
        for code, total in totals.items()
    }


def _load_request(db: Session, request_id: int) -> Request:
    return db.scalar(
        select(Request)
        .where(Request.id == request_id)
        .options(selectinload(Request.lines))
    )


def create_request(db: Session, user: User, payload: RequestCreate) -> Request:
    line = db.get(ProductionLine, payload.production_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Production line not found")

    if payload.part_number_id is not None:
        # Stage A path: line -> part number -> materials, gated per (PN, material).
        part = db.get(PartNumber, payload.part_number_id)
        if part is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")
        if part.production_line_id != payload.production_line_id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Part number does not belong to the given production line",
            )

        # Block a second send for the same PN today (add-to-existing or cancel).
        _guard_double_send(db, payload.production_line_id, part.id)

        # Materials must belong to this part number's BOM.
        valid_codes = set(
            db.scalars(
                select(Bom.material_code).where(Bom.part_number_id == part.id)
            ).all()
        )
        invalid = sorted(
            {ln.material_code for ln in payload.lines if ln.material_code not in valid_codes}
        )
        if invalid:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Materials not in this part number's BOM: {', '.join(invalid)}",
            )

        # Weekly gate, per (PN, material): a material may be requested beyond
        # today's plan as long as the week still has quantity; blocked only once
        # its weekly remaining hits 0 (covers frozen and not-planned-this-week).
        remaining = planning.weekly_remaining_by_pn_material(db, part.id)
        blocked = sorted(
            {ln.material_code for ln in payload.lines if remaining.get(ln.material_code, 0.0) <= 0}
        )
        if blocked:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Weekly quantity reached: {', '.join(blocked)}",
            )
    else:
        # Current path: requests are gated by this week's remaining quantity,
        # not a daily limit. A material may be requested beyond today's plan as
        # long as the week still has quantity left; it's blocked only once the
        # week is fully used (remaining = 0). Materials not planned this week
        # have no remaining quantity and are rejected the same way.
        today = datetime.now(UTC).date()
        remaining = _weekly_remaining_by_material(db, payload.production_line_id, today)
        blocked = sorted(
            {ln.material_code for ln in payload.lines if remaining.get(ln.material_code, 0.0) <= 0}
        )
        if blocked:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Weekly quantity reached: {', '.join(blocked)}",
            )

    request = Request(
        production_line_id=payload.production_line_id,
        part_number_id=payload.part_number_id,
        requested_by=user.id,
        note=payload.note,
    )
    for ln in payload.lines:
        request.lines.append(
            RequestLine(
                material_code=ln.material_code,
                quantity=Decimal(str(ln.quantity)),
                status=RequestLineStatus.SENT,
            )
        )

    db.add(request)
    db.commit()
    return _load_request(db, request.id)


def get_user_requests(
    db: Session, user: User, status_filter: RequestLineStatus | None = None
) -> list[Request]:
    stmt = (
        select(Request)
        .where(Request.requested_by == user.id)
        .options(selectinload(Request.lines))
        .order_by(Request.created_at.desc(), Request.id.desc())
    )
    if status_filter is not None:
        stmt = stmt.where(Request.lines.any(RequestLine.status == status_filter))
    return list(db.scalars(stmt).all())


def _get_owned_line(db: Session, user: User, line_id: int) -> RequestLine:
    line = db.get(RequestLine, line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    if line.request.requested_by != user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You can only modify your own request lines"
        )
    return line


def cancel_request_line(db: Session, user: User, line_id: int) -> RequestLine:
    line = _get_owned_line(db, user, line_id)
    if line.status != RequestLineStatus.SENT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot cancel a line in status {line.status} — only SENT lines can be cancelled",
        )
    line.status = RequestLineStatus.CANCELLED
    db.commit()
    db.refresh(line)
    return line


def receive_request_line(db: Session, user: User, line_id: int) -> RequestLine:
    """Optional team-leader acknowledgement of receipt.

    The warehouse scan is the proof of feeding, so this is not required to close
    a line — it only stamps received_at for the team leader's own record. The
    line's status is left untouched (the warehouse owns the lifecycle).
    """
    line = _get_owned_line(db, user, line_id)
    if line.status == RequestLineStatus.CANCELLED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot acknowledge a cancelled line",
        )
    line.received_at = _utcnow_naive()
    db.commit()
    db.refresh(line)
    return line
