"""Minimal Gemini REST client — no SDK dependency, no streaming, no chat.

Designed for one job: generate structured JSON insights, validated against
a schema.  Uses Google AI Studio's free tier (1500 RPM, 1M tokens/day).

We deliberately use raw httpx instead of google-generativeai to:
  · Avoid pulling a ~50 MB dep tree onto Render
  · Keep the surface area small (one function, one HTTP call)
  · Make it trivial to test (mock httpx)

Get a key at: https://aistudio.google.com/apikey
Set as env var: GEMINI_API_KEY=<key>
"""
from __future__ import annotations

import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)

_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
_DEFAULT_MODEL = "gemini-2.0-flash-lite"   # 30 RPM free tier — best for our 3-calls-a-day pattern
_TIMEOUT = 15.0


def is_configured() -> bool:
    return bool(os.getenv("GEMINI_API_KEY"))


async def generate_structured(
    prompt: str,
    schema: dict[str, Any],
    *,
    model: str = _DEFAULT_MODEL,
    temperature: float = 0.6,
) -> dict[str, Any] | None:
    """Generate JSON matching `schema`.  Returns dict on success, None on any failure.

    Fail-soft contract: never raises.  Caller falls back to static content when
    None is returned.

    `schema` follows Gemini's responseSchema spec (subset of OpenAPI 3.0):
      {"type": "OBJECT",
       "properties": {"headline": {"type": "STRING"}, ...},
       "required": ["headline"]}
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        log.debug("gemini: GEMINI_API_KEY unset — skipping")
        return None

    url = f"{_GEMINI_BASE}/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature":          temperature,
            "responseMimeType":     "application/json",
            "responseSchema":       schema,
            "maxOutputTokens":      800,
        },
        "safetySettings": [
            {"category": "HARM_CATEGORY_HARASSMENT",       "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_HATE_SPEECH",      "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT","threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT","threshold": "BLOCK_NONE"},
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as http:
            resp = await http.post(url, params={"key": api_key}, json=body)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status == 429:
            log.info("gemini: rate-limited — using static fallback (will retry tomorrow)")
        elif status in (401, 403):
            log.warning("gemini: auth failed — check GEMINI_API_KEY")
        else:
            log.warning("gemini: HTTP %s — %s", status, exc.response.text[:160])
        return None
    except Exception as exc:
        log.warning("gemini: request failed — %s", exc)
        return None

    # Extract the JSON text from candidates[0].content.parts[0].text
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        log.warning("gemini: unexpected response shape — %s", str(data)[:300])
        return None

    # The text is already JSON (responseMimeType=application/json)
    import json
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        log.warning("gemini: response not valid JSON — %s", text[:200])
        return None

    if not isinstance(parsed, dict):
        log.warning("gemini: response is not an object — %s", type(parsed).__name__)
        return None

    return parsed
