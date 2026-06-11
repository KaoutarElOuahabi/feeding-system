"""Auth request/response schemas."""

from pydantic import BaseModel, Field, field_validator

from app.core.roles import SELF_SIGNUP_ROLES


class LoginRequest(BaseModel):
    personnel_id: str = Field(..., min_length=1, max_length=20)
    password: str = Field(..., min_length=1)


class SignupRequest(BaseModel):
    """A new person registering themselves — created as pending until approved."""

    personnel_id: str = Field(..., min_length=1, max_length=20)
    full_name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    role: str = Field(..., description="Requested role (admin not allowed here)")

    @field_validator("role")
    @classmethod
    def _role_is_self_signup(cls, value: str) -> str:
        if value not in SELF_SIGNUP_ROLES:
            allowed = ", ".join(sorted(SELF_SIGNUP_ROLES))
            raise ValueError(f"Role must be one of: {allowed}")
        return value


class SignupResponse(BaseModel):
    """Confirmation that a signup was recorded and is awaiting approval."""

    personnel_id: str
    full_name: str
    role: str
    status: str
    message: str


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1)


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
