"""SQLAlchemy models.

Importing this package registers every model on ``Base.metadata`` — Alembic and
``Base.metadata.create_all`` rely on that side effect, so keep these imports.
"""

from app.core.database import Base
from app.models.master_data import Bom, DailyPlan, Material, PartNumber, ProductionLine
from app.models.requests import Request, RequestLine
from app.models.stock import Stock, StockImportLog
from app.models.users import User

__all__ = [
    "Base",
    "User",
    "ProductionLine",
    "PartNumber",
    "Material",
    "Bom",
    "DailyPlan",
    "Stock",
    "StockImportLog",
    "Request",
    "RequestLine",
]
