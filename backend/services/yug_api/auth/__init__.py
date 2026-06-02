"""Auth layer — JWT/RS256, password-reset OTP, Google OAuth, refresh rotation."""
from .dependencies import get_current_user, optional_current_user
from .jwt import create_access_token, verify_access_token, JWTClaims
from .refresh import create_refresh_token, rotate_refresh_token, revoke_refresh_token

__all__ = [
    "get_current_user",
    "optional_current_user",
    "create_access_token",
    "verify_access_token",
    "JWTClaims",
    "create_refresh_token",
    "rotate_refresh_token",
    "revoke_refresh_token",
]
