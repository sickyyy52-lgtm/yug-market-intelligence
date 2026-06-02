"""Top-level test conftest.

CP1: All tests run with DEV_FORCE_MARKET_OPEN=true so the new MarketClock
write-guard doesn't block legitimate test fixtures.  Tests that specifically
need to exercise non-live behaviour set MARKET_CLOCK_NOW (or unset the force
flag) inside the test itself.
"""
from __future__ import annotations

import os

# Force the MarketClock to report LIVE for the entire test session.
# Individual tests can override with `monkeypatch.setenv("MARKET_CLOCK_NOW", ...)`
# or `monkeypatch.delenv("DEV_FORCE_MARKET_OPEN")`.
os.environ.setdefault("DEV_FORCE_MARKET_OPEN", "true")
os.environ.setdefault("ENVIRONMENT", "development")
# Allow the stub fallback inside tests so the suite can exercise endpoint
# logic without a live Dhan feed.  Production keeps this OFF — no fake data.
os.environ.setdefault("ALLOW_STUB_FALLBACK", "true")
