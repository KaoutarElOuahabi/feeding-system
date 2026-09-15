"""Admin schemas: dashboard, user management, line assignment, weekly freeze/release."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.roles import ROLES
from app.models.users import UserStatus
from app.schemas.catalog import ProductionLineRead


def _validate_role(value: str) -> str:
    if value not in ROLES:
        raise ValueError(f"Role must be one of: {', '.join(sorted(ROLES))}")
    return value


class AdminUserCreate(BaseModel):
    """Admin creates an account directly — active immediately (no approval needed)."""

    personnel_id: str = Field(..., min_length=1, max_length=20)
    full_name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    role: str

    @field_validator("role")
    @classmethod
    def _role(cls, value: str) -> str:
        return _validate_role(value)


class AdminUserUpdate(BaseModel):
    """Partial update of a user: rename, change role, approve/reject, (de)activate."""

    personnel_id: str | None = Field(default=None, min_length=1, max_length=20)
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = None
    status: UserStatus | None = None
    is_active: bool | None = None

    @field_validator("role")
    @classmethod
    def _role(cls, value: str | None) -> str | None:
        return None if value is None else _validate_role(value)


class AdminUserRead(BaseModel):
    """A user as shown on the admin page, with assigned production lines."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    personnel_id: str
    full_name: str
    role: str
    status: str
    is_active: bool
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None = None
    last_seen_at: datetime | None = None
    session_started_at: datetime | None = None
    online: bool = False
    active_seconds: int | None = None
    lines: list[ProductionLineRead] = Field(default_factory=list)


class AdminDashboardUserStat(BaseModel):
    role: str
    total: int
    active: int
    online: int


class AdminDashboardFeed(BaseModel):
    material_code: str
    material_desc: str | None
    quantity: float
    uom: str | None
    production_line: str | None
    fed_by_name: str | None
    fed_at: datetime


class AdminDashboard(BaseModel):
    as_of: datetime
    day: date
    planned_quantity: float
    fed_quantity: float
    progress_percent: float
    planned_rows: int
    active_request_lines: int
    completed_request_lines: int
    completed_today: int
    no_stock_request_lines: int
    user_stats: list[AdminDashboardUserStat]
    latest_feeds: list[AdminDashboardFeed]


class AdminPasswordReset(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class AdminUserDeleteConfirm(BaseModel):
    admin_password: str = Field(..., min_length=1, max_length=128)
    confirm_personnel_id: str = Field(..., min_length=1, max_length=20)


class UserLinesUpdate(BaseModel):
    """Replace a team leader's assigned lines with this exact set."""

    line_ids: list[int] = Field(default_factory=list)


class ProductionLineCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    is_active: bool = True
    # True to create a manually-managed preparation zone / shared-id instead of
    # a real production line (those are only ever created by master-data import).
    is_zone: bool = False


class WeeklyAdjustmentSet(BaseModel):
    """Manually freeze or release a PN+material for the current week."""

    part_number_id: int
    material_code: str = Field(..., min_length=1, max_length=40)
    # Signed: negative reduces the weekly allowance, positive adds (a release).
    manual_adjustment: float = 0.0
    frozen: bool = False  # hard-force remaining to 0 regardless of plan
    comment: str | None = None


class WeeklyAdjustmentRead(BaseModel):
    part_number_id: int
    material_code: str
    manual_adjustment: float
    frozen: bool
    comment: str | None
    qty_weekly_remaining: float  # resulting remaining after this override
