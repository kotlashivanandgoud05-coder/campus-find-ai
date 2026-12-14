"""Thin, fail-safe wrapper around the Gemini API.

Every call returns ``None`` on any problem (no key, network, bad JSON) so the
rest of the system can fall back to deterministic heuristics and keep working.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import config

log = logging.getLogger(__name__)


def available() -> bool:
    """True when a Gemini API key is configured."""
    return config.gemini_key() is not None


def generate_json(prompt: str, images: list[bytes] | None = None) -> Any | None:
    """Ask Gemini for a JSON answer (optionally with JPEG images); None on failure."""
    key = config.gemini_key()
    if not key:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        parts: list[Any] = [prompt]
        for data in images or []:
            parts.append(types.Part.from_bytes(data=data, mime_type="image/jpeg"))
        resp = client.models.generate_content(
            model=config.gemini_model(),
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json", temperature=0.2
            ),
        )
        return json.loads(resp.text)
    except Exception as exc:  # noqa: BLE001 - never let the LLM break the workflow
        log.warning("Gemini call failed (%s); using fallback", type(exc).__name__)
        return None
