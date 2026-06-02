"""User schemas."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, field_validator


class UserProfile(BaseModel):
    user_id: str
    email: EmailStr
    full_name: str = ""
    phone_number: str | None = None
    tier: Literal["beta", "free", "pro", "institutional"] = "beta"
    scope: list[str]
    preferences: "UserPreferences"
    created_at: str
    last_login: str
    is_admin: bool = False


class UserPreferences(BaseModel):
    default_market: str = "NIFTY_INDEX"
    notifications_enabled: bool = True
    notification_time: str = "08:30"   # IST, HH:MM


class UserPreferencesUpdate(BaseModel):
    default_market: str | None = None
    notifications_enabled: bool | None = None
    notification_time: str | None = None


class UserProfileUpdate(BaseModel):
    full_name: str | None = None
    email: EmailStr | None = None
    phone_number: str | None = None

    @field_validator("full_name", "phone_number", mode="before")
    @classmethod
    def _normalise_optional_text(cls, value: object) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text
