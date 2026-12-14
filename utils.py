"""Small text/time helpers shared by all agents."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import config

_STOP = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "at", "by", "with", "for", "from",
    "is", "was", "are", "it", "its", "my", "i", "me", "this", "that", "has", "have", "had",
    "near", "next", "found", "lost", "left", "got", "some", "very", "there", "their", "one",
    "small", "big", "item", "thing", "inside", "around", "behind", "front", "your", "you",
}
_LOC_STOP = {"the", "at", "in", "on", "of", "near", "next", "to", "and", "by", "outside"}
_SYNONYMS = {
    "gray": "grey", "cellphone": "phone", "smartphone": "phone", "mobile": "phone",
    "iphone": "phone", "earphone": "earbud", "headphone": "earbud", "airpod": "earbud",
    "backpack": "bag", "rucksack": "bag", "purse": "wallet", "macbook": "laptop",
    "notebook": "book", "textbook": "book", "lanyard": "id", "flask": "bottle",
}


def clean_text(value: str | None, max_len: int = config.MAX_TEXT_LEN) -> str:
    """Strip control characters, collapse whitespace and cap the length."""
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value or "")
    return re.sub(r"\s+", " ", value).strip()[:max_len]


def tokens(text: str, keep_short: bool = False) -> set[str]:
    """Normalised word set: lower-cased, stop-words removed, plurals/synonyms folded.

    ``keep_short`` keeps one-letter words (needed for places such as "Block A").
    """
    stop = _LOC_STOP if keep_short else _STOP
    out: set[str] = set()
    for word in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if word in stop or (len(word) < 2 and not keep_short):
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.add(_SYNONYMS.get(word, word))
    return out


def utcnow() -> datetime:
    """Naive UTC 'now' (all stored times are naive UTC)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_time(value: str) -> datetime:
    """Parse an ISO-8601 string into naive UTC; reject future / ancient values."""
    try:
        dt = datetime.fromisoformat((value or "").strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid date/time; use ISO 8601 (e.g. 2026-12-10T09:30).") from exc
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    now = utcnow()
    if dt > now + timedelta(minutes=15):
        raise ValueError("The time cannot be in the future.")
    if dt < now - timedelta(days=365):
        raise ValueError("The time is more than a year ago.")
    return dt
