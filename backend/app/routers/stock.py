"""Stock-history endpoint (planner + procurement + admin).

Per material, per week: starting stock, fed, remaining (calculated), and whether
consumption stayed under the weekly plan. The proof of consumption control.
"""

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import require_role
from app.models.users import User
from app.schemas.stock import StockHistory
from app.services import stock_history as stock_service

require_stock_history = require_role("planner", "procurement", "admin")

router = APIRouter(prefix="/stock", tags=["stock"])


@router.get("/history", response_model=StockHistory)
def get_stock_history(
    week: date | None = None,
    current_user: User = Depends(require_stock_history),
    db: Session = Depends(get_db),
) -> StockHistory:
    """Per-material starting/fed/remaining + plan for the given week (default: this week)."""
    return stock_service.stock_history(db, week)
