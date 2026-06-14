"""Business logic for production requests (creation + line transitions).

Kept database-agnostic: ORM models and SQLAlchemy Core only, no raw SQL.
"""

from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.dates import plan_week_range, request_week_range, week_start
from app.models.master_data import (
    Bom,
    DailyPlan,
    PartNumber,
    ProductionLine,
    WeeklyAdjustment,
)
from app.models.requests import (
    Request,
    RequestLine,
    RequestLineStatus,
    UnplannedStatus,
)
from app.models.users import User
from app.schemas.requests import RequestCreate, RequestLineCreate
from app.services import planning

# Tolerance so floating-point rounding never rejects an exactly-on-limit quantity.
_QTY_EPSILON = 1e-9


def _utcnow_naive() -> datetime:
    # Store naive UTC to match the naive DateTime columns / SQLite CURRENT_TIMESTAMP.
    return datetime.now(UTC).replace(tzinfo=None)


def _frozen_materials(
    db: Session, part_number_id: int, codes: set[str]
) -> set[str]:
    """Of the requested materials, which are frozen for this PN this week.

    Freeze is absolute: a frozen (PN, material) is blocked for every request —
    planned or unplanned — so this is checked before the (planned-only) weekly gate.
    """
    if not codes:
        return set()
    wk = week_start(datetime.now(UTC).date())
    return set(
        db.scalars(
            select(WeeklyAdjustment.material_code).where(
                WeeklyAdjustment.week_start == wk,
                WeeklyAdjustment.part_number_id == part_number_id,
                WeeklyAdjustment.material_code.in_(codes),
                WeeklyAdjustment.frozen.is_(True),
            )
        ).all()
    )


def _pn_planned_today(db: Session, line_id: int, part_number_id: int) -> bool:
    """True if this part number has a daily_plan entry for today on this line.

    Drives ``Request.is_planned``: a PN with no plan today is an unplanned request.
    """
    today = datetime.now(UTC).date()
    return (
        db.scalar(
            select(DailyPlan.id)
            .where(
                DailyPlan.production_line_id == line_id,
                DailyPlan.part_number_id == part_number_id,
                DailyPlan.plan_date == today,
            )
            .limit(1)
        )
        is not None
    )


def _enforce_weekly_limits(
    remaining: dict[str, float], lines: list[RequestLineCreate]
) -> None:
    """Reject a request that the week can't satisfy.

    The team leader no longer SEES weekly/stock numbers, but the system still
    enforces them so an impossible quantity (e.g. 100,000) can't be sent. Two
    failure modes, both actionable 400s:
      * a material whose week is fully used (remaining <= 0) — nothing left;
      * a material requested for more than its weekly remaining — lower the qty.
    Quantities are summed per material so several lines for the same material
    can't each slip under the limit while their total blows past it.
    """
    requested: dict[str, float] = defaultdict(float)
    for ln in lines:
        requested[ln.material_code] += float(ln.quantity)

    reached = sorted(code for code in requested if remaining.get(code, 0.0) <= 0)
    if reached:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Weekly quantity reached: {', '.join(reached)}",
        )
    exceeded = sorted(
        code
        for code, qty in requested.items()
        if qty > remaining.get(code, 0.0) + _QTY_EPSILON
    )
    if exceeded:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This quantity exceeds what's available this week for: "
            f"{', '.join(exceeded)}. Please lower the quantity and try again.",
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

    is_planned = True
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

        # Re-requesting the same PN/material the same day is allowed: each send is a
        # new, separate request that goes to the warehouse queue on its own. The
        # team leader gets a soft "already requested today" confirm on the client.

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

        # Freeze is absolute — a frozen (PN, material) is blocked for EVERY request,
        # planned or unplanned. Checked before the (planned-only) weekly gate so the
        # message is the same regardless of how the PN was reached.
        frozen = _frozen_materials(
            db, part.id, {ln.material_code for ln in payload.lines}
        )
        if frozen:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"This material is frozen and can't be requested: {', '.join(sorted(frozen))}",
            )

        # Unplanned PN = no daily_plan entry for today on this line. Such requests
        # are deliberately outside the plan, so the weekly limit (which is 0 for an
        # unplanned PN) does NOT apply — they load from the BOM and feed normally,
        # just routed to the warehouse's separate Unplanned view.
        is_planned = _pn_planned_today(db, payload.production_line_id, part.id)
        if is_planned:
            # Weekly gate, per (PN, material): a material may be requested beyond
            # today's plan as long as the week still has quantity; blocked once its
            # weekly remaining hits 0 (frozen / not-planned-this-week) OR the
            # requested quantity would exceed what the week still allows.
            remaining = planning.weekly_remaining_by_pn_material(db, part.id)
            _enforce_weekly_limits(remaining, payload.lines)
    else:
        # Current path: requests are gated by this week's remaining quantity,
        # not a daily limit. A material may be requested beyond today's plan as
        # long as the week still has quantity left; it's blocked only once the
        # week is fully used (remaining = 0), or the requested quantity exceeds
        # what the week still allows. Materials not planned this week have no
        # remaining quantity and are rejected the same way.
        today = datetime.now(UTC).date()
        remaining = _weekly_remaining_by_material(db, payload.production_line_id, today)
        _enforce_weekly_limits(remaining, payload.lines)

    request = Request(
        production_line_id=payload.production_line_id,
        part_number_id=payload.part_number_id,
        requested_by=user.id,
        note=payload.note,
        is_planned=is_planned,
        # Unplanned requests are gated: they start PENDING and the warehouse can't
        # feed them until procurement approves. Planned requests skip the gate.
        unplanned_status=None if is_planned else UnplannedStatus.PENDING,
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


# --- Procurement approval of unplanned requests -----------------------------
def _pending_unplanned(db: Session, request_id: int) -> Request:
    """Load an unplanned request that is still PENDING, or raise a clear error."""
    request = _load_request(db, request_id)
    if request is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found")
    if request.is_planned:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Only unplanned requests need procurement approval",
        )
    if request.unplanned_status != UnplannedStatus.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This request is already {request.unplanned_status} — only a "
            "pending request can be approved or rejected.",
        )
    return request


def approve_unplanned(db: Session, user: User, request_id: int) -> Request:
    """Procurement approves a pending unplanned request: the warehouse can now feed.

    Stamps approved_at — the feeding timer starts from here, not from when the team
    leader raised it (the warehouse couldn't act on it while it was pending).
    """
    request = _pending_unplanned(db, request_id)
    request.unplanned_status = UnplannedStatus.APPROVED
    request.approved_at = _utcnow_naive()
    request.decided_by = user.id
    db.commit()
    return _load_request(db, request_id)


def reject_unplanned(db: Session, user: User, request_id: int, reason: str) -> Request:
    """Procurement rejects a pending unplanned request with a reason (greyed out)."""
    request = _pending_unplanned(db, request_id)
    request.unplanned_status = UnplannedStatus.REJECTED
    request.rejected_reason = reason
    request.decided_by = user.id
    db.commit()
    return _load_request(db, request_id)
