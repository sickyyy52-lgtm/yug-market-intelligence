"""
DhanRESTClient — historical data, instrument master, option chain snapshots.
Used by Checkpoint 03 historical ingestion and cold-start chain init.
"""
from __future__ import annotations

import logging
import os
from datetime import date
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DHAN_REST_BASE = "https://api.dhan.co/v2"


class DhanRESTClient:
    def __init__(self) -> None:
        self._client_id = os.environ["DHAN_CLIENT_ID"]
        self._access_token = os.environ["DHAN_ACCESS_TOKEN"]
        self._http: httpx.AsyncClient | None = None

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "access-token": self._access_token,
            "client-id": self._client_id,
            "Content-Type": "application/json",
        }

    async def __aenter__(self) -> "DhanRESTClient":
        self._http = httpx.AsyncClient(
            base_url=DHAN_REST_BASE,
            headers=self._headers,
            timeout=30.0,
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._http:
            await self._http.aclose()

    async def get_market_quote(self, securities: list[dict]) -> dict:
        """Fetch live market quotes for given securities."""
        resp = await self._http.post("/marketfeed/quote", json={"securities": securities})
        resp.raise_for_status()
        return resp.json()

    async def get_option_chain(self, underlying: str, expiry: date) -> dict:
        """Full option chain snapshot for an underlying at a given expiry."""
        resp = await self._http.post(
            "/optionchain",
            json={
                "UnderlyingScrip": self._underlying_to_scrip(underlying),
                "UnderlyingSeg": self._underlying_to_seg(underlying),
                "Expiry": expiry.strftime("%Y-%m-%d"),
            },
        )
        resp.raise_for_status()
        return resp.json()

    async def get_historical_data(
        self,
        security_id: str,
        exchange_segment: str,
        instrument_type: str,
        from_date: date,
        to_date: date,
        expiry_date: date | None = None,
        strike_price: float | None = None,
        option_type: str | None = None,
    ) -> list[dict]:
        """Per-minute OHLCV candles. Pagination handled internally."""
        payload: dict[str, Any] = {
            "securityId": security_id,
            "exchangeSegment": exchange_segment,
            "instrument": instrument_type,
            "fromDate": from_date.strftime("%Y-%m-%d"),
            "toDate": to_date.strftime("%Y-%m-%d"),
        }
        if expiry_date:
            payload["expiryCode"] = 0  # 0 = current expiry
        if strike_price:
            payload["strikePrice"] = strike_price
        if option_type:
            payload["optionType"] = option_type  # CE | PE

        resp = await self._http.post("/charts/historical", json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data.get("data", [])

    async def get_expiry_list(self, underlying: str) -> list[str]:
        """List of available expiry dates for an underlying."""
        resp = await self._http.post(
            "/optionchain/expirylist",
            json={
                "UnderlyingScrip": self._underlying_to_scrip(underlying),
                "UnderlyingSeg": self._underlying_to_seg(underlying),
            },
        )
        resp.raise_for_status()
        return resp.json().get("data", [])

    @staticmethod
    def _underlying_to_scrip(underlying: str) -> int:
        return {"NIFTY": 13, "BANKNIFTY": 25, "SENSEX": 1}.get(underlying, 13)

    @staticmethod
    def _underlying_to_seg(underlying: str) -> str:
        return "BSE_EQ" if underlying == "SENSEX" else "NSE_EQ"
