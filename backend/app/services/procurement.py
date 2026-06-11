"""Procurement loop business logic: request more → claim → approve/reject.

An approval lifts the (part_number, material) weekly remaining back above 0 by
adding the approved quantity to that week's ``WeeklyAdjustment.manual_adjustment``
(the same bucket the team-leader request flow reads), so the material becomes
requestable again automatically — no separate step.
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session, aliased

from app.core.dates import week_start
from app.models.master_data import Material, PartNumber, ProductionLine, WeeklyAdjustment
from app.models.procurement import ProcurementRequest, ProcurementStatus
from app.models.users import User
from app.schemas.procurement import (
    ProcurementApprove,
    ProcurementRequestCreate,
    ProcurementRequestRead,
    ProcurementReject,
)


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# Joined read query: requester + (optional) accepter names, plus PN/line/material.
_Requester = aliased(User)
_Accepter = aliased(User)


def _read_query():
    return (
        select(
            ProcurementRequest.id,
            ProcurementRequest.production_line_id,
            ProductionLine.name.label("production_line"),
            ProcurementRequest.part_number_id,
            PartNumber.part_number,
            ProcurementRequest.material_code,
            Material.description.label("material_desc"),
            Material.uom,
            ProcurementRequest.qty_requested,
            ProcurementRequest.qty_approved,
            ProcurementRequest.status,
            ProcurementRequest.accepted_by,
            _Requester.full_name.label("requested_by_name"),
            _Requester.personnel_id.label("requested_by_personnel_id"),
            _Accepter.full_name.label("accepted_by_name"),
            ProcurementRequest.requester_comment,
            ProcurementRequest.procurement_comment,
            ProcurementRequest.created_at,
            ProcurementRequest.decided_at,
        )
        .join(ProductionLine, ProductionLine.id == ProcurementRequest.production_line_id)
        .join(PartNumber, PartNumber.id == ProcurementRequest.part_number_id)
        .join(Material, Material.material_code == ProcurementRequest.material_code)
        .join(_Requester, _Requester.id == ProcurementRequest.requested_by)
        .outerjoin(_Accepter, _Accepter.id == ProcurementRequest.accepted_by)
    )


def _to_read(row) -> ProcurementRequestRead:
    return ProcurementRequestRead(
        id=row.id,
        production_line_id=row.production_line_id,
        production_line=row.production_line,
        part_number_id=row.part_number_id,
        part_number=row.part_number,
        material_code=row.material_code,
        material_desc=row.material_desc,
        uom=row.uom,
        qty_requested=float(row.qty_requested),
        qty_approved=float(row.qty_approved) if row.qty_approved is not None else None,
        status=row.status,
        requested_by_name=row.requested_by_name,
        requested_by_personnel_id=row.requested_by_personnel_id,
        accepted_by=row.accepted_by,
        accepted_by_name=row.accepted_by_name,
        requester_comment=row.requester_comment,
        procurement_comment=row.procurement_comment,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


def _read_one(db: Session, request_id: int) -> ProcurementRequestRead:
    row = db.execute(
        _read_query().where(ProcurementRequest.id == request_id)
    ).one()
    return _to_read(row)


def create_procurement_request(
    db: Session, user: User, payload: ProcurementRequestCreate
) -> ProcurementRequestRead:
    """Raise a request for more of a PN+material (intended when weekly remaining = 0)."""
    part = db.get(PartNumber, payload.part_number_id)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")
    if part.production_line_id != payload.production_line_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Part number does not belong to the given production line",
        )
    if db.get(Material, payload.material_code) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Material not found")

    req = ProcurementRequest(
        production_line_id=payload.production_line_id,
        part_number_id=payload.part_number_id,
        material_code=payload.material_code,
        week_start=week_start(datetime.now(UTC).date()),
        qty_requested=Decimal(str(payload.qty_requested)),
        requested_by=user.id,
        requester_comment=payload.requester_comment,
        status=ProcurementStatus.PENDING,
    )
    db.add(req)
    db.commit()
    return _read_one(db, req.id)


def list_procurement_requests(
    db: Session, status_filter: ProcurementStatus | None = None
) -> list[ProcurementRequestRead]:
    """Procurement/admin queue. PENDING first (oldest first), then decided (newest)."""
    stmt = _read_query()
    if status_filter is not None:
        stmt = stmt.where(ProcurementRequest.status == status_filter)
    # Pending at the top oldest-first (act on these); decided ones newest-first below.
    stmt = stmt.order_by(
        (ProcurementRequest.status != ProcurementStatus.PENDING),
        ProcurementRequest.created_at.desc(),
    )
    return [_to_read(r) for r in db.execute(stmt).all()]


def list_my_procurement_requests(db: Session, user: User) -> list[ProcurementRequestRead]:
    """A team leader's own procurement requests, newest first."""
    stmt = (
        _read_query()
        .where(ProcurementRequest.requested_by == user.id)
        .order_by(ProcurementRequest.created_at.desc())
    )
    return [_to_read(r) for r in db.execute(stmt).all()]


def accept_procurement_request(
    db: Session, user: User, request_id: int
) -> ProcurementRequestRead:
    """Claim a pending request — the first procurement user to accept wins.

    Atomic: the UPDATE only matches while still PENDING and unclaimed, so a race
    loser gets a clean 409 instead of stealing an already-claimed request.
    """
    req = db.get(ProcurementRequest, request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Procurement request not found")
    if req.status != ProcurementStatus.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot accept a {req.status} request"
        )

    claimed = db.execute(
        update(ProcurementRequest)
        .where(
            ProcurementRequest.id == request_id,
            ProcurementRequest.accepted_by.is_(None),
            ProcurementRequest.status == ProcurementStatus.PENDING,
        )
        .values(accepted_by=user.id)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed == 0:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This request was already claimed by another procurement user",
        )
    db.commit()
    return _read_one(db, request_id)


def _ensure_claimer(req: ProcurementRequest, user: User) -> None:
    """Only the procurement user who claimed it (or an admin) may decide it."""
    if user.role == "admin":
        return
    if req.accepted_by is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Accept the request before deciding it"
        )
    if req.accepted_by != user.id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Another procurement user has claimed this request",
        )


def approve_procurement_request(
    db: Session, user: User, request_id: int, payload: ProcurementApprove
) -> ProcurementRequestRead:
    """Approve a quantity → add it to the PN+material weekly remaining for that week."""
    req = db.get(ProcurementRequest, request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Procurement request not found")
    if req.status != ProcurementStatus.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot approve a {req.status} request"
        )
    _ensure_claimer(req, user)

    qty = Decimal(str(payload.qty_approved))

    # Add the approved quantity to the week's adjustment bucket for this PN+material
    # (positive manual_adjustment lifts weekly_remaining), creating it if needed.
    adj = db.scalar(
        select(WeeklyAdjustment).where(
            WeeklyAdjustment.week_start == req.week_start,
            WeeklyAdjustment.part_number_id == req.part_number_id,
            WeeklyAdjustment.material_code == req.material_code,
        )
    )
    if adj is None:
        adj = WeeklyAdjustment(
            week_start=req.week_start,
            part_number_id=req.part_number_id,
            material_code=req.material_code,
            manual_adjustment=Decimal("0"),
        )
        db.add(adj)
    adj.manual_adjustment = adj.manual_adjustment + qty
    adj.set_by = user.id
    adj.comment = f"Procurement approved +{qty} (request #{req.id})"

    req.qty_approved = qty
    req.status = ProcurementStatus.APPROVED
    req.procurement_comment = payload.procurement_comment
    req.decided_at = _utcnow_naive()
    if req.accepted_by is None:  # admin approving without an explicit claim
        req.accepted_by = user.id

    db.commit()
    return _read_one(db, request_id)


def reject_procurement_request(
    db: Session, user: User, request_id: int, payload: ProcurementReject
) -> ProcurementRequestRead:
    """Reject the request with a reason — weekly remaining is left untouched."""
    req = db.get(ProcurementRequest, request_id)
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Procurement request not found")
    if req.status != ProcurementStatus.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot reject a {req.status} request"
        )
    _ensure_claimer(req, user)

    req.status = ProcurementStatus.REJECTED
    req.procurement_comment = payload.procurement_comment
    req.decided_at = _utcnow_naive()
    if req.accepted_by is None:
        req.accepted_by = user.id

    db.commit()
    return _read_one(db, request_id)
