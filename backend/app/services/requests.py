"""Business logic for production requests (creation + line transitions).

Kept database-agnostic: ORM models and SQLAlchemy Core only, no raw SQL.
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.master_data import Bom, DailyPlan, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User
from app.schemas.requests import RequestCreate


def _utcnow_naive() -> datetime:
    # Store naive UTC to match the naive DateTime columns / SQLite CURRENT_TIMESTAMP.
    return datetime.now(UTC).replace(tzinfo=None)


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
        # Legacy path: validate materials against the part number's BOM.
        part = db.get(PartNumber, payload.part_number_id)
        if part is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")
        if part.production_line_id != payload.production_line_id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Part number does not belong to the given production line",
            )
        valid_codes = set(
            db.scalars(
                select(Bom.material_code).where(Bom.part_number_id == part.id)
            ).all()
        )
        guard_label = "this part number's BOM"
    else:
        # Current path: materials are driven by today's plan for this line.
        today = datetime.now(UTC).date()
        valid_codes = set(
            db.scalars(
                select(DailyPlan.material_code).where(
                    DailyPlan.production_line_id == payload.production_line_id,
                    DailyPlan.plan_date == today,
                )
            ).all()
        )
        guard_label = "today's plan for this line"

    invalid = sorted(
        {ln.material_code for ln in payload.lines if ln.material_code not in valid_codes}
    )
    if invalid:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Materials not in {guard_label}: {', '.join(invalid)}",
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
    line = _get_owned_line(db, user, line_id)
    if line.status in (RequestLineStatus.CONFIRMED, RequestLineStatus.CANCELLED):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot receive a line in status {line.status}",
        )
    line.status = RequestLineStatus.CONFIRMED
    line.received_at = _utcnow_naive()
    db.commit()
    db.refresh(line)
    return line
