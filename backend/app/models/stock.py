"""Stock (sourced from the SAP LT10 export) and the LT10 ingestion audit log."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Stock(Base):
    __tablename__ = "stock"

    id: Mapped[int] = mapped_column(primary_key=True)
    material_code: Mapped[str] = mapped_column(
        ForeignKey("materials.material_code"), nullable=False
    )
    storage_type: Mapped[str | None] = mapped_column(String(10))  # ST: 211 (WH), 981 (AUDIT)
    storage_bin: Mapped[str | None] = mapped_column(String(30))
    # Handling unit / box barcode (LT10 "Storage Unit"). One row per HU box where
    # present; rows without an HU are aggregated per bin (hu = ''). Scanned to feed.
    hu: Mapped[str] = mapped_column(String(40), nullable=False, server_default=text("''"))
    # LT10 "Batch" — drives FIFO at the scan page: "INV-" batches feed first, then
    # numeric batches smallest-first (smallest = oldest). Shown on every box for traceability.
    batch: Mapped[str] = mapped_column(String(40), nullable=False, server_default=text("''"))
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), nullable=False, server_default=text("0")
    )
    last_updated: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # Batch is part of the per-box key (migration 0006) so two batches in the
        # same bin/HU stay distinct for FIFO. Named to match the migration.
        UniqueConstraint(
            "storage_type", "storage_bin", "material_code", "hu", "batch",
            name="uq_stock_hu",
        ),
        Index("idx_stock_material", "material_code"),
        Index("idx_stock_hu", "hu"),
    )


class StockImportLog(Base):
    """Audit log of file imports (LT10 stock *and* weekly plan).

    One table serves both; ``import_type`` distinguishes them and ``imported_by``
    records who ran it (null for legacy CLI runs before Stage E).
    """

    __tablename__ = "stock_import_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_file: Mapped[str | None] = mapped_column(String(255))
    import_type: Mapped[str | None] = mapped_column(String(20))  # 'plan' | 'lt10'
    rows_loaded: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str | None] = mapped_column(String(20))  # OK | FAILED
    message: Mapped[str | None] = mapped_column(Text)
    imported_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    imported_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
