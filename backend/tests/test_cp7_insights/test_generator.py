"""Generator + cache + validation tests."""
from __future__ import annotations

from unittest.mock import patch, AsyncMock

import pytest

from services.yug_api.insights import generator


# ── Validation: provenance rule (no numbers allowed) ─────────────────────────

def test_validation_rejects_none():
    assert generator._passes_validation(None) is False


def test_validation_rejects_missing_fields():
    bad = {"headline": "x"}  # missing what_today / what_to_watch / concept
    assert generator._passes_validation(bad) is False


def test_validation_rejects_numbers_in_headline():
    bad = {
        "headline": "Nifty closed at 24,890 today",
        "what_today": ["a", "b"],
        "what_to_watch": ["a", "b"],
        "concept": {"title": "t", "body": "b"},
    }
    assert generator._passes_validation(bad) is False


def test_validation_rejects_numbers_in_bullets():
    bad = {
        "headline": "Calm character",
        "what_today": ["Volatility is calm", "Spot moved 0.36% today"],
        "what_to_watch": ["a", "b"],
        "concept": {"title": "t", "body": "b"},
    }
    assert generator._passes_validation(bad) is False


def test_validation_rejects_numbers_in_concept_body():
    bad = {
        "headline": "Calm",
        "what_today": ["a", "b"],
        "what_to_watch": ["a", "b"],
        "concept": {"title": "Title", "body": "OI piled up at the 25000 strike"},
    }
    assert generator._passes_validation(bad) is False


def test_validation_allows_year():
    """Years are not data claims."""
    ok = {
        "headline": "Calm character",
        "what_today": ["The 2020 lesson holds: patience wins", "Stay disciplined"],
        "what_to_watch": ["Tomorrow's open", "Cross-market alignment"],
        "concept": {"title": "Patience", "body": "Wait for confirmation."},
    }
    assert generator._passes_validation(ok) is True


def test_validation_accepts_clean_narrative():
    ok = {
        "headline": "Nifty is leaning up with calm undertone",
        "what_today": [
            "The market is balanced with calm volatility.",
            "Options pricing reflects average expectations.",
        ],
        "what_to_watch": [
            "Watch the first half-hour tomorrow for tone.",
            "A clean break of the range matters more than the level.",
        ],
        "concept": {
            "title": "Why character beats prediction",
            "body": "Today's character is calm; treat it as such.",
        },
    }
    assert generator._passes_validation(ok) is True


# ── Static fallback ──────────────────────────────────────────────────────────

def test_static_fallback_always_passes_validation():
    fb = generator._static_fallback("NIFTY_INDEX", state="BULLISH", vol="Calm")
    assert generator._passes_validation(fb) is True
    assert fb["source"] == "static_fallback"


def test_static_fallback_has_required_shape():
    fb = generator._static_fallback("BANKNIFTY_INDEX")
    assert "headline" in fb
    assert len(fb["what_today"]) >= 2
    assert len(fb["what_to_watch"]) >= 2
    assert "title" in fb["concept"] and "body" in fb["concept"]


# ── Generator end-to-end (mocked Gemini) ─────────────────────────────────────

@pytest.mark.asyncio
async def test_generate_for_today_uses_static_when_gemini_unconfigured(
    fake_redis, umsv_store, monkeypatch
):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    summary = await generator.generate_for_today(fake_redis, umsv_store)
    assert set(summary.keys()) == {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}
    assert all(v == "static_fallback" for v in summary.values())


@pytest.mark.asyncio
async def test_generate_for_today_uses_gemini_when_configured(
    fake_redis, umsv_store, monkeypatch
):
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    clean = {
        "headline": "Nifty is leaning up with calm undertone",
        "what_today": ["Calm character today", "Options pricing balanced"],
        "what_to_watch": ["Tomorrow's open tone", "Cross-market alignment"],
        "concept": {"title": "Patience", "body": "Wait for confirmation."},
    }
    with patch("services.yug_api.insights.generator.generate_structured",
               new=AsyncMock(return_value=clean)):
        summary = await generator.generate_for_today(fake_redis, umsv_store)
    assert all(v == "gemini_locked" for v in summary.values())


@pytest.mark.asyncio
async def test_generate_falls_back_when_gemini_returns_numbers(
    fake_redis, umsv_store, monkeypatch
):
    """If Gemini sneaks a number in, validation rejects → static fallback."""
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    dirty = {
        "headline": "Nifty hit 24,890 today",   # contains a number → rejected
        "what_today": ["a", "b"],
        "what_to_watch": ["a", "b"],
        "concept": {"title": "t", "body": "b"},
    }
    with patch("services.yug_api.insights.generator.generate_structured",
               new=AsyncMock(return_value=dirty)):
        summary = await generator.generate_for_today(fake_redis, umsv_store)
    assert all(v == "static_fallback" for v in summary.values())


# ── Cache: anti-fluctuation guarantee ────────────────────────────────────────

@pytest.mark.asyncio
async def test_read_insights_returns_what_was_stored(fake_redis):
    from services.yug_api.insights import store_insights, read_insights
    payload = {
        "headline": "x", "what_today": ["a"], "what_to_watch": ["b"],
        "concept": {"title": "t", "body": "b"}, "source": "gemini_locked",
    }
    await store_insights(fake_redis, "NIFTY_INDEX", payload)
    got = await read_insights(fake_redis, "NIFTY_INDEX")
    assert got["headline"] == "x"
    assert got["source"] == "gemini_locked"
    assert got["day_iso"]  # stamped


@pytest.mark.asyncio
async def test_read_insights_returns_none_when_absent(fake_redis):
    from services.yug_api.insights import read_insights
    assert await read_insights(fake_redis, "NIFTY_INDEX") is None


@pytest.mark.asyncio
async def test_anti_fluctuation_same_day_overwrites_same_key(fake_redis):
    """Multiple generations on the same day go to the same Redis key."""
    from services.yug_api.insights import store_insights, read_insights
    await store_insights(fake_redis, "NIFTY_INDEX",
                         {"headline": "v1", "what_today": [], "what_to_watch": [],
                          "concept": {"title": "", "body": ""}, "source": "gemini_locked"})
    await store_insights(fake_redis, "NIFTY_INDEX",
                         {"headline": "v2", "what_today": [], "what_to_watch": [],
                          "concept": {"title": "", "body": ""}, "source": "gemini_locked"})
    # Same day → same key → second wins
    assert (await read_insights(fake_redis, "NIFTY_INDEX"))["headline"] == "v2"


@pytest.mark.asyncio
async def test_read_all_today_returns_dict_per_market(fake_redis):
    from services.yug_api.insights import read_all_today
    all_today = await read_all_today(fake_redis)
    assert set(all_today.keys()) == {"NIFTY_INDEX", "BANKNIFTY_INDEX", "SENSEX_INDEX"}
    assert all(v is None for v in all_today.values())  # nothing stored
