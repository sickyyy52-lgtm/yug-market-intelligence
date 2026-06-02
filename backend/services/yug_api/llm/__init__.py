"""LLM layer — Gemini-only, narrative-only, last-resort.

Per locked design:
  · ONLY Google Gemini
  · ONLY narrative content (never numbers, never decisions)
  · ONLY background generation (never per-user request)
  · Outputs ALWAYS validated against JSON schema
  · Numeric provenance: prompts forbid Gemini from outputting numbers,
    so there is nothing to fabricate

Public:
  generate_structured(prompt, schema, model="...") → dict | None
  is_configured() → True if GEMINI_API_KEY is set
"""
from .gemini_client import generate_structured, is_configured

__all__ = ["generate_structured", "is_configured"]
