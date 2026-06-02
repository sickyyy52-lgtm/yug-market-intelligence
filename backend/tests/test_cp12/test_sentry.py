"""CP12: Sentry integration tests."""
from __future__ import annotations

import os
import pytest
from unittest.mock import patch, MagicMock


def test_sentry_noop_without_dsn():
    """init_sentry() must not crash and must not call sentry_sdk.init when DSN is absent."""
    with patch.dict(os.environ, {"SENTRY_DSN": ""}):
        # Patch sentry_sdk at the import level to detect if it gets called
        mock_sdk = MagicMock()
        with patch.dict("sys.modules", {"sentry_sdk": mock_sdk}):
            import importlib
            import services.yug_api.integrations.sentry as mod
            importlib.reload(mod)
            mod.init_sentry()
        # sentry_sdk.init must NOT have been called
        mock_sdk.init.assert_not_called()


def test_sentry_before_send_strips_auth_header():
    """_before_send must redact Authorization header."""
    from services.yug_api.integrations.sentry import _before_send

    event = {
        "request": {
            "headers": {
                "Authorization": "Bearer secret-token",
                "Content-Type": "application/json",
            }
        }
    }
    result = _before_send(event, {})
    assert result is not None
    assert result["request"]["headers"]["Authorization"] == "[Filtered]"
    assert result["request"]["headers"]["Content-Type"] == "application/json"


def test_sentry_before_send_strips_otp_from_body():
    """_before_send must redact OTP value from request body."""
    from services.yug_api.integrations.sentry import _before_send

    event = {
        "request": {
            "headers": {},
            "data": '{"email": "user@x.com", "otp": "123456"}',
        }
    }
    result = _before_send(event, {})
    assert "123456" not in result["request"]["data"]
    assert "[Filtered]" in result["request"]["data"]


def test_sentry_before_send_passes_non_sensitive_event():
    """_before_send must pass through non-sensitive events unmodified."""
    from services.yug_api.integrations.sentry import _before_send

    event = {
        "request": {
            "headers": {"Content-Type": "application/json"},
            "data": '{"market_id": "NIFTY_INDEX"}',
        },
        "exception": {"type": "ValueError"},
    }
    result = _before_send(event, {})
    assert result["exception"]["type"] == "ValueError"
    assert result["request"]["data"] == '{"market_id": "NIFTY_INDEX"}'
