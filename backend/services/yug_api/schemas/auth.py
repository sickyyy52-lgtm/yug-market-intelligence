"""Auth request/response schemas."""
from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field, field_validator


# ── Signup ────────────────────────────────────────────────────────────────────

class SignupBody(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    email: EmailStr
    phone_number: str | None = Field(default=None, min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name", "phone_number", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


# ── Login ─────────────────────────────────────────────────────────────────────

class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


# ── Forgot / reset password ───────────────────────────────────────────────────

class ForgotPasswordBody(BaseModel):
    email: EmailStr


class ResetPasswordBody(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=4, max_length=10)
    new_password: str = Field(min_length=8, max_length=128)


# ── Refresh / logout ──────────────────────────────────────────────────────────

class RefreshBody(BaseModel):
    refresh_token: str


class LogoutBody(BaseModel):
    refresh_token: str


# ── Response ──────────────────────────────────────────────────────────────────

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int   # seconds
