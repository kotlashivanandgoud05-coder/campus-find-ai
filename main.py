"""FastAPI application: HTTP API + static accessible UI."""
from __future__ import annotations

import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
import db
import images
import orchestrator
from utils import clean_text, parse_time

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    yield


app = FastAPI(title="Campus Lost & Found Agent", version="1.0.0", lifespan=lifespan)


# ---------------------------------------------------------------- hardening
class RateLimiter:
    """Tiny in-memory sliding-window limiter (per client IP, POST requests only)."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now, q = time.monotonic(), self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True

    def reset(self) -> None:
        self.hits.clear()


limiter = RateLimiter(config.RATE_LIMIT_PER_MINUTE)
_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method == "POST":
        ip = request.client.host if request.client else "unknown"
        if not limiter.allow(ip):
            return JSONResponse({"detail": "Too many requests. Slow down."}, status_code=429)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if not request.url.path.startswith(_DOC_PATHS):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; "
            "frame-ancestors 'none'"
        )
    return response


# ---------------------------------------------------------------- helpers
def _create(kind: str, description: str, location: str, when: str, contact: str,
            image: UploadFile | None, hidden_details: str = "") -> dict:
    description, location = clean_text(description), clean_text(location, 200)
    contact = clean_text(contact, 200)
    if len(description) < 3 or len(location) < 2 or len(contact) < 3:
        raise HTTPException(422, "Description, location and contact are required.")
    try:
        event_time = parse_time(when)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    jpeg = None
    if image is not None and image.filename:
        raw = image.file.read(config.MAX_UPLOAD_BYTES + 1)
        try:
            jpeg = images.process_upload(raw, image.content_type)
        except images.ImageError as exc:
            raise HTTPException(422, str(exc)) from exc

    hidden = clean_text(hidden_details.replace("\n", ";"), 600)
    if kind == "found" and not hidden:
        raise HTTPException(422, "Add at least one hidden detail so the owner can be verified.")

    report = orchestrator.submit_report(kind, description, location, event_time, contact,
                                        jpeg, hidden)
    return {**orchestrator.own_view(report), "token": report["token"],
            "matches": orchestrator.matches_view(report)}


def _authorised_report(report_id: int, token: str | None) -> dict:
    report = db.get_report(report_id)
    if not report or not token or not secrets.compare_digest(report["token"], token):
        raise HTTPException(404, "Report not found or wrong access code.")
    return report


def _require_admin(token: str | None) -> None:
    expected = config.admin_token()
    if not expected:
        raise HTTPException(503, "Admin review is disabled (ADMIN_TOKEN is not set).")
    if not token or not secrets.compare_digest(expected, token):
        raise HTTPException(403, "Invalid admin token.")


# ---------------------------------------------------------------- routes

@app.get("/api/items")
def browse_found_items(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Public listing of open found items. Never expose private report details."""
    reports = db.public_found_items(limit=limit, offset=offset)

    items = [
        {
            "id": item["id"],
            "description": item["description"],
            "location": item["location"],
            "time": item["event_time"],
            "image_url": (
                f"/uploads/{item['image_file']}"
                if item["image_file"] else None
            ),
            "attributes": item["attributes"],
            "status": item["status"],
        }
        for item in reports
    ]

    return {"items": items}

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Public Browse Items API
@app.get("/api/items")
def browse_found_items(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    reports = db.public_found_items(limit=limit, offset=offset)

    items = [
        {
            "id": item["id"],
            "description": item["description"],
            "location": item["location"],
            "time": item["event_time"],
            "image_url": (
                f"/uploads/{item['image_file']}"
                if item["image_file"] else None
            ),
            "attributes": item["attributes"],
            "status": item["status"],
        }
        for item in reports
    ]

    return {"items": items}


@app.post("/lost", status_code=201)



def report_lost(description: Annotated[str, Form()], location: Annotated[str, Form()],
                time: Annotated[str, Form()], contact: Annotated[str, Form()],
                image: UploadFile | None = File(None)) -> dict:
    """Report a lost item; returns the report, an access token and any matches."""
    return _create("lost", description, location, time, contact, image)


@app.post("/found", status_code=201)
def report_found(description: Annotated[str, Form()], location: Annotated[str, Form()],
                 time: Annotated[str, Form()], contact: Annotated[str, Form()],
                 hidden_details: Annotated[str, Form()],
                 image: UploadFile | None = File(None)) -> dict:
    """Report a found item. ``hidden_details`` (never shown) is used to verify the owner."""
    return _create("found", description, location, time, contact, image, hidden_details)


@app.get("/reports/{report_id}/matches")
def get_matches(report_id: int, x_report_token: Annotated[str | None, Header()] = None) -> dict:
    """Matches for a report (requires that report's access token)."""
    report = _authorised_report(report_id, x_report_token)
    return {"report": orchestrator.own_view(report), "matches": orchestrator.matches_view(report)}


@app.get("/reports/{report_id}/notifications")
def get_notifications(report_id: int,
                      x_report_token: Annotated[str | None, Header()] = None) -> dict:
    _authorised_report(report_id, x_report_token)
    return {"notifications": db.notifications_for(report_id)}


class VerifyIn(BaseModel):
    answers: list[Annotated[str, Field(max_length=400)]] = Field(min_length=1, max_length=6)


@app.post("/matches/{match_id}/verify")
def verify(match_id: int, body: VerifyIn,
           x_report_token: Annotated[str | None, Header()] = None) -> dict:
    """Owner submits answers to the ownership questions (needs the *lost* report's token)."""
    match = db.get_match(match_id)
    if not match:
        raise HTTPException(404, "Match not found.")
    _authorised_report(match["lost_id"], x_report_token)
    return orchestrator.submit_verification(match_id, body.answers)


class ReviewIn(BaseModel):
    approve: bool


@app.get("/admin/review-queue")
def review_queue(x_admin_token: Annotated[str | None, Header()] = None) -> dict:
    _require_admin(x_admin_token)
    return {"queue": orchestrator.review_queue()}


@app.post("/admin/matches/{match_id}/review")
def review(match_id: int, body: ReviewIn,
           x_admin_token: Annotated[str | None, Header()] = None) -> dict:
    """Campus staff approve/reject a medium-confidence match."""
    _require_admin(x_admin_token)
    result = orchestrator.review_match(match_id, body.approve)
    if result is None:
        raise HTTPException(404, "No pending-review match with that id.")
    return {"match_id": match_id, "status": result["status"]}


@app.get("/uploads/{name}")
def get_upload(name: str) -> FileResponse:
    path = images.image_path(name)
    if not path:
        raise HTTPException(404, "Image not found.")
    return FileResponse(path, media_type="image/jpeg")


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
