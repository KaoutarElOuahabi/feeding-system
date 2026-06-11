"""User response schemas. Never exposes password_hash."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    personnel_id: str
    full_name: str
    role: str
    status: str
    is_active: bool
    created_at: datetime
