"""Schemas for admin data-management endpoints (stock + plan editors)."""

from datetime import date, datetime

from pydantic import BaseModel, Field


class StockManageRow(BaseModel):
    id: int
    hu: str
    material_code: str
    description: str | None
    storage_bin: str | None
    storage_type: str | None
    batch: str
    quantity: float
    last_updated: datetime


class StockManageList(BaseModel):
    items: list[StockManageRow]
    total: int
    page: int
    page_size: int


class StockManageCreate(BaseModel):
    material_code: str = Field(..., min_length=1, max_length=40)
    hu: str = Field(..., min_length=1, max_length=40)
    storage_bin: str | None = Field(default=None, max_length=30)
    storage_type: str | None = Field(default=None, max_length=10)
    batch: str = Field(default="", max_length=40)
    quantity: float = Field(..., gt=0)


class StockManageUpdate(BaseModel):
    quantity: float = Field(..., ge=0)
    storage_bin: str | None = Field(default=None, max_length=30)
    batch: str = Field(default="", max_length=40)


class MaterialManageRow(BaseModel):
    material_code: str
    description: str | None
    uom: str | None
    material_type: str | None  # FERT | HALB | ROH | None
    request_scope: str | None  # PREP | TL | BOTH | None (None = visible to both)


class MaterialManageList(BaseModel):
    items: list[MaterialManageRow]
    total: int
    page: int
    page_size: int


class MaterialManageUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=200)
    uom: str | None = Field(default=None, max_length=10)
    material_type: str | None = Field(default=None, max_length=10)
    request_scope: str | None = Field(default=None, max_length=10)


class PlanManageRow(BaseModel):
    id: int
    plan_date: date
    line_id: int
    line_name: str
    part_number_id: int | None
    part_number: str | None
    material_code: str
    description: str | None
    qty_needed_today: float


class PlanManageList(BaseModel):
    week_start: date
    week_end: date
    items: list[PlanManageRow]


class PlanManageCreate(BaseModel):
    plan_date: date
    line_id: int
    part_number_id: int
    material_code: str = Field(..., min_length=1, max_length=40)
    qty_needed_today: float = Field(..., ge=0)


class PlanManageUpdate(BaseModel):
    qty_needed_today: float = Field(..., ge=0)
