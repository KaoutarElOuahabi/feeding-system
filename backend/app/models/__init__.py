"""SQLAlchemy models.

Importing this package registers every model on ``Base.metadata`` — Alembic and
``Base.metadata.create_all`` rely on that side effect, so keep these imports.
"""

from app.core.database import Base
from app.models.feed_history import FeedHistory
from app.models.master_data import (
    Bom,
    DailyPlan,
    Material,
    PartNumber,
    ProductionLine,
    WeeklyAdjustment,
)
from app.models.procurement import ProcurementRequest
from app.models.requests import Request, RequestLine, Scan
from app.models.stock import Stock, StockImportLog
from app.models.users import User, UserLine

__all__ = [
    "Base",
    "User",
    "UserLine",
    "ProductionLine",
    "PartNumber",
    "Material",
    "Bom",
    "DailyPlan",
    "WeeklyAdjustment",
    "Stock",
    "StockImportLog",
    "Request",
    "RequestLine",
    "Scan",
    "FeedHistory",
    "ProcurementRequest",
]
