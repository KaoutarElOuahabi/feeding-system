"""Procurement/admin material master editor (description, unit, type, scope).

Materials themselves are only ever *created* by the weekly-plan / LT10 imports
(they refresh description/uom automatically). This editor exists purely to fix
gaps left by old data — e.g. a material that predates the ``uom`` column, one
whose description/unit was never populated by an import, or one that needs its
``material_type`` (FERT/HALB/ROH) or ``request_scope`` (PREP/TL/BOTH — which
request screen should offer it) classified.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.master_data import Material
from app.models.users import User
from app.schemas.manage import MaterialManageList, MaterialManageRow, MaterialManageUpdate
from app.services.imports import VALID_MATERIAL_TYPES, VALID_REQUEST_SCOPES

require_admin = require_role("procurement", "admin")

router = APIRouter(prefix="/materials/manage", tags=["materials-manage"])


@router.get("", response_model=MaterialManageList)
def list_materials(
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MaterialManageList:
    del current_user
    stmt = select(Material)

    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Material.material_code.ilike(pattern),
                Material.description.ilike(pattern),
            )
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    offset = (page - 1) * page_size
    rows = db.execute(
        stmt.order_by(Material.material_code).offset(offset).limit(page_size)
    ).scalars().all()

    return MaterialManageList(
        items=[
            MaterialManageRow(
                material_code=row.material_code,
                description=row.description,
                uom=row.uom,
                material_type=row.material_type,
                request_scope=row.request_scope,
            )
            for row in rows
        ],
        total=int(total),
        page=page,
        page_size=page_size,
    )


@router.patch("/{material_code}", response_model=MaterialManageRow)
def update_material(
    material_code: str,
    payload: MaterialManageUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> MaterialManageRow:
    del current_user
    material = db.get(Material, material_code)
    if material is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Material not found")

    if payload.description is not None:
        material.description = payload.description.strip() or None
    if payload.uom is not None:
        material.uom = payload.uom.strip().upper() or None
    if payload.material_type is not None:
        cleaned_type = payload.material_type.strip().upper() or None
        if cleaned_type is not None and cleaned_type not in VALID_MATERIAL_TYPES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"material_type must be one of {sorted(VALID_MATERIAL_TYPES)} or empty",
            )
        material.material_type = cleaned_type
    if payload.request_scope is not None:
        cleaned_scope = payload.request_scope.strip().upper() or None
        if cleaned_scope is not None and cleaned_scope not in VALID_REQUEST_SCOPES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"request_scope must be one of {sorted(VALID_REQUEST_SCOPES)} or empty",
            )
        material.request_scope = cleaned_scope

    db.commit()
    db.refresh(material)

    return MaterialManageRow(
        material_code=material.material_code,
        description=material.description,
        uom=material.uom,
        material_type=material.material_type,
        request_scope=material.request_scope,
    )
