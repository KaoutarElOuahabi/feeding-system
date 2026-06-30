"""Procurement/admin stock editor endpoints."""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.master_data import Material
from app.models.stock import Stock
from app.models.users import User
from app.schemas.manage import (
    StockManageCreate,
    StockManageList,
    StockManageRow,
    StockManageUpdate,
)

require_admin = require_role("procurement", "admin")

router = APIRouter(prefix="/stock/manage", tags=["stock-manage"])


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@router.get("", response_model=StockManageList)
def list_stock(
    q: str | None = Query(default=None),
    material_code: str | None = Query(default=None),
    hu: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> StockManageList:
    del current_user
    stmt = (
        select(
            Stock.id,
            Stock.hu,
            Stock.material_code,
            Material.description,
            Stock.storage_bin,
            Stock.storage_type,
            Stock.batch,
            Stock.quantity,
            Stock.last_updated,
        )
        .outerjoin(Material, Material.material_code == Stock.material_code)
    )

    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Stock.material_code.ilike(pattern),
                Stock.hu.ilike(pattern),
            )
        )
    if material_code:
        pattern = f"%{material_code.strip()}%"
        stmt = stmt.where(Stock.material_code.ilike(pattern))
    if hu:
        pattern = f"%{hu.strip()}%"
        stmt = stmt.where(Stock.hu.ilike(pattern))

    effective_page_size = min(page_size, 50) if q else page_size
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    offset = (page - 1) * effective_page_size
    rows = db.execute(
        stmt.order_by(Stock.last_updated.desc(), Stock.id.desc())
        .offset(offset)
        .limit(effective_page_size)
    ).all()

    return StockManageList(
        items=[
            StockManageRow(
                id=row.id,
                hu=row.hu,
                material_code=row.material_code,
                description=row.description,
                storage_bin=row.storage_bin,
                storage_type=row.storage_type,
                batch=row.batch,
                quantity=float(row.quantity),
                last_updated=row.last_updated,
            )
            for row in rows
        ],
        total=int(total),
        page=page,
        page_size=effective_page_size,
    )


@router.post("", response_model=StockManageRow, status_code=status.HTTP_201_CREATED)
def create_stock(
    payload: StockManageCreate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> StockManageRow:
    del current_user
    material = db.get(Material, payload.material_code)
    if material is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="material_code does not exist",
        )

    row = Stock(
        material_code=payload.material_code,
        hu=payload.hu,
        storage_bin=payload.storage_bin,
        storage_type=payload.storage_type,
        batch=payload.batch,
        quantity=Decimal(str(payload.quantity)),
        last_updated=_utcnow_naive(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    return StockManageRow(
        id=row.id,
        hu=row.hu,
        material_code=row.material_code,
        description=material.description,
        storage_bin=row.storage_bin,
        storage_type=row.storage_type,
        batch=row.batch,
        quantity=float(row.quantity),
        last_updated=row.last_updated,
    )


@router.patch("/{stock_id}", response_model=StockManageRow)
def update_stock(
    stock_id: int,
    payload: StockManageUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> StockManageRow:
    del current_user
    row = db.get(Stock, stock_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stock row not found")

    row.quantity = Decimal(str(payload.quantity))
    row.storage_bin = payload.storage_bin
    row.batch = payload.batch
    row.last_updated = _utcnow_naive()
    db.commit()
    db.refresh(row)

    desc = db.scalar(
        select(Material.description).where(Material.material_code == row.material_code)
    )
    return StockManageRow(
        id=row.id,
        hu=row.hu,
        material_code=row.material_code,
        description=desc,
        storage_bin=row.storage_bin,
        storage_type=row.storage_type,
        batch=row.batch,
        quantity=float(row.quantity),
        last_updated=row.last_updated,
    )


@router.delete("/{stock_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_stock(
    stock_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    del current_user
    row = db.get(Stock, stock_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stock row not found")
    db.delete(row)
    db.commit()
