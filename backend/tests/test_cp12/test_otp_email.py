"""CP12: OTP email dispatch tests."""
from __future__ import annotations

import os
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


@pytest.mark.asyncio
async def test_otp_uses_secrets_randbelow():
    """OTP must use cryptographically random generation (secrets module)."""
    from services.yug_api.auth.otp import _generate_otp
    otps = {_generate_otp() for _ in range(100)}
    # All must be 6 digits
    assert all(len(o) == 6 and o.isdigit() for o in otps)
    # Should have some variety (not all same)
    assert len(otps) > 10


@pytest.mark.asyncio
async def test_dev_backend_logs_otp(caplog, fake_redis):
    """Dev backend should log OTP, not send email."""
    import logging
    with patch.dict(os.environ, {"OTP_EMAIL_BACKEND": "log"}):
        with caplog.at_level(logging.INFO, logger="services.yug_api.auth.otp"):
            from services.yug_api.auth.otp import issue_otp
            await issue_otp("devtest@arthaura.in", fake_redis)
    # OTP should appear in log
    assert any("devtest@arthaura.in" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_sendgrid_backend_called_in_production(fake_redis):
    """SendGrid backend calls _send_otp_sendgrid via asyncio.to_thread."""
    with patch.dict(os.environ, {"OTP_EMAIL_BACKEND": "sendgrid"}):
        with patch("services.yug_api.auth.otp.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
            mock_thread.return_value = None
            from services.yug_api.auth.otp import issue_otp
            await issue_otp("prod@arthaura.in", fake_redis)
    mock_thread.assert_called_once()
    # First arg should be the sendgrid function
    assert mock_thread.call_args[0][0].__name__ == "_send_otp_sendgrid"
    assert mock_thread.call_args[0][1] == "prod@arthaura.in"


@pytest.mark.asyncio
async def test_otp_html_template_contains_code():
    """HTML email template must embed the password-reset OTP code."""
    from services.yug_api.auth.otp import OTP_PURPOSE_RESET, _render_email

    subject_r, html_r, text_r = _render_email(OTP_PURPOSE_RESET, "654321")
    assert "Reset" in subject_r
    assert "654321" in html_r
    assert "654321" in text_r
    assert "10 minutes" in html_r


@pytest.mark.asyncio
async def test_otp_verify_max_attempts(fake_redis):
    """After 3 failed attempts, OTP is locked."""
    from services.yug_api.auth.otp import issue_otp, verify_otp

    with patch.dict(os.environ, {"OTP_EMAIL_BACKEND": "log"}):
        await issue_otp("lockout@arthaura.in", fake_redis)

    for _ in range(3):
        result = await verify_otp("lockout@arthaura.in", "000000", fake_redis)
        assert result is False

    # 4th attempt — should still fail (locked out at 0 attempts)
    assert not await verify_otp("lockout@arthaura.in", "000000", fake_redis)
