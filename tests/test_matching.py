"""Tests for the Matching Agent's scoring and decision logic."""
from datetime import datetime, timedelta

import config
from agents import matching

T0 = datetime(2026, 12, 10, 9, 0)


def report(desc, loc, when=T0, **attrs):
    return {"description": desc, "location": loc, "event_time": when.isoformat(),
            "attributes": attrs}


def test_time_score_decays_and_rejects_impossible_order():
    assert matching.time_score(T0, T0 + timedelta(hours=1)) > 0.95
    assert matching.time_score(T0, T0 + timedelta(days=3)) < matching.time_score(T0, T0 + timedelta(days=1))
    assert matching.time_score(T0, T0 - timedelta(hours=1)) == 1.0  # clock-skew grace
    assert matching.time_score(T0, T0 - timedelta(hours=5)) == 0.0  # found before it was lost


def test_location_score_variants():
    assert matching.location_score("Central Library", "central library") == 1.0
    assert matching.location_score("Library", "Central Library") == 0.9
    assert matching.location_score("Block A canteen", "Block B canteen") < 0.9
    assert matching.location_score("Gym", "Chemistry Lab") == 0.0
    assert matching.location_score("", "Gym") == 0.0


def test_text_score_uses_attributes_and_description():
    lost = report("Black iPhone with cracked screen", "x", category="phone", color="black")
    same = report("black phone, cracked screen", "x", category="phone", color="black")
    other = report("blue leather wallet", "x", category="wallet", color="blue")
    assert matching.text_score(lost, same) > 0.8
    assert matching.text_score(lost, other) < 0.2


def test_strong_pair_goes_to_verification():
    lost = report("Black iPhone with cracked screen", "Library", category="phone", color="black")
    found = report("Black phone cracked screen", "Central Library", T0 + timedelta(hours=3),
                   category="phone", color="black")
    res = matching.score_pair(lost, found)
    assert res.decision == "verify" and res.score >= config.VERIFY_THRESHOLD
    assert "Text: strong" in res.reasoning


def test_different_items_are_ignored():
    lost = report("Black iPhone", "Library", category="phone", color="black")
    found = report("Blue wallet", "Gym", T0 + timedelta(hours=1), category="wallet", color="blue")
    res = matching.score_pair(lost, found)
    assert res.decision == "ignore" and "categories differ" in res.reasoning


def test_category_conflict_lowers_score():
    base = report("grey bag near library", "Library", category="bag", color="grey")
    same = report("grey bag near library", "Library", T0 + timedelta(hours=1), category="bag", color="grey")
    diff = report("grey bag near library", "Library", T0 + timedelta(hours=1), category="book", color="grey")
    assert matching.score_pair(base, diff).score < matching.score_pair(base, same).score


def test_found_before_lost_is_heavily_penalised():
    lost = report("black phone", "Library", category="phone", color="black")
    found = report("black phone", "Library", T0 - timedelta(days=2), category="phone", color="black")
    res = matching.score_pair(lost, found)
    assert res.decision == "ignore" and "before" in res.reasoning


def test_image_similarity_changes_score_and_missing_image_is_neutral():
    lost = report("black phone", "Library", category="phone", color="black")
    found = report("black phone", "Library", T0 + timedelta(hours=1), category="phone", color="black")
    no_img = matching.score_pair(lost, found)
    assert no_img.parts["image"] is None and 0 < no_img.score <= 1
    assert matching.score_pair(lost, found, 0.0).score < no_img.score < matching.score_pair(lost, found, 1.0).score + 1e-9


def test_decide_thresholds():
    assert matching.decide(0.9) == "verify"
    assert matching.decide(0.5) == "review"
    assert matching.decide(0.1) == "ignore"
    assert matching.decide(config.VERIFY_THRESHOLD) == "verify"
