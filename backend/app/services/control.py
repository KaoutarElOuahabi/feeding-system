"""Control / freeze list: which (PN, material) are at / near / over the weekly plan.

This is the consumption-control view for admin + procurement. It reuses the same
weekly figures the team-leader flow is gated on (``planning.weekly_figures``), so
"remaining" here is exactly what blocks a team leader. Freezing sets the
``WeeklyAdjustment.frozen`` flag (preserving any manual_adjustment), which hard-
forces remaining to 0 and blocks the material from team leaders entirely.
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.dates import plan_week_range, request_week_range, week_start
from app.models.master_data import (
    Bom,
    DailyPlan,
    Material,
    PartNumber,
    ProductionLine,
    WeeklyAdjustment,
)
from app.models.requests import Request, RequestLine, RequestLineStatus
from app.models.users import User
from app.schemas.control import (
    ControlMaterialRow,
    FreezeSet,
    MaterialFreezeSet,
    MaterialSearchRow,
    MaterialUsage,
    MaterialUsageRow,
)
from app.services import planning

# "Near" the weekly plan = within this fraction of the total still remaining.
_NEAR_FRACTION = 0.1


def _flag(total: float, used: float, remaining: float) -> str | None:
    """Consumption flag vs the weekly plan, or None when comfortably under plan."""
    if used > total:
        return "OVER"  # consumed beyond the weekly plan (includes unplanned use)
    if remaining <= 0:
        return "AT_LIMIT"  # weekly quantity exhausted
    if total > 0 and remaining <= _NEAR_FRACTION * total:
        return "NEAR"
    return None


def control_list(db: Session) -> list[ControlMaterialRow]:
    """All PN+material rows at/near/over the weekly plan, or frozen, this week."""
    today = datetime.now(UTC).date()
    wk = week_start(today)
    plan_start, plan_end = plan_week_range(today)
    req_start, req_end = request_week_range(today)

    # The part numbers worth checking this week: anything planned, requested, or
    # already overridden. (A PN with no activity at all can't be at/near/over.)
    planned_pns = set(
        db.scalars(
            select(DailyPlan.part_number_id).where(
                DailyPlan.part_number_id.is_not(None),
                DailyPlan.plan_date >= plan_start,
                DailyPlan.plan_date < plan_end,
            )
        ).all()
    )
    requested_pns = set(
        db.scalars(
            select(Request.part_number_id)
            .join(RequestLine, RequestLine.request_id == Request.id)
            .where(
                Request.part_number_id.is_not(None),
                Request.created_at >= req_start,
                Request.created_at < req_end,
                RequestLine.status != RequestLineStatus.CANCELLED,
            )
        ).all()
    )
    adjusted_pns = set(
        db.scalars(
            select(WeeklyAdjustment.part_number_id).where(
                WeeklyAdjustment.week_start == wk
            )
        ).all()
    )
    pn_ids = {pn for pn in (planned_pns | requested_pns | adjusted_pns) if pn is not None}
    if not pn_ids:
        return []

    # PN + line metadata in one shot.
    pn_meta = {
        row.id: (row.part_number, row.production_line_id, row.line_name)
        for row in db.execute(
            select(
                PartNumber.id,
                PartNumber.part_number,
                PartNumber.production_line_id,
                ProductionLine.name.label("line_name"),
            ).join(ProductionLine, ProductionLine.id == PartNumber.production_line_id)
            .where(PartNumber.id.in_(pn_ids))
        ).all()
    }
    # This week's overrides keyed by (pn, material) for the frozen flag + adjustment.
    overrides = {
        (row.part_number_id, row.material_code): (float(row.manual_adjustment or 0), bool(row.frozen))
        for row in db.execute(
            select(
                WeeklyAdjustment.part_number_id,
                WeeklyAdjustment.material_code,
                WeeklyAdjustment.manual_adjustment,
                WeeklyAdjustment.frozen,
            ).where(WeeklyAdjustment.week_start == wk)
        ).all()
    }

    rows: list[ControlMaterialRow] = []
    for pn_id in pn_ids:
        meta = pn_meta.get(pn_id)
        if meta is None:
            continue
        part_number, line_id, line_name = meta
        for code, fig in planning.weekly_figures(db, pn_id).items():
            adj, frozen = overrides.get((pn_id, code), (0.0, False))
            flag = _flag(
                fig.qty_weekly_total, fig.qty_weekly_used, fig.qty_weekly_remaining
            )
            # Show it if it's flagged or frozen; a frozen-but-otherwise-fine row
            # still needs an Unfreeze button.
            if flag is None and not frozen:
                continue
            rows.append(
                ControlMaterialRow(
                    production_line_id=line_id,
                    production_line=line_name,
                    part_number_id=pn_id,
                    part_number=part_number,
                    material_code=code,
                    material_desc=fig.description,
                    uom=fig.uom,
                    qty_weekly_total=fig.qty_weekly_total,
                    qty_weekly_used=fig.qty_weekly_used,
                    qty_weekly_fed=fig.qty_weekly_fed,
                    qty_weekly_remaining=fig.qty_weekly_remaining,
                    manual_adjustment=adj,
                    frozen=frozen,
                    flag=flag or "AT_LIMIT",
                )
            )

    # Most urgent first: OVER, then AT_LIMIT, then NEAR; then by material code.
    order = {"OVER": 0, "AT_LIMIT": 1, "NEAR": 2}
    rows.sort(key=lambda r: (order.get(r.flag, 3), r.production_line, r.material_code))
    return rows


def set_freeze(db: Session, user: User, payload: FreezeSet) -> ControlMaterialRow:
    """Freeze or unfreeze a PN+material for the current week (preserves adjustment)."""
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
            manual_adjustment=Decimal("0"),
        )
        db.add(row)
    row.frozen = payload.frozen
    if payload.comment is not None:
        row.comment = payload.comment
    row.set_by = user.id
    db.commit()

    fig = planning.weekly_figures(db, payload.part_number_id).get(payload.material_code)
    line_name, line_id = db.execute(
        select(ProductionLine.name, ProductionLine.id).where(
            ProductionLine.id == part.production_line_id
        )
    ).one()
    flag = (
        _flag(fig.qty_weekly_total, fig.qty_weekly_used, fig.qty_weekly_remaining)
        if fig
        else None
    )
    return ControlMaterialRow(
        production_line_id=line_id,
        production_line=line_name,
        part_number_id=payload.part_number_id,
        part_number=part.part_number,
        material_code=payload.material_code,
        material_desc=fig.description if fig else None,
        uom=fig.uom if fig else None,
        qty_weekly_total=fig.qty_weekly_total if fig else 0.0,
        qty_weekly_used=fig.qty_weekly_used if fig else 0.0,
        qty_weekly_fed=fig.qty_weekly_fed if fig else 0.0,
        qty_weekly_remaining=fig.qty_weekly_remaining if fig else 0.0,
        manual_adjustment=float(row.manual_adjustment or 0),
        frozen=row.frozen,
        flag=flag or "AT_LIMIT",
    )


# --- Freeze-by-material (V1 Step 7) -----------------------------------------
def search_materials(db: Session, q: str, limit: int = 50) -> list[MaterialSearchRow]:
    """Raw materials (those used in some BOM) matching a code/description search."""
    term = f"%{q.strip()}%"
    used = select(Bom.material_code).distinct().scalar_subquery()
    rows = db.execute(
        select(Material.material_code, Material.description, Material.uom)
        .where(Material.material_code.in_(used))
        .where(or_(Material.material_code.ilike(term), Material.description.ilike(term)))
        .order_by(Material.material_code)
        .limit(limit)
    ).all()
    return [
        MaterialSearchRow(material_code=code, description=desc, uom=uom)
        for code, desc, uom in rows
    ]


def _material_frozen_map(db: Session, material_code: str) -> dict[int, bool]:
    """This week's frozen flag per part_number_id for one material."""
    wk = week_start(datetime.now(UTC).date())
    return {
        pn: bool(frozen)
        for pn, frozen in db.execute(
            select(WeeklyAdjustment.part_number_id, WeeklyAdjustment.frozen).where(
                WeeklyAdjustment.week_start == wk,
                WeeklyAdjustment.material_code == material_code,
            )
        ).all()
    }


def material_usage(db: Session, material_code: str) -> MaterialUsage:
    """Every (line, PN) whose BOM uses the material, with its current freeze state."""
    mat = db.get(Material, material_code)
    frozen_map = _material_frozen_map(db, material_code)
    rows = db.execute(
        select(
            PartNumber.id,
            PartNumber.part_number,
            ProductionLine.id.label("line_id"),
            ProductionLine.name.label("line_name"),
            Bom.qty_per_unit,
        )
        .join(ProductionLine, ProductionLine.id == PartNumber.production_line_id)
        .join(Bom, Bom.part_number_id == PartNumber.id)
        .where(Bom.material_code == material_code)
        .order_by(ProductionLine.name, PartNumber.part_number)
    ).all()
    usage = [
        MaterialUsageRow(
            production_line_id=r.line_id,
            production_line=r.line_name,
            part_number_id=r.id,
            part_number=r.part_number,
            qty_per_unit=float(r.qty_per_unit) if r.qty_per_unit is not None else None,
            frozen=frozen_map.get(r.id, False),
        )
        for r in rows
    ]
    return MaterialUsage(
        material_code=material_code,
        description=mat.description if mat else None,
        uom=mat.uom if mat else None,
        usage=usage,
    )


def freeze_material(db: Session, user: User, payload: MaterialFreezeSet) -> MaterialUsage:
    """Freeze/unfreeze a material across all PNs that use it, or just one PN.

    Upserts this week's WeeklyAdjustment per target PN (preserving any
    manual_adjustment), then returns the refreshed usage so the page re-renders.
    """
    if payload.part_number_id is not None:
        uses = db.scalar(
            select(Bom.id).where(
                Bom.part_number_id == payload.part_number_id,
                Bom.material_code == payload.material_code,
            )
        )
        if uses is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "That part number's BOM does not use this material",
            )
        pn_ids = [payload.part_number_id]
    else:
        pn_ids = list(
            db.scalars(
                select(Bom.part_number_id)
                .where(Bom.material_code == payload.material_code)
                .distinct()
            ).all()
        )
    if not pn_ids:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No part numbers use this material"
        )

    wk = week_start(datetime.now(UTC).date())
    existing = {
        row.part_number_id: row
        for row in db.scalars(
            select(WeeklyAdjustment).where(
                WeeklyAdjustment.week_start == wk,
                WeeklyAdjustment.material_code == payload.material_code,
                WeeklyAdjustment.part_number_id.in_(pn_ids),
            )
        ).all()
    }
    for pid in pn_ids:
        row = existing.get(pid)
        if row is None:
            row = WeeklyAdjustment(
                week_start=wk,
                part_number_id=pid,
                material_code=payload.material_code,
                manual_adjustment=Decimal("0"),
            )
            db.add(row)
        row.frozen = payload.frozen
        if payload.comment is not None:
            row.comment = payload.comment
        row.set_by = user.id
    db.commit()
    return material_usage(db, payload.material_code)
