"""Central configuration and tunable constants.

Secrets are read from the environment (``.env`` locally) and never hardcoded.
"""
import os

from dotenv import load_dotenv

load_dotenv()

# --- Upload / input limits -------------------------------------------------
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_SIDE = 768  # images are downscaled before storage / Gemini calls
MAX_TEXT_LEN = 1000

# --- Matching & decision thresholds ----------------------------------------
WEIGHTS = {"text": 0.40, "image": 0.25, "time": 0.20, "location": 0.15}
PREFILTER_THRESHOLD = 0.30  # skip the (costly) image comparison below this
VERIFY_THRESHOLD = 0.70  # >= : ask the owner verification questions
REVIEW_THRESHOLD = 0.45  # >= : send to campus staff for human review

# --- Verification ----------------------------------------------------------
PASS_MARK = 0.60
MAX_ATTEMPTS = 3

HANDOVER_POINT = "Campus Security Office, Main Gate"

# --- Abuse protection ------------------------------------------------------
RATE_LIMIT_PER_MINUTE = 60


def db_path() -> str:
    return os.getenv("LOSTFOUND_DB", "lostfound.db")


def upload_dir() -> str:
    return os.getenv("LOSTFOUND_UPLOADS", "uploads")


def gemini_key() -> str | None:
    return os.getenv("GEMINI_API_KEY") or None


def gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


def admin_token() -> str | None:
    return os.getenv("ADMIN_TOKEN") or None
