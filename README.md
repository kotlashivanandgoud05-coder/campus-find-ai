# Campus Lost & Found Agent

**Vertical:** Campus Life | Automation | Image Intelligence | Multi-Agent Collaboration

An AI-powered Lost & Found platform. Students report lost or found items (text, photo, time, place); a team of cooperating agents finds likely matches, **verifies ownership with questions only the real owner can answer**, notifies both sides, and proposes a handover.

---

## Problem -> feature map

| Requirement | Where it is handled |
|---|---|
| Analyse **images** | `agents/intake.py` (Gemini multimodal attribute extraction), `compare_images()` for visual similarity; `images.py` sanitises uploads |
| Analyse **descriptions** | Text similarity + category/colour/brand agreement in `agents/matching.py` |
| **Timestamps** | `time_score()`: exponential decay; items found before they were lost are rejected |
| **Locations** | `location_score()`: token overlap, subset-aware ("Library" ~ "Central Library") |
| **Autonomously identify matches** | Orchestrator runs matching against every open report on each submission |
| **Verify ownership through questions** | `agents/verification.py`: questions built from the finder's *hidden details* |
| **Notify users** | `agents/notification.py` (simulated delivery, shown live in the UI) |
| **Coordinated agentic workflow** | `orchestrator.py` owns all decisions and thresholds |

## Approach and logic

```mermaid
flowchart TD
    U[User submits lost/found report] --> I[Intake Agent<br/>Gemini extracts category, colour, brand, marks]
    I --> DB[(SQLite)]
    DB --> M[Matching Agent<br/>text + image + time + location]
    M -->|score >= 0.70| V[Verification Agent<br/>generate ownership questions]
    M -->|0.45 - 0.70| R[Campus staff review queue]
    M -->|< 0.45| X[No match stored]
    R -->|approve| V
    R -->|reject| X
    V --> A{Owner answers}
    A -->|>= 60% of hidden details| N[Notification Agent<br/>verified + handover slot]
    A -->|wrong| T[Retry, max 3 attempts]
    T -->|3rd failure| L[Locked, staff notified]
```

### The agents

| Agent | Responsibility |
|---|---|
| **Intake** | Turns free text + photo into structured attributes with Gemini (keyword fallback when no API key). Report text is treated as untrusted data in prompts. |
| **Matching** | Weighted score: text 40%, image 25%, time 20%, location 15%. Missing components (e.g. no photo) are dropped and weights re-normalised, so absent photos never penalise. Category mismatch halves the score; "found before lost" is cut to 30%. Returns a plain-language *reasoning* string. |
| **Verification** | Gemini writes 3 questions probing the finder's secret details; any question that would leak an answer is discarded (deterministic fallback questions otherwise). Answers are scored by how many hidden facts they cover (pass mark 60%). Failures never reveal what was missing. |
| **Notification** | Informs owner, finder and staff; proposes handover (Campus Security Office, next working day 10:00, Sundays skipped). Delivery is simulated and stored. |
| **Orchestrator** | Applies thresholds (`config.py`): verify >= 0.70, human review >= 0.45, else ignore. Handles retries, lockout, closing competing matches after a return, and the staff review step. |

## Run it

```bash
git clone <your-repo-url> && cd campus-lost-found-agent
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then put your GEMINI_API_KEY in .env
uvicorn main:app --reload
```

Open <http://127.0.0.1:8000> for the UI and <http://127.0.0.1:8000/docs> for the API docs.
Without a `GEMINI_API_KEY` everything still works using the heuristic fallbacks.

### Tests

```bash
pip install -r requirements-dev.txt
pytest
```

42 tests cover scoring, thresholds, verification, image/security validation, access control, rate limiting, and the full API workflow. Tests never call the network.

### API summary

| Endpoint | Purpose |
|---|---|
| `POST /lost`, `POST /found` | Create a report (multipart form, optional `image`); returns an **access token** and any matches |
| `GET /reports/{id}/matches` | Matches for that report (header `X-Report-Token`) |
| `GET /reports/{id}/notifications` | Notification feed (same token) |
| `POST /matches/{id}/verify` | Owner submits answers (needs the *lost* report's token) |
| `GET /admin/review-queue`, `POST /admin/matches/{id}/review` | Staff review (header `X-Admin-Token`; disabled unless `ADMIN_TOKEN` is set) |

## Security

- Secrets only via environment / `.env` (git-ignored); `.env.example` has placeholders.
- Uploads: MIME allow-list, 2 MB cap, decoded and **re-encoded to a small JPEG** (strips EXIF/GPS, defeats disguised files, decompression-bomb limit), stored under random unguessable names; path traversal blocked.
- Per-report random access tokens (constant-time compare); wrong token and missing report look identical (no enumeration).
- Hidden details and contacts are never returned until ownership is verified; failed verification reveals nothing; attempts are capped.
- Parameterised SQL only; the UI renders with `textContent` (no `innerHTML`); strict CSP, `nosniff`, `X-Frame-Options`; input sanitisation and length limits; per-IP rate limiting.
- LLM prompts wrap user text in tags and instruct the model to treat it as data; LLM output is validated (categories allow-listed, leaky questions dropped).

## Accessibility

Semantic landmarks, skip link, every control labelled with hints linked via `aria-describedby`, keyboard-only operation, visible focus rings, `role="status"` live region announcing results, `role="alert"` for errors, alt text on match photos, light/dark themes with strong contrast, `prefers-reduced-motion` respected, responsive layout.

## Efficiency

Images are downscaled to <= 768 px before storage and Gemini calls; the costly image comparison runs only for pairs that already pass a text/time/location pre-filter; matching is a cheap in-process computation; SQLite needs no setup; the repo stays tiny.

## Assumptions

- Single campus; one handover point (configurable in `config.py`).
- Notifications are simulated (stored + shown in the UI); an email/SMS gateway would plug into `notification._send`.
- Reports are anonymous, with a per-report access code instead of accounts.
- Finders put secrets in *hidden details*, not in the public description or photo.
- Times entered in the browser are converted to UTC.
- The in-memory rate limiter is per-process (use a shared store when scaling out).

## AI tools used

Built with Claude (design, code, tests, review). The running app uses the Google Gemini API for multimodal intake, image comparison and verification questions.
