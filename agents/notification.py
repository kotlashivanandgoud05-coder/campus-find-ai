"""Notification Agent: tells owners, finders and staff what happens next.

Delivery is simulated: messages are logged and stored so the UI can show them
(and a real email/SMS/push gateway can be plugged into ``_send``).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

import config
import db
from utils import utcnow

log = logging.getLogger(__name__)


def handover_slot(now: datetime | None = None) -> datetime:
    """Next working day (Mon-Sat) at 10:00."""
    now = now or utcnow()
    slot = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    while slot.weekday() == 6:  # skip Sunday
        slot += timedelta(days=1)
    return slot


def handover_text(slot: datetime | None = None) -> str:
    slot = slot or handover_slot()
    return f"{config.HANDOVER_POINT} on {slot:%A, %d %b %Y} at {slot:%H:%M}"


def _label(report: dict[str, Any]) -> str:
    return str(report.get("attributes", {}).get("category") or "item").replace("_", " ")


def _send(report_id: int | None, match_id: int, message: str) -> None:
    log.info("notify report=%s match=%s: %s", report_id, match_id, message)
    db.add_notification(report_id, match_id, message)


def possible_match(match_id: int, score: float, lost: dict, found: dict, needs_review: bool) -> None:
    """Announce a new candidate match."""
    pct = round(score * 100)
    if needs_review:
        _send(lost["id"], match_id,
              f"A possible match ({pct}%) for your lost {_label(lost)} is being checked by campus staff.")
        _send(None, match_id, f"Match #{match_id} ({pct}%) needs staff review.")
    else:
        _send(lost["id"], match_id,
              f"Good news: a possible match ({pct}%) for your lost {_label(lost)} was found. "
              "Answer the ownership questions to claim it.")
    _send(found["id"], match_id,
          f"A possible owner for the {_label(found)} you found has been identified; "
          "we are verifying ownership.")


def review_approved(match_id: int, lost: dict) -> None:
    _send(lost["id"], match_id,
          f"Staff approved a possible match for your lost {_label(lost)}. "
          "Answer the ownership questions to claim it.")


def review_rejected(match_id: int, lost: dict) -> None:
    _send(lost["id"], match_id, "Staff reviewed a possible match and it was not a fit. We keep searching.")


def verified(match_id: int, lost: dict, found: dict) -> str:
    """Notify both parties of a verified match and propose a handover."""
    where = handover_text()
    _send(lost["id"], match_id,
          f"Ownership verified! Collect your {_label(lost)} at {where}. "
          f"Finder contact: {found['contact']}.")
    _send(found["id"], match_id,
          f"The owner of the {_label(found)} you found has been verified. Please hand it over at "
          f"{where}. Owner contact: {lost['contact']}.")
    return where


def locked(match_id: int, lost: dict) -> None:
    _send(lost["id"], match_id,
          "Too many failed verification attempts. Please visit the Campus Security Office "
          "with proof of ownership.")
    _send(None, match_id, f"Match #{match_id} locked after failed verification; manual check needed.")
