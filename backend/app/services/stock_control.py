"""Stock Control business logic (admin only).

Restrictions live in ``weekly_adjustments`` for the current week, reusing the
existing ``frozen`` and ``manual_adjustment`` fields:

  * Block   -> ``frozen = True`` (weekly_remaining hard-forced to 0).
  * Max cap -> ``frozen = False`` and ``manual_adjustment = cap - weekly_total``,
    so the existing planning formula yields ``remaining = max(cap - used, 0)``.

They reset automatically when the next week's plan is imported (keyed per ISO
week), and lifting a restriction neutralises the row (frozen off, adjustment 0).
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dates import week_start
from app.models.master_data import (
    Bom,
    Material,
    PartNumber,
    ProductionLine,
    WeeklyAdjustment,
)
from app.models.users import User
from app.schemas.stock_control import (
    PartNumberOption,
    RestrictionCreate,
    RestrictionRow,
    RestrictionTarget,
)
from app.services import planning


def _pns_using(db: Session, material_code: str) -> list[tuple[int, str, str]]:
    """(pn_id, part_number, line_name) for every PN whose BOM uses the material."""
    return [
        (r.id, r.part_number, r.line_name)
        for r in db.execute(
            select(
                PartNumber.id,
                PartNumber.part_number,
                ProductionLine.name.label("line_name"),
            )
            .join(ProductionLine, ProductionLine.id == PartNumber.production_line_id)
            .join(Bom, Bom.part_number_id == PartNumber.id)
            .where(Bom.material_code == material_code)
            .order_by(ProductionLine.name, PartNumber.part_number)
        ).all()
    ]


def material_targets(db: Session, material_code: str) -> RestrictionTarget:
    """A material plus the part numbers that use it, for the add-restriction form."""
    mat = db.get(Material, material_code)
    pns = _pns_using(db, material_code)
    return RestrictionTarget(
        material_code=material_code,
        description=mat.description if mat else None,
        uom=mat.uom if mat else None,
        part_numbers=[
            PartNumberOption(part_number_id=pid, part_number=pn, production_line=line)
            for pid, pn, line in pns
        ],
    )


def _figure(db: Session, part_number_id: int, material_code: str):
    """The PN+material weekly figure (or None if the PN doesn't plan it this week)."""
    return planning.weekly_figures(db, part_number_id).get(material_code)


def set_restriction(db: Session, user: User, payload: RestrictionCreate) -> list[RestrictionRow]:
    """Block or cap a material on one PN or every PN that uses it (current week)."""
    if payload.restriction_type == "CAP" and payload.cap_qty is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "A max cap needs a quantity"
        )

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
        pn_ids = [pid for pid, _pn, _line in _pns_using(db, payload.material_code)]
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
        if payload.restriction_type == "BLOCK":
            row.frozen = True
            row.manual_adjustment = Decimal("0")
            row.comment = "Blocked (Stock Control)"
        else:  # CAP: store the adjustment that caps remaining at cap_qty.
            fig = _figure(db, pid, payload.material_code)
            weekly_total = fig.qty_weekly_total if fig else 0.0
            row.frozen = False
            row.manual_adjustment = Decimal(str(payload.cap_qty)) - Decimal(str(weekly_total))
            row.comment = f"Max cap {payload.cap_qty}/week (Stock Control)"
        row.set_by = user.id
    db.commit()
    return list_restrictions(db)


def remove_restriction(
    db: Session, user: User, material_code: str, part_number_id: int | None
) -> list[RestrictionRow]:
    """Lift a restriction instantly — neutralise the week's adjustment row(s)."""
    wk = week_start(datetime.now(UTC).date())
    stmt = select(WeeklyAdjustment).where(
        WeeklyAdjustment.week_start == wk,
        WeeklyAdjustment.material_code == material_code,
    )
    if part_number_id is not None:
        stmt = stmt.where(WeeklyAdjustment.part_number_id == part_number_id)
    rows = list(db.scalars(stmt).all())
    for row in rows:
        row.frozen = False
        row.manual_adjustment = Decimal("0")
        row.comment = "Restriction lifted (Stock Control)"
        row.set_by = user.id
    db.commit()
    return list_restrictions(db)


def list_restrictions(db: Session) -> list[RestrictionRow]:
    """Active restrictions this week, collapsing to "All PNs" where they're uniform."""
    wk = week_start(datetime.now(UTC).date())
    rows = db.execute(
        select(
            WeeklyAdjustment.part_number_id,
            WeeklyAdjustment.material_code,
            WeeklyAdjustment.manual_adjustment,
            WeeklyAdjustment.frozen,
        ).where(WeeklyAdjustment.week_start == wk)
    ).all()

    # Keep only rows that actually restrict: frozen (Block) or a non-zero cap.
    active = [r for r in rows if r.frozen or float(r.manual_adjustment or 0) != 0.0]
    if not active:
        return []

    codes = sorted({r.material_code for r in active})
    mats = {
        m.material_code: m
        for m in db.scalars(select(Material).where(Material.material_code.in_(codes))).all()
    }

    out: list[RestrictionRow] = []
    for code in codes:
        mat = mats.get(code)
        using = _pns_using(db, code)  # [(pn_id, part_number, line)]
        pn_meta = {pid: pn for pid, pn, _line in using}
        all_pn_ids = {pid for pid, _pn, _line in using}

        # Build a per-PN restriction descriptor for this material.
        per_pn: dict[int, tuple[str, float | None, float]] = {}
        for r in active:
            if r.material_code != code:
                continue
            fig = planning.weekly_figures(db, r.part_number_id).get(code)
            used = fig.qty_weekly_used if fig else 0.0
            total = fig.qty_weekly_total if fig else 0.0
            if r.frozen:
                per_pn[r.part_number_id] = ("BLOCK", None, used)
            else:
                cap = max(total + float(r.manual_adjustment or 0), 0.0)
                per_pn[r.part_number_id] = ("CAP", cap, used)

        # Group identical restrictions; collapse to "All PNs" when uniform across all.
        groups: dict[tuple[str, float | None], list[int]] = {}
        for pid, (rtype, cap, _used) in per_pn.items():
            groups.setdefault((rtype, cap), []).append(pid)

        for (rtype, cap), pids in groups.items():
            used_total = sum(per_pn[p][2] for p in pids)
            if len(all_pn_ids) > 1 and set(pids) == all_pn_ids:
                out.append(
                    RestrictionRow(
                        material_code=code,
                        material_desc=mat.description if mat else None,
                        uom=mat.uom if mat else None,
                        part_number_id=None,
                        part_number=None,
                        scope_label="All PNs",
                        restriction_type=rtype,
                        cap_qty=cap,
                        qty_weekly_used=used_total,
                    )
                )
            else:
                for pid in sorted(pids, key=lambda p: pn_meta.get(p, "")):
                    out.append(
                        RestrictionRow(
                            material_code=code,
                            material_desc=mat.description if mat else None,
                            uom=mat.uom if mat else None,
                            part_number_id=pid,
                            part_number=pn_meta.get(pid),
                            scope_label=pn_meta.get(pid, str(pid)),
                            restriction_type=rtype,
                            cap_qty=cap,
                            qty_weekly_used=per_pn[pid][2],
                        )
                    )
    out.sort(key=lambda r: (r.material_code, r.scope_label))
    return out
