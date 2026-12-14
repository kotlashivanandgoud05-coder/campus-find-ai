"""Matching Agent: scores a lost report against a found report.

Score = weighted blend of text, image, time and location similarity.  Components
that are unavailable (e.g. no photos) are dropped and the weights re-normalised,
so a missing photo never penalises a pair.  The result carries a human-readable
explanation of *why* the pair scored as it did.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import config
from utils import tokens

_UNKNOWN = {"", "other", "unknown"}


@dataclass(frozen=True)
class MatchResult:
    score: float
    parts: dict[str, float | None]
    decision: str  # "verify" | "review" | "ignore"
    reasoning: str


def _dice(a: set[str], b: set[str]) -> float:
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def _attr_tokens(report: dict[str, Any]) -> set[str]:
    attrs = report.get("attributes", {})
    text = " ".join([report.get("description", "")] + [str(v) for v in attrs.values()])
    return tokens(text)


def text_score(lost: dict[str, Any], found: dict[str, Any]) -> float:
    """Description overlap blended with agreement on category/colour/brand."""
    overlap = _dice(_attr_tokens(lost), _attr_tokens(found))
    la, fa = lost.get("attributes", {}), found.get("attributes", {})
    checks = []
    for key in ("category", "color", "brand"):
        x, y = str(la.get(key, "")).lower(), str(fa.get(key, "")).lower()
        if x not in _UNKNOWN and y not in _UNKNOWN:
            checks.append(1.0 if x == y else 0.0)
    if not checks:
        return overlap
    return 0.5 * overlap + 0.5 * (sum(checks) / len(checks))


def _as_dt(value: datetime | str) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def time_score(lost_time: datetime | str, found_time: datetime | str) -> float:
    """1.0 when found right after the loss, decaying with a ~72h time constant.

    Items found more than 2h *before* they were lost cannot be the same item -> 0.
    """
    delta_h = (_as_dt(found_time) - _as_dt(lost_time)).total_seconds() / 3600
    if delta_h < -2:
        return 0.0
    return math.exp(-max(delta_h, 0.0) / 72)


def location_score(lost_loc: str, found_loc: str) -> float:
    """Token overlap of two place descriptions (subset => 0.9, identical => 1.0)."""
    a, b = tokens(lost_loc, keep_short=True), tokens(found_loc, keep_short=True)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a <= b or b <= a:
        return 0.9
    return _dice(a, b)


def decide(score: float) -> str:
    """Map a score to the workflow decision."""
    if score >= config.VERIFY_THRESHOLD:
        return "verify"
    if score >= config.REVIEW_THRESHOLD:
        return "review"
    return "ignore"


def _describe(name: str, value: float | None) -> str | None:
    if value is None:
        return None
    level = "strong" if value >= 0.7 else "moderate" if value >= 0.4 else "weak"
    return f"{name}: {level} ({round(value * 100)}%)"


def score_pair(lost: dict[str, Any], found: dict[str, Any],
               image_sim: float | None = None) -> MatchResult:
    """Score one (lost, found) pair and explain the result."""
    parts: dict[str, float | None] = {
        "text": text_score(lost, found),
        "image": image_sim,
        "time": time_score(lost["event_time"], found["event_time"]),
        "location": location_score(lost["location"], found["location"]),
    }
    used = {k: v for k, v in parts.items() if v is not None}
    total_w = sum(config.WEIGHTS[k] for k in used)
    score = sum(config.WEIGHTS[k] * v for k, v in used.items()) / total_w

    notes = [n for n in (_describe(k.capitalize(), v) for k, v in parts.items()) if n]
    lc = str(lost.get("attributes", {}).get("category", "")).lower()
    fc = str(found.get("attributes", {}).get("category", "")).lower()
    if lc not in _UNKNOWN and fc not in _UNKNOWN and lc != fc:
        score *= 0.5
        notes.append(f"Penalty: categories differ ({lc} vs {fc})")
    if parts["time"] == 0.0:
        score *= 0.3
        notes.append("Penalty: found before it was reported lost")
    if image_sim is None:
        notes.append("Image: not compared (no photo pair / AI unavailable)")

    score = round(max(0.0, min(1.0, score)), 4)
    return MatchResult(score, parts, decide(score), "; ".join(notes))
