"""BOM materials for a part number, each with current stock (read)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.master_data import Bom, Material
from app.models.stock import Stock
from app.schemas.catalog import MaterialStockRead

router = APIRouter(tags=["catalog"], dependencies=[Depends(get_current_user)])


@router.get("/materials", response_model=list[MaterialStockRead])
def list_materials(
    part_number_id: int = Query(..., description="Part number id"),
    db: Session = Depends(get_db),
) -> list[MaterialStockRead]:
    # Aggregate stock per material across all storage locations. Plain
    # SUM/MAX/GROUP BY — portable to SQLite and SQL Server alike.
    stock_summary = (
        select(
            Stock.material_code.label("material_code"),
            func.sum(Stock.quantity).label("qty_in_stock"),
            func.max(Stock.last_updated).label("stock_last_updated"),
        )
        .group_by(Stock.material_code)
        .subquery()
    )

    rows = db.execute(
        select(
            Bom.material_code,
            Material.description,
            Bom.qty_per_unit,
            stock_summary.c.qty_in_stock,
            stock_summary.c.stock_last_updated,
        )
        .join(Material, Material.material_code == Bom.material_code)
        .outerjoin(stock_summary, stock_summary.c.material_code == Bom.material_code)
        .where(Bom.part_number_id == part_number_id)
        .order_by(Bom.material_code)
    ).all()

    return [
        MaterialStockRead(
            material_code=row.material_code,
            description=row.description,
            qty_per_unit=float(row.qty_per_unit) if row.qty_per_unit is not None else None,
            qty_in_stock=float(row.qty_in_stock) if row.qty_in_stock is not None else 0.0,
            stock_last_updated=row.stock_last_updated,
        )
        for row in rows
    ]
