"""Tests for the Verification and Notification agents."""
from datetime import datetime

from agents import notification, verification

HIDDEN = "wallpaper is a cat photo; NASA sticker on the back; cracked top-left corner"


def test_hidden_items_split_on_semicolons_and_commas():
    assert len(verification.hidden_items(HIDDEN)) == 3
    assert verification.hidden_items("red case, dent on side") == ["red case", "dent on side"]
    assert verification.hidden_items("") == []


def test_score_answers_full_partial_and_wrong():
    assert verification.score_answers(HIDDEN, ["A cat picture as wallpaper", "NASA sticker", "cracked corner top-left"]) == 1.0
    partial = verification.score_answers(HIDDEN, ["My wallpaper is a cat photo", "a NASA sticker"])
    assert 0.6 < partial < 1.0 and verification.passed(partial)
    assert not verification.passed(verification.score_answers(HIDDEN, ["a dog wallpaper", "no stickers"]))


def test_score_answers_edge_cases():
    assert verification.score_answers(HIDDEN, []) == 0.0
    assert verification.score_answers(HIDDEN, ["", "   "]) == 0.0
    assert verification.score_answers("", ["anything"]) == 0.0


def test_fallback_questions_do_not_leak_and_cover_category():
    found = {"hidden_details": HIDDEN, "description": "phone", "attributes": {"category": "phone"}}
    qs = verification.generate_questions(found)
    assert len(qs) == 3 and "wallpaper" in qs[0].lower()
    assert not any(verification._leaks(q, verification.hidden_items(HIDDEN)) for q in qs)


def test_llm_questions_that_leak_answers_are_dropped(monkeypatch):
    leaky = {"questions": ["Is there a NASA sticker on the back?", "Is the wallpaper a cat photo?",
                           "Describe the case."]}
    monkeypatch.setattr(verification.llm, "generate_json", lambda *a, **k: leaky)
    found = {"hidden_details": HIDDEN, "description": "phone", "attributes": {"category": "phone"}}
    qs = verification.generate_questions(found)
    assert "Is there a NASA sticker on the back?" not in qs
    assert len(qs) == 3  # fell back to the safe set


def test_llm_good_questions_are_used(monkeypatch):
    good = {"questions": ["What image do you see when you wake it?", "What is stuck on its rear?",
                          "Is any part of the body damaged?"]}
    monkeypatch.setattr(verification.llm, "generate_json", lambda *a, **k: good)
    found = {"hidden_details": HIDDEN, "description": "phone", "attributes": {"category": "phone"}}
    assert verification.generate_questions(found) == good["questions"]


def test_handover_slot_is_future_working_day_at_ten():
    saturday = datetime(2026, 12, 12, 15, 30)  # next day is Sunday -> skip to Monday
    slot = notification.handover_slot(saturday)
    assert slot.weekday() != 6 and slot > saturday and (slot.hour, slot.minute) == (10, 0)
    assert slot == datetime(2026, 12, 14, 10, 0)
    assert "Security Office" in notification.handover_text(slot)
