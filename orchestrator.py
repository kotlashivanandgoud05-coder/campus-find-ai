"""Orchestrator: coordinates the four agents and owns all decision logic.

Flow for every new report::

    Intake -> save -> Matching (vs. every open counterpart report)
        score >= 0.70 -> Verification questions + Notification   ("verify")
        score >= 0.45 -> staff review queue + Notification         ("review")
        otherwise     -> no match stored
    owner answers  -> Verification scoring -> Notification (handover) | retry | lock
"""
from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any

import config
import db
import images
from agents import intake, matching, notification, verification
from utils import clean_text


# ---------------------------------------------------------------- submission
def submit_report(kind: str, description: str, location: str, event_time: datetime,
                  contact: str, image_jpeg: bytes | None = None,
                  hidden_details: str = "") -> dict[str, Any]:
    """Ingest a lost/found report and immediately look for matches."""
    attributes = intake.extract_attributes(description, image_jpeg)
    image_file = images.save_image(image_jpeg) if image_jpeg else None
    report_id = db.insert_report(
        kind, description, location, event_time.isoformat(timespec="seconds"), contact,
        image_file, attributes, hidden_details, secrets.token_urlsafe(16),
    )
    report = db.get_report(report_id)
    assert report is not None
    _match_new_report(report)
    return report


def _match_new_report(report: dict[str, Any]) -> None:
    other_kind = "found" if report["kind"] == "lost" else "lost"
    for other in db.open_reports(other_kind):
        lost, found = (report, other) if report["kind"] == "lost" else (other, report)
        result = matching.score_pair(lost, found)
        if result.score >= config.PREFILTER_THRESHOLD and lost["image_file"] and found["image_file"]:
            a, b = images.load_image(lost["image_file"]), images.load_image(found["image_file"])
            sim = intake.compare_images(a, b) if a and b else None
            if sim is not None:  # only spend a second pass when Gemini answered
                result = matching.score_pair(lost, found, sim)
        if result.decision == "ignore":
            continue
        verify = result.decision == "verify"
        questions = verification.generate_questions(found) if verify else []
        match_id = db.insert_match(
            lost["id"], found["id"], result.score, result.parts, result.reasoning,
            result.decision, "awaiting_verification" if verify else "pending_review", questions,
        )
        if match_id:
            notification.possible_match(match_id, result.score, lost, found, not verify)


# ---------------------------------------------------------------- verification
def submit_verification(match_id: int, answers: list[str]) -> dict[str, Any]:
    """Check the claimant's answers; verify, allow a retry, or lock the match."""
    match = db.get_match(match_id)
    if not match or match["status"] != "awaiting_verification":
        return {"verified": False, "status": match["status"] if match else "unknown",
                "message": "This match is not open for verification."}
    lost, found = db.get_report(match["lost_id"]), db.get_report(match["found_id"])
    assert lost and found
    answers = [clean_text(a, 400) for a in answers]
    score = verification.score_answers(found["hidden_details"], answers)

    if verification.passed(score):
        where = notification.verified(match_id, lost, found)
        db.update_match(match_id, status="verified", handover=where)
        db.set_report_status(lost["id"], "returned")
        db.set_report_status(found["id"], "returned")
        db.close_other_matches([lost["id"], found["id"]], match_id)
        return {"verified": True, "status": "verified", "handover": where,
                "contact": found["contact"], "message": "Ownership verified."}

    attempts = match["attempts"] + 1
    if attempts >= config.MAX_ATTEMPTS:
        db.update_match(match_id, attempts=attempts, status="locked")
        notification.locked(match_id, lost)
        return {"verified": False, "status": "locked", "attempts_left": 0,
                "message": "Too many failed attempts. Please visit the Campus Security Office."}
    db.update_match(match_id, attempts=attempts)
    return {"verified": False, "status": "awaiting_verification",
            "attempts_left": config.MAX_ATTEMPTS - attempts,
            "message": "Those answers did not match. Please add more specific details."}


def review_match(match_id: int, approve: bool) -> dict[str, Any] | None:
    """Human-in-the-loop decision for medium-confidence matches."""
    match = db.get_match(match_id)
    if not match or match["status"] != "pending_review":
        return None
    lost, found = db.get_report(match["lost_id"]), db.get_report(match["found_id"])
    assert lost and found
    if approve:
        db.update_match(match_id, status="awaiting_verification",
                        questions=verification.generate_questions(found))
        notification.review_approved(match_id, lost)
    else:
        db.update_match(match_id, status="rejected")
        notification.review_rejected(match_id, lost)
    return db.get_match(match_id)


# ---------------------------------------------------------------- views
def _public_item(report: dict[str, Any]) -> dict[str, Any]:
    """The part of a report the *other* party may see (no contact / hidden details)."""
    attrs = report["attributes"]
    return {
        "description": report["description"], "location": report["location"],
        "time": report["event_time"], "category": attrs.get("category", "other"),
        "color": attrs.get("color", ""), "brand": attrs.get("brand", ""),
        "image_url": f"/uploads/{report['image_file']}" if report["image_file"] else None,
    }


def own_view(report: dict[str, Any]) -> dict[str, Any]:
    return {"id": report["id"], "kind": report["kind"], "status": report["status"],
            "attributes": report["attributes"], **_public_item(report)}



def matches_view(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Matches for one report, sanitised for whoever holds that report's token."""
    is_lost = report["kind"] == "lost"
    out = []

    for m in db.matches_for_report(report["id"]):
        other = db.get_report(
            m["found_id"] if is_lost else m["lost_id"]
        )

        if not other:
            continue

        view = {
            "match_id": m["id"],
            "score": round(m["score"] * 100),
            "decision": m["decision"],
            "status": m["status"],
            "reasoning": m["reasoning"],
            "other": _public_item(other),
            "can_verify": (
                is_lost and m["status"] == "awaiting_verification"
            ),
            "questions": (
                m["questions"]
                if is_lost and m["status"] == "awaiting_verification"
                else []
            ),
            "attempts_left": max(
                config.MAX_ATTEMPTS - m["attempts"], 0
            ),
        }

        if m["status"] == "verified":
            view["handover"] = m["handover"]
            view["contact"] = other["contact"]

        out.append(view)

    return out



def review_queue() -> list[dict[str, Any]]:
    """Staff view of matches waiting for human review."""
    queue = []
    for m in db.matches_by_status("pending_review"):
        lost, found = db.get_report(m["lost_id"]), db.get_report(m["found_id"])
        assert lost and found
        queue.append({"match_id": m["id"], "score": round(m["score"] * 100),
                      "reasoning": m["reasoning"], "lost": _public_item(lost),
                      "found": _public_item(found)})
    return queue
