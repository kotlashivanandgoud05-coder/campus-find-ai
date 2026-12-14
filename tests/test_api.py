"""End-to-end API tests through the orchestrator and all four agents."""
from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import make_image


def iso(hours_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


LOST = {"description": "Black iPhone with a cracked screen", "location": "Library",
        "time": iso(5), "contact": "asha@campus.edu"}
FOUND = {"description": "Black phone with cracked screen", "location": "Central Library",
         "time": iso(3), "contact": "ravi@campus.edu",
         "hidden_details": "wallpaper is a cat photo; NASA sticker on the back"}
GOOD = ["The wallpaper is a photo of my cat", "There is a NASA sticker on the back"]


def lost(client, **kw):
    return client.post("/lost", data={**LOST, **kw})


def found(client, **kw):
    return client.post("/found", data={**FOUND, **kw})


def hdr(r):
    return {"X-Report-Token": r.json()["token"]}


def test_health_and_static_ui(client):
    assert client.get("/health").json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200 and 'lang="en"' in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"


def test_full_happy_path_verify_and_handover(client):
    owner = lost(client)
    assert owner.status_code == 201 and owner.json()["matches"] == []
    finder = found(client)
    assert finder.status_code == 201
    # the finder's own report immediately shows the match, with no hidden details leaked
    fm = finder.json()["matches"][0]
    assert fm["status"] == "awaiting_verification" and fm["questions"] == []

    om = client.get(f"/reports/{owner.json()['id']}/matches", headers=hdr(owner)).json()["matches"][0]
    assert om["can_verify"] and len(om["questions"]) == 3 and "contact" not in om
    assert "nasa" not in str(om).lower() and "hidden" not in str(om).lower()

    ok = client.post(f"/matches/{om['match_id']}/verify", json={"answers": GOOD}, headers=hdr(owner)).json()
    assert ok["verified"] and "Security Office" in ok["handover"] and ok["contact"] == "ravi@campus.edu"

    after = client.get(f"/reports/{owner.json()['id']}/matches", headers=hdr(owner)).json()
    assert after["report"]["status"] == "returned" and after["matches"][0]["status"] == "verified"
    notes = client.get(f"/reports/{finder.json()['id']}/notifications", headers=hdr(finder)).json()["notifications"]
    assert any("verified" in n["message"] for n in notes)


def test_wrong_answers_then_lockout_does_not_reveal_details(client):
    owner, _ = lost(client), found(client)
    mid = client.get(f"/reports/{owner.json()['id']}/matches", headers=hdr(owner)).json()["matches"][0]["match_id"]
    for left in (2, 1):
        r = client.post(f"/matches/{mid}/verify", json={"answers": ["a dog", "nothing"]}, headers=hdr(owner)).json()
        assert not r["verified"] and r["attempts_left"] == left and "wallpaper" not in str(r).lower() and "nasa" not in str(r).lower()
    last = client.post(f"/matches/{mid}/verify", json={"answers": ["no idea"]}, headers=hdr(owner)).json()
    assert last["status"] == "locked"
    again = client.post(f"/matches/{mid}/verify", json={"answers": GOOD}, headers=hdr(owner)).json()
    assert not again["verified"]  # even correct answers are refused once locked


def test_unrelated_reports_do_not_match(client):
    lost(client)
    r = found(client, description="Blue leather wallet", location="Gym", hidden_details="library card inside")
    assert r.json()["matches"] == []


def test_medium_score_goes_to_staff_review_and_can_be_approved(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret-admin")
    owner = lost(client, description="Phone", location="Gym", time=iso(30))
    found(client, description="Black Samsung phone with blue case", location="Library", time=iso(2))
    om = client.get(f"/reports/{owner.json()['id']}/matches", headers=hdr(owner)).json()["matches"][0]
    assert om["status"] == "pending_review" and not om["can_verify"]

    admin = {"X-Admin-Token": "s3cret-admin"}
    assert client.get("/admin/review-queue", headers=admin).json()["queue"][0]["match_id"] == om["match_id"]
    assert client.post(f"/admin/matches/{om['match_id']}/review", json={"approve": True}, headers=admin).json()["status"] == "awaiting_verification"
    om2 = client.get(f"/reports/{owner.json()['id']}/matches", headers=hdr(owner)).json()["matches"][0]
    assert om2["can_verify"] and om2["questions"]


def test_staff_can_reject_a_match(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "tok")
    lost(client, description="Phone", location="Gym", time=iso(30))
    found(client, description="Black Samsung phone with blue case", location="Library", time=iso(2))
    mid = client.get("/admin/review-queue", headers={"X-Admin-Token": "tok"}).json()["queue"][0]["match_id"]
    r = client.post(f"/admin/matches/{mid}/review", json={"approve": False}, headers={"X-Admin-Token": "tok"})
    assert r.json()["status"] == "rejected"
    assert client.post(f"/admin/matches/{mid}/review", json={"approve": True}, headers={"X-Admin-Token": "tok"}).status_code == 404


def test_admin_endpoints_disabled_or_protected(client, monkeypatch):
    assert client.get("/admin/review-queue").status_code == 503
    monkeypatch.setenv("ADMIN_TOKEN", "tok")
    assert client.get("/admin/review-queue").status_code == 403
    assert client.get("/admin/review-queue", headers={"X-Admin-Token": "bad"}).status_code == 403


def test_access_control_on_matches_and_verification(client):
    owner, finder = lost(client), found(client)
    oid = owner.json()["id"]
    assert client.get(f"/reports/{oid}/matches").status_code == 404
    assert client.get(f"/reports/{oid}/matches", headers={"X-Report-Token": "wrong"}).status_code == 404
    assert client.get(f"/reports/{oid}/matches", headers=hdr(finder)).status_code == 404  # other report's token
    mid = client.get(f"/reports/{oid}/matches", headers=hdr(owner)).json()["matches"][0]["match_id"]
    # the finder must not be able to "verify" the match
    assert client.post(f"/matches/{mid}/verify", json={"answers": GOOD}, headers=hdr(finder)).status_code == 404
    assert client.post(f"/matches/{mid}/verify", json={"answers": GOOD}).status_code == 404
    assert client.get(f"/reports/{oid}/notifications").status_code == 404


def test_input_validation(client):
    assert lost(client, description="").status_code == 422
    assert lost(client, time="not-a-date").status_code == 422
    assert lost(client, time="2999-01-01T00:00:00Z").status_code == 422
    bad = {k: v for k, v in LOST.items() if k != "location"}
    assert client.post("/lost", data=bad).status_code == 422
    assert found(client, hidden_details="").status_code == 422  # needed for verification
    assert client.post("/matches/1/verify", json={"answers": []}, headers={"X-Report-Token": "x"}).status_code == 422


def test_image_upload_validation_and_serving(client):
    good = client.post("/lost", data=LOST, files={"image": ("p.png", make_image(), "image/png")})
    assert good.status_code == 201 and good.json()["image_url"].startswith("/uploads/")
    served = client.get(good.json()["image_url"])
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"
    bad = client.post("/lost", data=LOST, files={"image": ("x.png", b"<script>alert(1)</script>", "image/png")})
    assert bad.status_code == 422
    wrong = client.post("/lost", data=LOST, files={"image": ("x.pdf", b"%PDF", "application/pdf")})
    assert wrong.status_code == 422
    assert client.get("/uploads/../main.py").status_code in (404, 422)
    assert client.get("/uploads/" + "0" * 32 + ".jpg").status_code == 404


def test_xss_payload_is_stored_as_inert_text(client):
    r = lost(client, description="<script>alert(1)</script> black phone")
    assert r.status_code == 201  # stored as data; the UI renders with textContent only


def test_sql_injection_is_harmless(client):
    r = lost(client, description="phone'); DROP TABLE reports;--")
    assert r.status_code == 201
    assert lost(client).status_code == 201  # table still exists


def test_rate_limit(client):
    import main
    main.limiter.limit = 3
    codes = [client.post("/lost", data={}).status_code for _ in range(5)]
    assert 429 in codes
    main.limiter.limit = 60


def test_closing_other_matches_after_return(client):
    owner = lost(client)
    found(client)
    found(client, contact="sam@campus.edu", location="Library Main", time=iso(2.5))
    oid = owner.json()["id"]
    ms = client.get(f"/reports/{oid}/matches", headers=hdr(owner)).json()["matches"]
    assert len(ms) == 2
    client.post(f"/matches/{ms[0]['match_id']}/verify", json={"answers": GOOD}, headers=hdr(owner))
    statuses = sorted(m["status"] for m in client.get(f"/reports/{oid}/matches", headers=hdr(owner)).json()["matches"])
    assert statuses == ["closed", "verified"]
