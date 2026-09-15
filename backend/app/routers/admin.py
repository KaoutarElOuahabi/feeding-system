"""Admin endpoints: assign lines to team leaders, freeze/release weekly quantity.

Minimal for Stage A. The full admin UI (Stage D) and the procurement role
(Stage C) build on these. All routes require the admin role for now.
"""

from datetime import UTC, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dates import week_start
from app.core.security import hash_password, require_role, verify_password
from app.models.feed_history import FeedHistory
from app.models.master_data import DailyPlan, PartNumber, ProductionLine, WeeklyAdjustment
from app.models.requests import Request, RequestLine, RequestLineStatus, Scan
from app.models.users import User, UserLine, UserStatus
from app.schemas.admin import (
    AdminDashboard,
    AdminDashboardFeed,
    AdminDashboardUserStat,
    AdminUserDeleteConfirm,
    AdminPasswordReset,
    AdminUserCreate,
    AdminUserRead,
    AdminUserUpdate,
    ProductionLineCreate,
    UserLinesUpdate,
    WeeklyAdjustmentRead,
    WeeklyAdjustmentSet,
)
from app.schemas.catalog import ProductionLineRead
from app.services import planning

require_admin = require_role("admin")

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])
ONLINE_WINDOW = timedelta(minutes=2)


@router.get("/dashboard", response_model=AdminDashboard)
def dashboard(db: Session = Depends(get_db)) -> AdminDashboard:
    """Return a compact proof-of-operation snapshot for plant management."""
    now = datetime.now(UTC).replace(tzinfo=None)
    today = now.date()
    start = datetime.combine(today, time.min)
    end = start + timedelta(days=1)

    planned_quantity, planned_rows = db.execute(
        select(
            func.coalesce(func.sum(DailyPlan.qty_needed_today), 0),
            func.count(DailyPlan.id),
        ).where(DailyPlan.plan_date == today)
    ).one()
    fed_quantity = db.scalar(
        select(func.coalesce(func.sum(Scan.qty_scanned), 0)).where(
            Scan.voided.is_(False), Scan.scanned_at >= start, Scan.scanned_at < end
        )
    ) or 0
    status_counts = dict(
        db.execute(
            select(RequestLine.status, func.count(RequestLine.id))
            .join(Request, Request.id == RequestLine.request_id)
            .where(Request.is_return.is_(False))
            .where(
                Request.is_planned.is_(True)
                | (Request.unplanned_status == "APPROVED")
            )
            .group_by(RequestLine.status)
        ).all()
    )
    completed_today = db.scalar(
        select(func.count(RequestLine.id))
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.is_return.is_(False),
            RequestLine.status == RequestLineStatus.DONE,
            RequestLine.prepared_at >= start,
            RequestLine.prepared_at < end,
            Request.is_planned.is_(True) | (Request.unplanned_status == "APPROVED"),
        )
    ) or 0
    user_rows = db.execute(
        select(
            User.role,
            func.count(User.id),
            func.sum(case((User.is_active.is_(True), 1), else_=0)),
            func.sum(case((User.last_seen_at >= now - ONLINE_WINDOW, 1), else_=0)),
        ).group_by(User.role).order_by(User.role)
    ).all()
    latest_rows = db.scalars(
        select(FeedHistory).order_by(FeedHistory.fed_at.desc()).limit(8)
    ).all()
    planned = float(planned_quantity or 0)
    fed = float(fed_quantity or 0)
    return AdminDashboard(
        as_of=now,
        day=today,
        planned_quantity=planned,
        fed_quantity=fed,
        progress_percent=round(min((fed / planned) * 100, 100) if planned else 0, 1),
        planned_rows=int(planned_rows or 0),
        active_request_lines=sum(
            status_counts.get(status, 0)
            for status in (RequestLineStatus.SENT, RequestLineStatus.IN_PROGRESS)
        ),
        completed_request_lines=status_counts.get(RequestLineStatus.DONE, 0),
        completed_today=int(completed_today),
        no_stock_request_lines=status_counts.get(RequestLineStatus.NO_STOCK, 0),
        user_stats=[
            AdminDashboardUserStat(
                role=role,
                total=int(total),
                active=int(active or 0),
                online=int(online or 0),
            )
            for role, total, active, online in user_rows
        ],
        latest_feeds=[
            AdminDashboardFeed(
                material_code=row.material_code,
                material_desc=row.material_desc,
                quantity=float(row.qty),
                uom=row.uom,
                production_line=row.production_line,
                fed_by_name=row.fed_by_name,
                fed_at=row.fed_at,
            )
            for row in latest_rows
        ],
    )


# --- user management --------------------------------------------------------
def _lines_by_user(db: Session) -> dict[int, list[ProductionLine]]:
    """user_id -> assigned production lines (one query, grouped in Python)."""
    rows = db.execute(
        select(UserLine.user_id, ProductionLine)
        .join(ProductionLine, ProductionLine.id == UserLine.line_id)
        .order_by(ProductionLine.name)
    ).all()
    grouped: dict[int, list[ProductionLine]] = {}
    for user_id, line in rows:
        grouped.setdefault(user_id, []).append(line)
    return grouped


def _to_admin_user(user: User, lines: list[ProductionLine], now: datetime) -> AdminUserRead:
    online = bool(user.last_seen_at and (now - user.last_seen_at) <= ONLINE_WINDOW)
    active_seconds = None
    if online and user.session_started_at is not None:
        active_seconds = max(int((now - user.session_started_at).total_seconds()), 0)

    return AdminUserRead(
        id=user.id,
        personnel_id=user.personnel_id,
        full_name=user.full_name,
        role=user.role,
        status=user.status,
        is_active=user.is_active,
        must_change_password=user.must_change_password,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        last_seen_at=user.last_seen_at,
        session_started_at=user.session_started_at,
        online=online,
        active_seconds=active_seconds,
        lines=[ProductionLineRead.model_validate(li) for li in lines],
    )


@router.get("/users", response_model=list[AdminUserRead])
def list_users(db: Session = Depends(get_db)) -> list[AdminUserRead]:
    """All users with role, status, and assigned lines. Pending first, then by name."""
    # Pending signups float to the top so they're acted on; then alphabetical.
    users = list(
        db.scalars(
            select(User).order_by(
                (User.status != UserStatus.PENDING), User.full_name
            )
        ).all()
    )
    lines_map = _lines_by_user(db)
    now = datetime.now(UTC).replace(tzinfo=None)
    return [_to_admin_user(u, lines_map.get(u.id, []), now) for u in users]


@router.post("/users", response_model=AdminUserRead, status_code=status.HTTP_201_CREATED)
def create_user(payload: AdminUserCreate, db: Session = Depends(get_db)) -> AdminUserRead:
    """Create an account directly — active immediately, no approval step."""
    personnel_id = payload.personnel_id.strip()
    full_name = " ".join(payload.full_name.split())
    if not personnel_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Personnel ID cannot be empty")
    if not full_name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Full name cannot be empty")

    existing = db.scalar(
        select(User).where(func.lower(User.personnel_id) == personnel_id.lower())
    )
    if existing is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An account with this personnel ID already exists",
        )
    user = User(
        personnel_id=personnel_id,
        full_name=full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        status=UserStatus.ACTIVE,
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _to_admin_user(user, [], datetime.now(UTC).replace(tzinfo=None))


@router.patch("/users/{user_id}", response_model=AdminUserRead)
def update_user(
    user_id: int,
    payload: AdminUserUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserRead:
    """Update a user: rename, change role, approve/reject (status), or (de)activate."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    # Guard against an admin locking themselves out of admin access.
    if user_id == current_user.id:
        loses_admin = payload.role is not None and payload.role != "admin"
        deactivates = payload.is_active is False
        not_active = payload.status is not None and payload.status != UserStatus.ACTIVE
        if loses_admin or deactivates or not_active:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "You cannot remove your own admin access.",
            )

    if payload.full_name is not None:
        full_name = " ".join(payload.full_name.split())
        if not full_name:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Full name cannot be empty")
        user.full_name = full_name
    if payload.personnel_id is not None:
        personnel_id = payload.personnel_id.strip()
        if not personnel_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Personnel ID cannot be empty")
        existing = db.scalar(
            select(User).where(
                func.lower(User.personnel_id) == personnel_id.lower(),
                User.id != user.id,
            )
        )
        if existing is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "An account with this personnel ID already exists",
            )
        user.personnel_id = personnel_id
    if payload.role is not None:
        user.role = payload.role
    if payload.status is not None:
        user.status = payload.status
    if payload.is_active is not None:
        user.is_active = payload.is_active
    db.commit()
    db.refresh(user)
    lines_map = _lines_by_user(db)
    return _to_admin_user(user, lines_map.get(user.id, []), datetime.now(UTC).replace(tzinfo=None))


@router.post("/users/{user_id}/reset-password", response_model=AdminUserRead)
def reset_user_password(
    user_id: int,
    payload: AdminPasswordReset,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminUserRead:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user_id == current_user.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Use Change Password for your own account.",
        )

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = True
    user.last_seen_at = None
    user.session_started_at = None
    db.commit()
    db.refresh(user)
    lines_map = _lines_by_user(db)
    return _to_admin_user(user, lines_map.get(user.id, []), datetime.now(UTC).replace(tzinfo=None))


@router.post("/users/{user_id}/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    payload: AdminUserDeleteConfirm,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user_id == current_user.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "You cannot delete your own account.",
        )

    if not verify_password(payload.admin_password, current_user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin password is incorrect")
    if payload.confirm_personnel_id.strip().lower() != user.personnel_id.lower():
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Confirmation personnel ID does not match the target user.",
        )

    db.execute(delete(UserLine).where(UserLine.user_id == user_id))
    db.delete(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "User cannot be deleted because it is referenced by existing records. Deactivate it instead.",
        ) from exc


@router.get("/users/{user_id}/lines", response_model=list[ProductionLineRead])
def get_user_lines(user_id: int, db: Session = Depends(get_db)) -> list[ProductionLine]:
    if db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return list(
        db.scalars(
            select(ProductionLine)
            .join(UserLine, UserLine.line_id == ProductionLine.id)
            .where(UserLine.user_id == user_id)
            .order_by(ProductionLine.name)
        ).all()
    )


@router.put("/users/{user_id}/lines", response_model=list[ProductionLineRead])
def set_user_lines(
    user_id: int, payload: UserLinesUpdate, db: Session = Depends(get_db)
) -> list[ProductionLine]:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")

    line_ids = set(payload.line_ids)
    if line_ids:
        existing = set(
            db.scalars(
                select(ProductionLine.id).where(ProductionLine.id.in_(line_ids))
            ).all()
        )
        missing = sorted(line_ids - existing)
        if missing:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Unknown production line ids: {missing}",
            )

    # Replace the assignment set wholesale.
    db.execute(delete(UserLine).where(UserLine.user_id == user_id))
    for line_id in line_ids:
        db.add(UserLine(user_id=user_id, line_id=line_id))

    # A preparer's requests/returns are only ever grouped by their zone at the
    # moment they're created (production_line_id is a point-in-time snapshot).
    # Re-assigning a preparer to a (single) zone here would otherwise silently
    # orphan all of their past demand/returns from the shared history - so we
    # move that history along with the assignment. Team leaders (who can hold
    # several real production lines at once) are left untouched: their
    # requests must stay attributed to whichever specific line they were
    # actually for.
    if user.role == "preparer" and len(line_ids) == 1:
        zone_id = next(iter(line_ids))
        db.execute(
            update(Request)
            .where(Request.requested_by == user_id)
            .values(production_line_id=zone_id)
        )

    db.commit()
    return get_user_lines(user_id, db)


@router.post(
    "/production-lines",
    response_model=ProductionLineRead,
    status_code=status.HTTP_201_CREATED,
)
def create_production_line(
    payload: ProductionLineCreate,
    db: Session = Depends(get_db),
) -> ProductionLine:
    name = " ".join(payload.name.split())
    if not name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Line name cannot be empty")

    existing = db.scalar(
        select(ProductionLine).where(func.lower(ProductionLine.name) == name.lower())
    )
    if existing is not None:
        if payload.is_active and not existing.is_active:
            existing.is_active = True
            db.commit()
            db.refresh(existing)
        return existing

    line = ProductionLine(name=name, is_active=payload.is_active, is_zone=payload.is_zone)
    db.add(line)
    db.commit()
    db.refresh(line)
    return line


@router.post("/weekly-adjustment", response_model=WeeklyAdjustmentRead)
def set_weekly_adjustment(
    payload: WeeklyAdjustmentSet,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> WeeklyAdjustmentRead:
    """Freeze (frozen=True) or release (manual_adjustment>0) a PN+material this week."""
    part = db.get(PartNumber, payload.part_number_id)
    if part is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Part number not found")

    wk = week_start(datetime.now(UTC).date())
    row = db.scalar(
        select(WeeklyAdjustment).where(
            WeeklyAdjustment.week_start == wk,
            WeeklyAdjustment.part_number_id == payload.part_number_id,
            WeeklyAdjustment.material_code == payload.material_code,
        )
    )
    if row is None:
        row = WeeklyAdjustment(
            week_start=wk,
            part_number_id=payload.part_number_id,
            material_code=payload.material_code,
        )
        db.add(row)
    row.manual_adjustment = payload.manual_adjustment
    row.frozen = payload.frozen
    row.comment = payload.comment
    row.set_by = current_user.id
    db.commit()

    remaining = planning.weekly_remaining_by_pn_material(db, payload.part_number_id)
    return WeeklyAdjustmentRead(
        part_number_id=payload.part_number_id,
        material_code=payload.material_code,
        manual_adjustment=payload.manual_adjustment,
        frozen=payload.frozen,
        comment=payload.comment,
        qty_weekly_remaining=remaining.get(payload.material_code, 0.0),
    )
