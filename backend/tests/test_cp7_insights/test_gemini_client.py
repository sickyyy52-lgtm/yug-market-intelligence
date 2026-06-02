"""Gemini client unit tests — all network calls mocked."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from services.yug_api.llm import gemini_client


def test_is_configured_false_when_unset(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert gemini_client.is_configured() is False


def test_is_configured_true_when_set(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    assert gemini_client.is_configured() is True


@pytest.mark.asyncio
async def test_generate_returns_none_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    out = await gemini_client.generate_structured("hi", {"type": "OBJECT"})
    assert out is None


@pytest.mark.asyncio
async def test_generate_parses_valid_response(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    fake_response = AsyncMock()
    fake_response.raise_for_status = AsyncMock()
    fake_response.json = lambda: {
        "candidates": [{"content": {"parts": [
            {"text": json.dumps({"headline": "Calm day"})}
        ]}}]
    }
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(return_value=fake_response)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=None)

    with patch.object(gemini_client.httpx, "AsyncClient", return_value=fake_client):
        out = await gemini_client.generate_structured("p", {"type": "OBJECT"})
    assert out == {"headline": "Calm day"}


@pytest.mark.asyncio
async def test_generate_returns_none_on_http_failure(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(side_effect=RuntimeError("network down"))
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=None)

    with patch.object(gemini_client.httpx, "AsyncClient", return_value=fake_client):
        out = await gemini_client.generate_structured("p", {"type": "OBJECT"})
    assert out is None


@pytest.mark.asyncio
async def test_generate_returns_none_on_bad_shape(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    fake_response = AsyncMock()
    fake_response.raise_for_status = AsyncMock()
    fake_response.json = lambda: {"no_candidates_field": True}
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(return_value=fake_response)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=None)

    with patch.object(gemini_client.httpx, "AsyncClient", return_value=fake_client):
        out = await gemini_client.generate_structured("p", {"type": "OBJECT"})
    assert out is None


@pytest.mark.asyncio
async def test_generate_returns_none_on_bad_json(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    fake_response = AsyncMock()
    fake_response.raise_for_status = AsyncMock()
    fake_response.json = lambda: {
        "candidates": [{"content": {"parts": [{"text": "not json {{{"}]}}]
    }
    fake_client = AsyncMock()
    fake_client.post = AsyncMock(return_value=fake_response)
    fake_client.__aenter__ = AsyncMock(return_value=fake_client)
    fake_client.__aexit__ = AsyncMock(return_value=None)

    with patch.object(gemini_client.httpx, "AsyncClient", return_value=fake_client):
        out = await gemini_client.generate_structured("p", {"type": "OBJECT"})
    assert out is None
