# TalentOrbit

AI-assisted recruitment management for HR teams. TalentOrbit reads job applications from a connected Gmail inbox and extracts and scores each resume against your openings. Qualified candidates get a timed online assessment with integrity enforcement. Offers go out automatically to candidates who pass, and positions are allocated only when a candidate accepts.

> This document describes what is implemented in this repository. Items under **Limitations** are not implemented.

---

## 1. Project overview

| Actor | What they do |
|---|---|
| **HR user** | Signs in with Firebase, creates job openings, connects the recruitment Gmail inbox, runs synchronization, and monitors the pipeline, offers and reports. |
| **Administrator** | Approves or deactivates HR accounts. |
| **Candidate** | Emails a resume, receives an assessment link, takes the assessment, then accepts or declines an offer through a secure link. Candidates do not need an account. |

HR monitors. The system makes the recruitment decisions: ATS qualification, invitations, pass or fail, and offers. HR controls them through each job's thresholds.

## 2. Architecture

```
React PWA (Vite)  ──HTTPS/JSON──▶  FastAPI  ──▶  PostgreSQL (SQLAlchemy 2 + Alembic)
  │  Firebase Auth (ID token)        │
  │                                  ├─▶ Firebase Admin (token verification)
  │  /assessment/<token>             ├─▶ Gmail API (OAuth: read inbox, send email)
  │  /offer/<token>  (public pages)  ├─▶ Gemini (classification, ATS scoring, questions)
                                     └─▶ Tesseract OCR (scanned PDFs)
```

Backend modules (`backend/app/`):

| Module | Responsibility |
|---|---|
| `main.py` | App setup, auth/profile, Gmail OAuth, **sync** (lock, retry, recovery sweep), admin |
| `recruitment.py` | Jobs CRUD, pipeline, offers list, dashboard summary, reports/CSV |
| `assessment.py` | Public assessment API (start, autosave, integrity events, submit) |
| `offers.py` | Public offer API (view, accept, reject) |
| `gmail_inbox_processing_service.py` | Per-message classification and attachment processing |
| `resume_processing_service.py` / `resume_parser.py` | Text extraction (PDF, DOCX, OCR), SHA-256 dedup, applicant identity |
| `ai_evaluation_service.py` / `gemini_client.py` | ATS rubric scoring; resilient structured Gemini calls |
| `job_matching_service.py` | Evaluates each resume against active jobs; assessment invitations |
| `assessment_service.py` | Question generation and validation, token creation |
| `offer_service.py` | Offer creation, delivery, expiry, concurrency-safe acceptance |
| `recovery_service.py` | Retries failed work and expires overdue items on every sync |
| `data_retention.py` | Deletes resume files after processing and details of non-application emails |
| `security.py` | Rate limiting for public token endpoints |

## 3. Technology stack

- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS, Firebase Web SDK, Lucide icons, vite-plugin-pwa, Vitest + Testing Library.
- **Backend:** Python 3.13, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, psycopg 3, Firebase Admin, Google API client (Gmail), google-genai (Gemini), pypdf, PyMuPDF, python-docx, pytesseract.
- **Database:** PostgreSQL 18 (a `docker-compose.yml` is provided; a native Windows install also works).

## 4. Installation (Windows)

Prerequisites: Python 3.13, Node.js 20+, PostgreSQL 18 (native or Docker Desktop), [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) installed at `C:\Program Files\Tesseract-OCR` (or set `TESSERACT_CMD`).

```powershell
cd TalentOrbit
copy .env.example .env
copy frontend\.env.example frontend\.env.local
```

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
cd ..
```

```powershell
cd frontend
npm ci
cd ..
```

## 5. Environment configuration

Root `.env` (read by the backend from the project root):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://user:password@localhost:5432/talentorbit` |
| `POSTGRES_DB/USER/PASSWORD` | Used by `docker-compose.yml` only |
| `FRONTEND_URL` | Origin of the React app. Used for CORS and for links in candidate emails |
| `FIREBASE_SERVICE_ACCOUNT_PATH` | Service-account JSON, relative to `backend/` (e.g. `secrets/firebase-service-account.json`) |
| `GOOGLE_CLIENT_ID/SECRET`, `GOOGLE_REDIRECT_URI` | Gmail OAuth client |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | Fernet key that encrypts stored Gmail refresh tokens |
| `OAUTH_STATE_SECRET` | Signs the OAuth `state` parameter |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini access |
| Optional tuning | Retry limits, grace periods and rate limits; see the commented list in `.env.example` |

Generate secrets:

```powershell
backend\.venv\Scripts\python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

```powershell
backend\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`frontend/.env.local` holds the Firebase **web** config (`VITE_FIREBASE_*`) and `VITE_API_BASE_URL`.

Never commit `.env`, `.env.local` or anything in `backend/secrets/`; `.gitignore` excludes them.

## 6. Database setup

**Docker:** `docker compose up -d db`. This uses the `POSTGRES_*` values in `.env`.

**Native PostgreSQL:** create the role and database:

```sql
CREATE ROLE talentorbit_app LOGIN PASSWORD 'your-password';
CREATE DATABASE talentorbit OWNER talentorbit_app;
```

## 7. Migrations

Run these from the project root, because `alembic.ini` lives there:

```powershell
backend\.venv\Scripts\python -m alembic upgrade head
```

```powershell
backend\.venv\Scripts\python -m alembic current
```

The lifecycle migration `f3a9c2d1b7e4` is **additive**: it adds new columns with defaults and two new tables (`offers` and `assessment_integrity_events`). Existing rows are kept. Back up first:

```powershell
pg_dump -U talentorbit_app -Fc talentorbit -f talentorbit_before_upgrade.dump
```

## 8. Firebase configuration

1. Create a Firebase project and enable **Email/Password** (and/or Google) sign-in.
2. Register a web app and copy its config into `frontend/.env.local`.
3. Generate a service-account key (Project settings → Service accounts) and save it as `backend/secrets/firebase-service-account.json`.
4. Every new sign-up is created as an HR account awaiting approval. Promote an existing user to administrator:

```powershell
backend\.venv\Scripts\python backend\scripts\bootstrap_admin.py --email you@example.com --confirm
```

The administrator then approves HR accounts in the admin workspace.

## 9. Gmail OAuth setup

1. In Google Cloud Console, enable the **Gmail API** in the same project.
2. Configure the OAuth consent screen. While in testing mode, add the recruitment mailbox as a test user.
3. Create an OAuth client of type **Web application** with this redirect URI: `http://127.0.0.1:8000/api/v1/gmail/oauth/callback`.
4. Put the client ID and secret in `.env`.
5. In the HR workspace, open **Overview** and click **Connect Gmail**.

Scopes requested: read inbox messages and send email. Only messages received **after** the first connection are processed (the activation cutoff), so old inbox history is never mass-processed.

## 10. Gemini configuration

Set `GEMINI_API_KEY` (Google AI Studio), and optionally `GEMINI_MODEL` and `GEMINI_FALLBACK_MODEL` (another Gemini model, used only when the main one stays overloaded or times out). Gemini is used for three tasks:

- Email classification: is this an application?
- ATS scoring.
- Assessment question generation.

Each call uses structured JSON output validated with Pydantic. Calls are retried with exponential backoff on 408, 429 and 5xx responses, timeouts and invalid output.

**Cost.** A key from Google AI Studio on a project **without billing** uses the free tier, so it can never be charged; on the free tier Google may use requests (including resume text) to improve its products, and daily limits apply. With billing enabled the calls are billable. The automated tests mock Gemini completely and never call it.

## 11. Running the backend

```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive API docs: http://127.0.0.1:8000/docs. Health check: `/health`.

## 12. Running the frontend

```powershell
cd frontend
npm run dev
```

Open http://localhost:5173. For a production build, run `npm run build`; the output goes to `frontend/dist`, which is a static PWA.

## 13. Recruitment workflow

1. HR creates a job, including positions, skills, qualifications, ATS threshold and assessment rules (defaults: 45 questions, 60 minutes, 70% pass mark, 3 violations allowed).
2. HR clicks **Sync Gmail**. Each sync does the following:
   - **Lock:** only one sync per mailbox can run at a time.
   - **Fetch:** new inbox messages with PDF/DOCX attachments, received after the activation cutoff.
   - **Classify:** Gemini decides whether the email is a job application. If every attachment is a duplicate (same SHA-256 hash), this call is skipped.
   - **Extract:** text from PDF, DOCX or OCR, plus the resume's sections (experience, projects, certifications, achievements, education).
   - **Identify:** the applicant is recorded by normalized sender email. A new resume from the same sender becomes a new resume version.
   - **Evaluate:** ATS scoring against every active job.
   - **Invite:** candidates at or above the job's ATS threshold, for jobs that still have a vacancy, receive an assessment invitation by email.
   - **Retry:** pending or failed messages are retried, up to a capped number of attempts.
   - **Recovery sweep:** see the next list.
   - **Cleanup:** resume files whose processing is finished are deleted, and emails that were not applications keep only their Gmail id (see §20).
3. The candidate opens `/assessment/<token>`, accepts the integrity policy and starts. The server timer begins at that moment.
4. On submission, timeout or termination, the server scores the assessment. A pass creates an offer, which is emailed to the candidate.
5. The candidate opens `/offer/<token>` and accepts or declines. On acceptance a position is allocated atomically. If no position is left, the candidate sees *position unavailable*.

The recovery sweep, run on every sync:

- Expires assessments that ran past their deadline.
- Retries failed or stale ATS evaluations.
- Re-sends failed invitations and offer emails.
- Expires overdue offers.

Candidate statuses: `assessment_pending` → `assessment_invited` → `assessment_started` → `assessment_passed` / `assessment_failed` / `assessment_terminated` → `offer_pending` → `offer_sent` → `hired` / `offer_rejected` / `offer_expired` / `position_unavailable`. Other statuses: `ats_rejected`, `no_vacancy`.

## 14. ATS scoring methodology

Version `ats-rubric-v2`. Gemini scores each component of the rubric, and the server adds the scores together:

| Component | Max |
|---|---|
| Technical skills | 30 |
| Project experience | 25 |
| Professional experience | 15 |
| Job-description alignment | 15 |
| Education & certifications | 5 |
| Achievements | 10 |

Resume text is wrapped in delimiters and treated as untrusted data, which defends against prompt injection. It is capped at 40,000 characters, and the temperature is low. A candidate qualifies when `total ≥ job.ats_min_score`. Each evaluation stores its version, matched and missing skills, strengths, concerns and a summary.

## 15. AI assessment generation

Gemini generates `assessment_question_count` multiple-choice questions for the job, in batches of 15 (each batch is told which questions already exist, and repeats are replaced): four options, one correct answer, plus a topic and difficulty, mixed roughly 30% easy, 50% medium and 20% hard.

The server rejects a set with the wrong count, duplicate questions or bad options. Correct answers and explanations **never leave the server**. Each candidate has exactly one assessment; if delivery is retried, the questions are reused and the token is rotated. Tokens are 256-bit random values, and only their SHA-256 hash is stored.

## 16. Assessment integrity mechanism

Monitored only: **tab hidden, window blur, fullscreen exit**. The page tells the candidate it does **not** use a camera, microphone, screenshots or keystroke logging.

Enforcement:

- **Consent:** the candidate must accept the policy (`accept_policy: true`) before the assessment starts.
- **Server-side counting:** violations are counted on the server, with a 3-second debounce so that one tab switch counts once.
- **Escalation:**
  1. First violation: warning.
  2. Second violation: final warning.
  3. At `max_violations`: the assessment is terminated and auto-submitted with the saved answers.
- **No pass after termination:** a terminated assessment never counts as a pass.
- **Audit trail:** every event is written to `assessment_integrity_events`.
- **Autosave:** answers are saved continuously, so the timer and answers survive a page refresh.
- **Late submissions:** they are accepted within a 20-second network grace period. After that, the saved answers are scored instead.

## 17. Offer lifecycle

An offer moves through these states:

- `pending_delivery`: created, not yet emailed.
- `sent`: emailed to the candidate.
- `accepted`, `rejected` or `expired`: the candidate's response, or no response before `offer_validity_days`.
- `position_unavailable`: the candidate accepted, but no position was left.

There is one offer per candidate. If delivery fails, the offer stays `pending_delivery` and is retried on later syncs, up to `DELIVERY_MAX_ATTEMPTS`; the token is rotated on each retry. Expiry is checked whenever the offer is viewed or acted on, and during each sync.

## 18. Position allocation logic

A position is allocated **only** when the candidate accepts. Acceptance uses two safeguards:

1. The offer row is locked (`SELECT … FOR UPDATE`), and the offer moves to a transient `accepting` status.
2. A single conditional update allocates the position:
   `UPDATE jobs SET allocated_positions = allocated_positions + 1 WHERE id = :id AND allocated_positions < total_positions`.
   If no row is updated, the offer becomes `position_unavailable`.

A database check constraint (`0 ≤ allocated_positions ≤ total_positions`) is the final safeguard. HR cannot reduce `total_positions` below the number already allocated (HTTP 409). A PostgreSQL test runs concurrent acceptances and confirms that positions are never over-allocated.

## 19. API documentation

The full OpenAPI schema is at `/docs`. Every HR endpoint requires `Authorization: Bearer <Firebase ID token>` and an approved HR account. Each HR user sees only their own data.

| Method & path | Auth | Purpose |
|---|---|---|
| `GET /api/v1/auth/me` | user | Current profile |
| `GET/POST /api/v1/jobs`, `GET/PATCH/DELETE /api/v1/jobs/{id}` | HR | Jobs (DELETE returns 409 if the job has history; close it instead) |
| `POST/GET /api/v1/jobs/{id}/candidates` | HR | Manual resume upload / candidates of a job |
| `GET /api/v1/jobs/{id}/matches`, `GET /api/v1/job-matches/{id}`, `POST …/retry` | HR | ATS evaluations |
| `GET /api/v1/resume-intakes` | HR | Extracted resumes |
| `GET /api/v1/candidates?job_id=` | HR | Pipeline view |
| `GET /api/v1/offers` | HR | Offers |
| `GET /api/v1/dashboard/summary` | HR | Live metrics from database records |
| `GET /api/v1/reports/jobs` | HR | Job-wise statistics |
| `GET /api/v1/reports/{jobs\|pipeline\|offers}.csv` | HR | CSV exports (cells are protected against formula injection) |
| `GET /api/v1/gmail/connect` · `GET /api/v1/gmail/status` · `POST /api/v1/gmail/sync` | HR | Gmail connection and synchronization |
| `GET /api/v1/gmail/inbox`, notifications | HR | Processed message records (bodies are not stored) |
| `GET /api/v1/admin/users`, `PATCH …/approve`, `PATCH …/deactivate` | admin | HR account management |
| `GET /api/v1/assessments/{token}` | token | Assessment for the candidate (no answers included) |
| `POST …/start` · `PUT …/answers` · `POST …/integrity-events` · `POST …/submit` | token | Assessment actions |
| `GET /api/v1/offers/{token}` · `POST …/accept` · `POST …/reject` | token | Offer response |

Public token endpoints are rate-limited per client (`PUBLIC_RATE_LIMIT_PER_MINUTE`).

## 20. Security and privacy

- **Authentication and access:** Firebase ID tokens are verified server-side, access is role-based (HR/admin), and every query is scoped to the owning HR user.
- **Tokens and secrets:** candidate links use 256-bit tokens that are stored only as hashes. Gmail refresh tokens are encrypted with Fernet, and the OAuth `state` parameter is signed.
- **Request handling:** CORS only allows `FRONTEND_URL` and a limited set of methods and headers. Request models reject unknown fields.
- **AI and exports:** untrusted resume and job text is isolated in AI prompts, and CSV formula injection is neutralized.
- **Data minimization:**
  - Original resume files are held in the database (`resume_files`) only while they are processed. Once extraction and every ATS evaluation are finished or out of retries, the file is deleted; the extracted summary (name, contact, skills, experience, education) and the scores remain. Full resume sections are not stored.
  - Email bodies are never stored. Emails that are not applications keep only their Gmail id, so they are never processed twice; sender, subject and AI notes are removed.
  - Integrity monitoring collects no camera, microphone, screenshot or keystroke data.
- **Secret files:** they are excluded by `.gitignore` and are not included in the release ZIP.

## 21. Testing

These tests use mocks only. They never call Gemini or Gmail, and they send no real email.

```powershell
cd backend
.\.venv\Scripts\python -m pytest -q
```

```powershell
cd frontend
npm run lint
npm test
npm run build
```

PostgreSQL concurrency and constraint tests are opt-in. Point them at a **disposable** database, because they create and drop tables:

```powershell
$env:TALENTORBIT_TEST_DATABASE_URL = "postgresql+psycopg://tester:tester@localhost:55433/talentorbit_test"
backend\.venv\Scripts\python -m pytest backend\tests\test_postgres_concurrency.py -q
```

**Browser end-to-end tests (Playwright).** These run the real React app, the real FastAPI backend, a real PostgreSQL database and the Firebase Auth emulator. Gmail and Gemini are faked inside `backend/tests/e2e_server.py`, which refuses to start unless the database name ends in `_e2e`. Java (for the emulator) and Docker are required:

```powershell
docker run -d --rm --name talentorbit-e2e-db -e POSTGRES_USER=e2e -e POSTGRES_PASSWORD=e2e -e POSTGRES_DB=talentorbit_e2e -p 127.0.0.1:55434:5432 postgres:18-alpine
```

```powershell
cd frontend
npx playwright install chromium
npm run test:e2e
```

The suite runs one complete cycle through the UI:

1. An admin approves a new HR sign-up.
2. HR creates a job (including a validation error) and syncs three emailed applications.
3. One candidate is terminated after three integrity violations.
4. Two candidates pass, one of them after a warning and a page refresh. Both receive offers.
5. The first acceptance takes the only position; the second is told it is unavailable.
6. HR sees the outcomes in Offers, Candidates and Jobs, and downloads a CSV.

**Results at release:**

- **Backend:** 141 passed, including the 3 PostgreSQL concurrency tests run against PostgreSQL 18.
- **Frontend:** 18 component tests passed; lint and build are clean.
- **Playwright:** all 7 tests passed on 3 consecutive runs.
- **Migrations:** the chain was verified on an empty database: `alembic upgrade head`, `alembic check`, then a downgrade and re-upgrade.
- **API image:** it builds, migrates, passes its health check and runs Tesseract.
- **Release ZIP:** a clean install from the ZIP passed on this Windows machine.

Every one of these checks also runs in GitHub Actions (`.github/workflows/ci.yml`).

**Live end-to-end run (2026-12-18).** This run used real Gmail and Gemini against a disposable copy of the production database. Guards allowed email only to the recruitment mailbox and capped Gemini usage. The run went:

1. A real application email arrived, and Gemini classified it.
2. ATS scored the resume **97/100**.
3. Gemini generated 45 distinct questions in 3 batches: 13 easy, 22 medium, 10 hard.
4. A real invitation email was sent.
5. The assessment was taken in Chromium. A warning fired, all answers were restored after a refresh, and the score was 40/45 = **88.89%**, a pass.
6. A real offer email was sent.
7. The offer was accepted, and the position was allocated (1/1).
8. A second response on the same offer was refused with HTTP 409.

During the run, Gemini's main model was overloaded (HTTP 503/504). This led to two changes: the optional `GEMINI_FALLBACK_MODEL`, and generating questions in batches. With both in place, the run completed.

## Deployment

The project deploys **for free** to **Render** (API, free plan), **Neon** (PostgreSQL, free plan) and **Firebase Hosting** (frontend), using GitHub Actions for CI/CD. On the free plan the API sleeps after about 15 minutes idle and takes 30–60 seconds to wake. Every push to `main` that passes CI is deployed automatically. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for setup, costs and rollback.

## 22. Troubleshooting

| Symptom | Fix |
|---|---|
| "Firebase service-account file was not found" | Check `FIREBASE_SERVICE_ACCOUNT_PATH`. It is relative to `backend/`. |
| 403 "account is inactive or awaiting approval" | An administrator must approve the HR account. |
| Gmail `redirect_uri_mismatch` | The redirect URI in Google Cloud must match `GOOGLE_REDIRECT_URI` exactly. |
| Gmail `invalid_grant` | The token was revoked or expired. In Testing mode, Google expires tokens after 7 days, so publish the OAuth app, then click **Connect Gmail** again. |
| Sync returns 409 | A sync is already running. The lock expires after `GMAIL_SYNC_LOCK_MINUTES`. |
| Sync shows "completed with errors" | Failed messages and evaluations are retried automatically on the next sync. See the Gmail panel for the last error. |
| Gemini 429 / quota | Retried with backoff. If it persists, check quota and billing in Google AI Studio, then sync again. |
| OCR returns empty text | Install Tesseract or set `TESSERACT_CMD`. |
| `alembic` cannot find the config | Run it from the project root, where `alembic.ini` lives. |
| CORS errors in browser | `FRONTEND_URL` must match the exact origin, including the port. |
| Candidates not invited | Check that the job is active and has a vacancy, the ATS score meets the threshold, Gmail has send permission, and `TALENTORBIT_GMAIL_FULL_HISTORY_TEST` is not set. |

## 23. Limitations and future improvements

- **Sync is triggered by HR** (the **Sync Gmail** button). There is no background scheduler or Gmail push notifications. Recovery and retries run as part of each sync.
- **Rate limiting is in-memory** and per process. Use a shared store such as Redis when running several backend instances.
- **Integrity monitoring is browser-based**: tab, focus and fullscreen events. A determined candidate using a second device cannot be detected, by design, since no camera, microphone, screenshot or keystroke monitoring is used.
- **Integrity terminations are not reviewed by a person**: there is no HR override or appeal workflow.
- **No interview scheduling stage** between assessment and offer.
- **Offer terms are not editable per candidate**: they are taken from the job's terms, and there is no e-signature.
- **Email is sent through the connected Gmail account**, so Gmail's daily sending limits apply.
- **Gemini output quality** depends on the configured model. The ATS rubric is versioned so that it can be re-scored after a change.
- **Original resumes are not kept.** After processing only the extracted summary and scores remain, so HR cannot re-download a candidate's original file, and a resume cannot be re-scored against a job created later.
- **Free hosting sleeps when idle**, so the first request after a quiet period is slow.
- **The Google OAuth app must be published** ("In production"). In Testing mode, Google expires Gmail refresh tokens after 7 days, and sync then fails until HR reconnects Gmail.
