"""Business logic for production requests (creation + line transitions).

Kept database-agnostic: ORM models and SQLAlchemy Core only, no raw SQL.
"""

from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.dates import plan_week_range, request_week_range, week_start
from app.models.master_data import (
    Bom,
    DailyPlan,
    Material,
    PartNumber,
    ProductionLine,
    WeeklyAdjustment,
)
from app.models.feed_history import FeedHistory
from app.models.requests import (
    Request,
    RequestLine,
    RequestLineStatus,
)
from app.models.stock import Stock
from app.models.users import User
from app.schemas.requests import RequestCreate, RequestLineCreate
from app.schemas.requests import MaterialReferenceRead, PreparationRequestCreate
from app.services.scoping import assigned_line_ids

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


def _frozen_material_comments(
    db: Session, part_number_id: int, codes: set[str]
) -> dict[str, str | None]:
    """Frozen materials for a PN by latest state, with optional procurement/admin note.

    Freeze is persistent until explicitly removed, so the latest row (any week)
    decides whether a PN+material is blocked.
    """
    if not codes:
        return {}
    out: dict[str, str | None] = {}
    for code in codes:
        latest = db.execute(
            select(WeeklyAdjustment.frozen, WeeklyAdjustment.comment)
            .where(
                WeeklyAdjustment.part_number_id == part_number_id,
                WeeklyAdjustment.material_code == code,
            )
            .order_by(WeeklyAdjustment.updated_at.desc(), WeeklyAdjustment.id.desc())
            .limit(1)
        ).first()
        if latest is None:
            continue
        frozen, comment = latest
        if bool(frozen):
            out[code] = comment
    return out


def _persistent_frozen_comments_for_material(
    db: Session, material_code: str
) -> tuple[bool, list[str]]:
    """(is_frozen, latest comments) across all PNs using one material.

    Used by preparation-demand flow that does not include part_number_id.
    ``is_frozen`` is true as soon as ANY PN using this material is frozen —
    independent of whether a comment was recorded (a freeze with no comment
    must still block, so "frozen" and "has a comment" are tracked separately).
    """
    pn_ids = list(
        db.scalars(
            select(Bom.part_number_id).where(Bom.material_code == material_code).distinct()
        ).all()
    )
    frozen_any = False
    comments: list[str] = []
    for pn_id in pn_ids:
        latest = db.execute(
            select(WeeklyAdjustment.frozen, WeeklyAdjustment.comment)
            .where(
                WeeklyAdjustment.part_number_id == pn_id,
                WeeklyAdjustment.material_code == material_code,
            )
            .order_by(WeeklyAdjustment.updated_at.desc(), WeeklyAdjustment.id.desc())
            .limit(1)
        ).first()
        if latest is None:
            continue
        frozen, comment = latest
        if not bool(frozen):
            continue
        frozen_any = True
        if comment and comment.strip():
            comments.append(comment.strip())
    return frozen_any, sorted(set(comments))


def _requested_by_material(lines: list[RequestLineCreate]) -> dict[str, float]:
    requested: dict[str, float] = defaultdict(float)
    for ln in lines:
        requested[ln.material_code] += float(ln.quantity)
    return dict(requested)


def _weekly_fed_by_material(
    db: Session, material_codes: set[str], today: date
) -> dict[str, float]:
    if not material_codes:
        return {}
    req_start, req_end = request_week_range(today)
    return {
        code: float(total or 0)
        for code, total in db.execute(
            select(RequestLine.material_code, func.sum(RequestLine.qty_fed))
            .join(Request, Request.id == RequestLine.request_id)
            .where(
                Request.is_return.is_(False),
                Request.created_at >= req_start,
                Request.created_at < req_end,
                RequestLine.status != RequestLineStatus.CANCELLED,
                RequestLine.material_code.in_(material_codes),
            )
            .group_by(RequestLine.material_code)
        ).all()
    }


def _global_cap_by_material(
    db: Session, material_code: str, today: date
) -> float | None:
    """Material-wide weekly cap when the same CAP is applied to every PN using it.

    Returns None when there is no uniform all-PN cap for this material.
    """
    pn_ids = set(
        db.scalars(
            select(Bom.part_number_id)
            .where(Bom.material_code == material_code)
            .distinct()
        ).all()
    )
    if not pn_ids:
        return None

    wk = week_start(today)
    plan_start, plan_end = plan_week_range(today)
    rows = db.execute(
        select(
            WeeklyAdjustment.part_number_id,
            WeeklyAdjustment.manual_adjustment,
            WeeklyAdjustment.frozen,
        ).where(
            WeeklyAdjustment.week_start == wk,
            WeeklyAdjustment.material_code == material_code,
            WeeklyAdjustment.part_number_id.in_(pn_ids),
        )
    ).all()
    by_pn = {int(pid): (float(adj or 0), bool(frozen)) for pid, adj, frozen in rows}
    if set(by_pn.keys()) != pn_ids:
        return None

    totals = {
        int(pid): float(total or 0)
        for pid, total in db.execute(
            select(DailyPlan.part_number_id, func.sum(DailyPlan.qty_needed_today))
            .where(
                DailyPlan.material_code == material_code,
                DailyPlan.plan_date >= plan_start,
                DailyPlan.plan_date < plan_end,
                DailyPlan.part_number_id.in_(pn_ids),
            )
            .group_by(DailyPlan.part_number_id)
        ).all()
    }

    cap_values: list[float] = []
    has_cap_signal = False
    for pid in pn_ids:
        adj, frozen = by_pn[pid]
        if frozen:
            return None
        if abs(adj) > _QTY_EPSILON:
            has_cap_signal = True
        cap_values.append(max(totals.get(pid, 0.0) + adj, 0.0))

    if not has_cap_signal:
        return None
    if max(cap_values) - min(cap_values) > _QTY_EPSILON:
        return None
    return cap_values[0]


def _enforce_global_caps_by_fed(
    db: Session, requested: dict[str, float], today: date
) -> None:
    """Block requests exceeding a material-wide all-PN cap, consumed by fed qty."""
    if not requested:
        return

    caps = {
        code: _global_cap_by_material(db, code, today)
        for code in requested
    }
    caps = {code: cap for code, cap in caps.items() if cap is not None}
    if not caps:
        return

    fed = _weekly_fed_by_material(db, set(caps.keys()), today)
    exceeded: list[str] = []
    reached: list[str] = []
    for code, req_qty in requested.items():
        cap = caps.get(code)
        if cap is None:
            continue
        used_fed = fed.get(code, 0.0)
        remaining = max(cap - used_fed, 0.0)
        if remaining <= _QTY_EPSILON:
            reached.append(f"{code} (cap {cap:g}, fed {used_fed:g})")
            continue
        if req_qty > remaining + _QTY_EPSILON:
            exceeded.append(f"{code} (remaining {remaining:g} of cap {cap:g}, fed {used_fed:g})")

    if reached:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Weekly cap reached (fed-based): " + ", ".join(sorted(reached)),
        )
    if exceeded:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This quantity exceeds fed-based weekly cap availability for: "
            + ", ".join(sorted(exceeded)),
        )


def _pn_planned_today(db: Session, line_id: int, part_number_id: int) -> bool:
    """True if this part number has a daily-plan entry for the active week on this line.

    Drives ``Request.is_planned``: a PN with no active-week plan is treated as an
    unplanned request.
    """
    today = datetime.now(UTC).date()
    plan_start, plan_end = plan_week_range(today)
    return (
        db.scalar(
            select(DailyPlan.id)
            .where(
                DailyPlan.production_line_id == line_id,
                DailyPlan.part_number_id == part_number_id,
                DailyPlan.plan_date >= plan_start,
                DailyPlan.plan_date < plan_end,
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
    db: Session, line_id: int, part_number_id: int | None, today: date
) -> dict[str, float]:
    """Per-material quantity still available this week for one PN on one line.

        Scope is (line_id + part_number_id + material_code):
            * frozen => remaining = 0
            * capped (manual_adjustment != 0) => remaining = max(cap - weekly_fed, 0)
            * default => remaining = max(weekly_planned + adjustment - weekly_requested, 0)
        where requested/fed exclude cancelled and return requests.
    """
    plan_start, plan_end = plan_week_range(today)
    req_start, req_end = request_week_range(today)
    wk = week_start(today)

    totals_stmt = select(DailyPlan.material_code, func.sum(DailyPlan.qty_needed_today)).where(
        DailyPlan.production_line_id == line_id,
        DailyPlan.plan_date >= plan_start,
        DailyPlan.plan_date < plan_end,
    )
    if part_number_id is not None:
        totals_stmt = totals_stmt.where(DailyPlan.part_number_id == part_number_id)
    totals = dict(db.execute(totals_stmt.group_by(DailyPlan.material_code)).all())

    used_stmt = (
        select(RequestLine.material_code, func.sum(RequestLine.quantity))
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.production_line_id == line_id,
            Request.is_return.is_(False),
            Request.created_at >= req_start,
            Request.created_at < req_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
    )
    if part_number_id is not None:
        used_stmt = used_stmt.where(Request.part_number_id == part_number_id)
    used = dict(db.execute(used_stmt.group_by(RequestLine.material_code)).all())

    fed_stmt = (
        select(RequestLine.material_code, func.sum(RequestLine.qty_fed))
        .join(Request, Request.id == RequestLine.request_id)
        .where(
            Request.production_line_id == line_id,
            Request.is_return.is_(False),
            Request.created_at >= req_start,
            Request.created_at < req_end,
            RequestLine.status != RequestLineStatus.CANCELLED,
        )
    )
    if part_number_id is not None:
        fed_stmt = fed_stmt.where(Request.part_number_id == part_number_id)
    fed = dict(db.execute(fed_stmt.group_by(RequestLine.material_code)).all())

    adjustments: dict[str, tuple[float, bool]] = {}
    if part_number_id is not None:
        adjustments = {
            code: (float(adj or 0), bool(frozen))
            for code, adj, frozen in db.execute(
                select(
                    WeeklyAdjustment.material_code,
                    WeeklyAdjustment.manual_adjustment,
                    WeeklyAdjustment.frozen,
                ).where(
                    WeeklyAdjustment.week_start == wk,
                    WeeklyAdjustment.part_number_id == part_number_id,
                )
            ).all()
        }

    codes = set(totals) | set(adjustments)
    return {
        code: (
            0.0
            if adjustments.get(code, (0.0, False))[1]
            else (
                max(
                    max(float(totals.get(code, 0)) + adjustments.get(code, (0.0, False))[0], 0.0)
                    - float(fed.get(code, 0)),
                    0.0,
                )
                if abs(adjustments.get(code, (0.0, False))[0]) > _QTY_EPSILON
                else max(
                    float(totals.get(code, 0))
                    + adjustments.get(code, (0.0, False))[0]
                    - float(used.get(code, 0)),
                    0.0,
                )
            )
        )
        for code in codes
    }


def _load_request(db: Session, request_id: int) -> Request:
    request = db.scalar(
        select(Request)
        .where(Request.id == request_id)
        .options(selectinload(Request.lines))
    )
    return _attach_uom_to_request_lines(db, request)


def _uom_by_material_code(db: Session, material_codes: set[str]) -> dict[str, str | None]:
    if not material_codes:
        return {}
    return {
        code: uom
        for code, uom in db.execute(
            select(Material.material_code, Material.uom).where(
                Material.material_code.in_(material_codes)
            )
        ).all()
    }


def _attach_uom_to_request_lines(db: Session, request: Request | None) -> Request | None:
    if request is None or not request.lines:
        return request
    uom_map = _uom_by_material_code(
        db, {line.material_code for line in request.lines}
    )
    for line in request.lines:
        setattr(line, "uom", uom_map.get(line.material_code))
    return request


def _attach_uom_to_line(db: Session, line: RequestLine) -> RequestLine:
    setattr(
        line,
        "uom",
        db.scalar(
            select(Material.uom).where(Material.material_code == line.material_code)
        ),
    )
    return line


def create_request(db: Session, user: User, payload: RequestCreate) -> Request:
    line = db.get(ProductionLine, payload.production_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Production line not found")

    today = datetime.now(UTC).date()
    requested_totals = _requested_by_material(payload.lines)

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
        frozen_with_comment = _frozen_material_comments(
            db, part.id, {ln.material_code for ln in payload.lines}
        )
        if frozen_with_comment:
            frozen = sorted(frozen_with_comment.keys())
            noted = [
                f"{code}: {comment.strip()}"
                for code, comment in frozen_with_comment.items()
                if comment and comment.strip()
            ]
            notes_suffix = (
                f" Procurement note: {noted[0]}" if len(noted) == 1 else (
                    f" Procurement notes: {'; '.join(sorted(noted))}" if noted else ""
                )
            )
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"This material is frozen and can't be requested: {', '.join(frozen)}.{notes_suffix}",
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
            remaining = _weekly_remaining_by_material(
                db,
                payload.production_line_id,
                part.id,
                today,
            )
            _enforce_weekly_limits(remaining, payload.lines)
    else:
        # Current path: requests are gated by this week's remaining quantity,
        # not a daily limit. A material may be requested beyond today's plan as
        # long as the week still has quantity left; it's blocked only once the
        # week is fully used (remaining = 0), or the requested quantity exceeds
        # what the week still allows. Materials not planned this week have no
        # remaining quantity and are rejected the same way.
        remaining = _weekly_remaining_by_material(
            db, payload.production_line_id, None, today
        )
        _enforce_weekly_limits(remaining, payload.lines)

    # When a CAP is applied to all PNs that use a material, enforce one global,
    # fed-based pool across team-leader + preparer flows.
    _enforce_global_caps_by_fed(db, requested_totals, today)

    request = Request(
        production_line_id=payload.production_line_id,
        part_number_id=payload.part_number_id,
        requested_by=user.id,
        note=payload.note,
        is_planned=is_planned,
        # V1: unplanned requests are gated through procurement approval.
        # Set to PENDING; procurement approves (APPROVED) or rejects (REJECTED).
        # Planned requests never carry unplanned_status (stays None).
        unplanned_status="PENDING" if not is_planned else None,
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


def search_material_references(
    db: Session, query: str, limit: int = 30
) -> list[MaterialReferenceRead]:
    max_per_source = max(limit * 3, 60)
    term = query.strip()

    def _code_rows(stmt):
        return [r[0] for r in db.execute(stmt.limit(max_per_source)).all()]

    codes: set[str] = set()
    if term:
        pattern = f"%{term}%"
        codes.update(
            _code_rows(
                select(Material.material_code).where(
                    or_(
                        Material.material_code.ilike(pattern),
                        Material.description.ilike(pattern),
                    )
                )
            )
        )
        codes.update(
            _code_rows(
                select(FeedHistory.material_code)
                .where(
                    or_(
                        FeedHistory.material_code.ilike(pattern),
                        FeedHistory.material_desc.ilike(pattern),
                    )
                )
                .distinct()
            )
        )
        codes.update(
            _code_rows(
                select(Stock.material_code)
                .where(Stock.material_code.ilike(pattern))
                .distinct()
            )
        )
        codes.update(
            _code_rows(
                select(DailyPlan.material_code)
                .where(DailyPlan.material_code.ilike(pattern))
                .distinct()
            )
        )
        codes.update(
            _code_rows(
                select(Bom.material_code)
                .where(Bom.material_code.ilike(pattern))
                .distinct()
            )
        )
        codes.update(
            _code_rows(
                select(RequestLine.material_code)
                .where(RequestLine.material_code.ilike(pattern))
                .distinct()
            )
        )
    else:
        # Initial quick-pick suggestions before typing: prioritize the maintained
        # materials catalog, then include any references seen in operations.
        codes.update(_code_rows(select(Material.material_code).order_by(Material.material_code)))
        codes.update(_code_rows(select(Stock.material_code).distinct()))
        codes.update(_code_rows(select(DailyPlan.material_code).distinct()))
        codes.update(_code_rows(select(Bom.material_code).distinct()))
        codes.update(_code_rows(select(RequestLine.material_code).distinct()))
        codes.update(_code_rows(select(FeedHistory.material_code).distinct()))

    if not codes:
        return []

    catalog_map = {
        row.material_code: (row.description, row.uom)
        for row in db.execute(
            select(Material.material_code, Material.description, Material.uom).where(
                Material.material_code.in_(codes)
            )
        ).all()
    }
    # Materials classified request_scope='TL' are team-leader-only (ready to feed
    # straight to assembly, no prep step needed); the preparation picker excludes
    # them. Unclassified materials stay visible here (fail open).
    tl_only = {
        code
        for code, in db.execute(
            select(Material.material_code).where(
                Material.material_code.in_(codes), Material.request_scope == "TL"
            )
        ).all()
    }
    codes = codes - tl_only
    if not codes:
        return []

    history_fallback: dict[str, tuple[str | None, str | None]] = {}
    for row in db.execute(
        select(FeedHistory.material_code, FeedHistory.material_desc, FeedHistory.uom)
        .where(FeedHistory.material_code.in_(codes))
        .order_by(FeedHistory.fed_at.desc())
    ).all():
        if row.material_code not in history_fallback:
            history_fallback[row.material_code] = (row.material_desc, row.uom)

    ordered_codes = sorted(codes)[:limit]
    rows = []
    for code in ordered_codes:
        desc, uom = catalog_map.get(code, (None, None))
        if desc is None and code in history_fallback:
            desc = history_fallback[code][0]
        if uom is None and code in history_fallback:
            uom = history_fallback[code][1]
        rows.append((code, desc, uom))

    return [
        MaterialReferenceRead(
            material_code=row[0],
            description=row[1],
            uom=row[2],
        )
        for row in rows
    ]


def create_preparation_request(
    db: Session, user: User, payload: PreparationRequestCreate
) -> Request:
    allowed_line_ids = assigned_line_ids(db, user.id)
    chosen_line_id = payload.production_line_id
    if chosen_line_id is None:
        if allowed_line_ids:
            chosen_line_id = min(allowed_line_ids)
        else:
            neutral_zone_name = f"Unassigned preparation - {user.personnel_id}"
            neutral_zone = db.scalar(
                select(ProductionLine).where(
                    ProductionLine.name == neutral_zone_name,
                    ProductionLine.is_zone.is_(True),
                )
            )
            if neutral_zone is None:
                neutral_zone = ProductionLine(
                    name=neutral_zone_name,
                    is_active=True,
                    is_zone=True,
                )
                db.add(neutral_zone)
                db.flush()
            chosen_line_id = neutral_zone.id
    elif allowed_line_ids and chosen_line_id not in allowed_line_ids:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You can only create preparation requests for your assigned lines",
        )

    line = db.get(ProductionLine, chosen_line_id)
    if line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Production line not found")

    material = db.get(Material, payload.material_code)
    if material is None:
        # Never create master-data references from demand input: unknown codes
        # must be introduced through controlled imports (LT10 / plan).
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Material reference not found. Add it through LT10 import, then retry.",
        )

    # Preparation requests are blocked when the latest material state is frozen on
    # any PN that uses this material (persistent until explicitly unblocked).
    is_frozen, notes = _persistent_frozen_comments_for_material(db, payload.material_code)
    if is_frozen:
        notes_suffix = (
            f" Procurement note: {notes[0]}" if len(notes) == 1 else (
                f" Procurement notes: {'; '.join(notes)}" if notes else ""
            )
        )
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"This material is frozen and can't be requested: {payload.material_code}.{notes_suffix}",
        )

    # Preparation demand joins the same global material cap pool (when all-PN CAP exists).
    today = datetime.now(UTC).date()
    _enforce_global_caps_by_fed(
        db,
        {payload.material_code: float(payload.quantity)},
        today,
    )

    request = Request(
        production_line_id=chosen_line_id,
        part_number_id=None,
        requested_by=user.id,
        note=payload.note,
        is_planned=True,
        unplanned_status=None,
    )
    request.lines.append(
        RequestLine(
            material_code=payload.material_code,
            quantity=Decimal(str(payload.quantity)),
            status=RequestLineStatus.SENT,
        )
    )

    db.add(request)
    db.commit()
    return _load_request(db, request.id)


def create_return_request(
    db: Session,
    request_line_id: int,
    qty_to_return: float,
    cause: str,
    vda_hu_object: str,
    note: str | None,
    user_id: int,
) -> Request:
    """Create a return request linked to an already-fed source request line."""
    source_line = db.get(RequestLine, request_line_id)
    if source_line is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request line not found")
    if source_line.status not in (RequestLineStatus.IN_PROGRESS, RequestLineStatus.DONE):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Returns can be created only for IN_PROGRESS or DONE lines",
        )

    fed_qty = float(source_line.qty_fed)
    if qty_to_return > fed_qty + _QTY_EPSILON:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"qty_to_return ({qty_to_return:g}) cannot exceed qty_fed ({fed_qty:g})",
        )

    source_request = source_line.request
    vda_hu = vda_hu_object.strip()
    if not vda_hu:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "HU is required",
        )

    return_note = f"Return: {cause} - VDA HU: {vda_hu}"
    if note and note.strip():
        return_note = f"{return_note} - {note.strip()}"

    request = Request(
        production_line_id=source_request.production_line_id,
        part_number_id=source_request.part_number_id,
        requested_by=user_id,
        note=return_note,
        is_planned=source_request.is_planned,
        unplanned_status=source_request.unplanned_status,
        is_return=True,
        source_request_line_id=source_line.id,
    )
    request.lines.append(
        RequestLine(
            material_code=source_line.material_code,
            quantity=Decimal(str(qty_to_return)),
            status=RequestLineStatus.SENT,
            qty_fed=Decimal("0"),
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
    requests = list(db.scalars(stmt).all())
    if not requests:
        return requests
    _attach_requester_identity(db, requests)
    material_codes = {
        line.material_code
        for request in requests
        for line in request.lines
    }
    uom_map = _uom_by_material_code(db, material_codes)
    for request in requests:
        for line in request.lines:
            setattr(line, "uom", uom_map.get(line.material_code))
    return requests


def get_all_requests(
    db: Session, status_filter: RequestLineStatus | None = None
) -> list[Request]:
    """Return every request for admin read-only monitoring."""
    stmt = (
        select(Request)
        .options(selectinload(Request.lines))
        .order_by(Request.created_at.desc(), Request.id.desc())
    )
    if status_filter is not None:
        stmt = stmt.where(Request.lines.any(RequestLine.status == status_filter))

    requests = list(db.scalars(stmt).all())
    if not requests:
        return requests
    _attach_requester_identity(db, requests)
    material_codes = {
        line.material_code for request in requests for line in request.lines
    }
    uom_map = _uom_by_material_code(db, material_codes)
    for request in requests:
        for line in request.lines:
            setattr(line, "uom", uom_map.get(line.material_code))
    return requests


def get_preparation_shared_requests(
    db: Session, user: User, status_filter: RequestLineStatus | None = None
) -> list[Request]:
    """Requests/returns visible to preparers sharing the same assigned lines."""
    visible_line_ids = assigned_line_ids(db, user.id)

    stmt = select(Request).options(selectinload(Request.lines)).order_by(
        Request.created_at.desc(), Request.id.desc()
    )
    if visible_line_ids:
        stmt = stmt.where(Request.production_line_id.in_(visible_line_ids))
    else:
        # Safety fallback: without explicit line assignment, expose only own history.
        stmt = stmt.where(Request.requested_by == user.id)

    if status_filter is not None:
        stmt = stmt.where(Request.lines.any(RequestLine.status == status_filter))

    requests = list(db.scalars(stmt).all())
    if not requests:
        return requests

    _attach_requester_identity(db, requests)
    material_codes = {
        line.material_code
        for request in requests
        for line in request.lines
    }
    uom_map = _uom_by_material_code(db, material_codes)
    for request in requests:
        for line in request.lines:
            setattr(line, "uom", uom_map.get(line.material_code))
    return requests


def _attach_requester_identity(db: Session, requests: list[Request]) -> None:
    requester_ids = {request.requested_by for request in requests}
    people = {
        user_id: (full_name, personnel_id)
        for user_id, full_name, personnel_id in db.execute(
            select(User.id, User.full_name, User.personnel_id).where(
                User.id.in_(requester_ids)
            )
        ).all()
    }

    for request in requests:
        full_name, personnel_id = people.get(
            request.requested_by, (None, None)
        )
        setattr(request, "requested_by_name", full_name)
        setattr(request, "requested_by_personnel_id", personnel_id)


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
    if line.request.is_return:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Return requests cannot be cancelled",
        )
    if line.status != RequestLineStatus.SENT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot cancel a line in status {line.status} — only SENT lines can be cancelled",
        )
    line.status = RequestLineStatus.CANCELLED
    db.commit()
    db.refresh(line)
    return _attach_uom_to_line(db, line)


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
    return _attach_uom_to_line(db, line)
