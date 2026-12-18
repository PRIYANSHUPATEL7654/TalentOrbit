# Deploying TalentOrbit for free (Render + Neon + Firebase Hosting, GitHub Actions)

The target setup:

```
GitHub (main) ──push──▶ CI (tests, migrations, E2E, image build)
                          │ success
                          ▼
                      Deploy workflow
                          ├─▶ Render deploy hook → API container (migrations run on start)
                          │     wait until /health reports the new commit
                          └─▶ Firebase Hosting (frontend PWA, live channel)
```

Every push to `main` that passes CI goes live automatically. The API is updated first, and the frontend only after the new API is serving. A failing CI run deploys nothing.

## Cost: US$0

Every part runs on a free plan, and none of them should ask for a payment card.
If any sign-up asks for a card, stop: a different, paid plan was selected.
Free limits change, so check them when you sign up.

| Item | Plan | Cost |
|---|---|---|
| Render web service (API) | Free | US$0 |
| Neon PostgreSQL (database) | Free (about 0.5 GB storage) | US$0 |
| Firebase Hosting (frontend) and Firebase Auth (sign-in) | Spark (free) | US$0 |
| Gmail API | free | US$0 |
| GitHub Actions (CI/CD) | free minutes (unlimited for public repositories) | US$0 |
| Gemini | free tier of an AI Studio key with **no billing enabled** | US$0 |

What the free plans mean in practice:

- **The API sleeps after about 15 minutes without traffic.** The first request after that takes roughly 30–60 seconds while it wakes up; after that it is normal speed. The website itself (Firebase Hosting) never sleeps, so pages open immediately and show a loading state while the API wakes.
- **No disk is needed.** Resume files are kept in the database only while they are processed, then deleted (see "Data kept" below). The database therefore grows only by small text records, so 0.5 GB lasts a long time.
- **Migrations run when the container starts.** Free services have no pre-deploy step.
- **Gemini free tier:** requests per minute and per day are limited, so on a busy day some resumes wait until the next sync. Google may also use free-tier requests (which contain resume text) to improve its products. Decide whether that is acceptable for your candidates; enabling billing on the key removes that, but costs money.
- **Gmail is only checked when HR presses Sync.** There is no background scheduler, which also keeps usage free.
- **Backups:** Neon's free plan can restore recent history only. Download your own backup now and then (see "Backups").

### Data kept

| Data | Kept? |
|---|---|
| Original resume files (PDF/DOCX) | Only while processing. Deleted once extraction and every ATS evaluation are finished (or out of retries). |
| Extracted summary: name, email, phone, skills, experience, education | Yes, the workflow needs it. |
| ATS scores and evaluation notes, assessments, offers | Yes. |
| Full resume sections | No. |
| Email bodies | No, used only during classification. |
| Emails that are not job applications | Only the Gmail id, so they are never processed twice. Sender, subject and AI notes are removed. |

The cleanup runs at the end of every Gmail sync (`backend/app/data_retention.py`).

## One-time setup

### 1. Google OAuth (Gmail): publish the app

While the OAuth consent screen is in **Testing** status, Google expires refresh tokens after **7 days**. When that happens, Gmail sync starts failing with `invalid_grant: Token has been expired or revoked`.

1. In Google Cloud Console, open **APIs & Services → OAuth consent screen**, then **Publish app** (status *In production*).
   Gmail read and send are *restricted* scopes. An unverified production app still works for your own mailbox: you click through an "unverified app" warning once. Going through Google's verification is only needed if other organisations will connect their mailboxes.
2. Under **Credentials → OAuth client**, add this production redirect URI:
   `https://<your-render-service>.onrender.com/api/v1/gmail/oauth/callback`

### 2. Firebase

1. Under **Authentication → Settings → Authorized domains**, add `<project-id>.web.app` and `<project-id>.firebaseapp.com`.
2. Create a service account that can deploy Hosting. Either run `npx firebase init hosting:github` once, or create a key with the **Firebase Hosting Admin** role in Google Cloud IAM. Its JSON becomes the GitHub secret `FIREBASE_SERVICE_ACCOUNT`.
3. The Admin SDK key the backend already uses (`backend/secrets/firebase-service-account.json`) becomes the Render secret `FIREBASE_SERVICE_ACCOUNT_JSON`.

### 3. Neon (database)

1. Sign up at neon.tech on the **Free** plan and create a project. Pick the region closest to your Render region (for Singapore: *AWS Asia Pacific (Singapore)*). Choose PostgreSQL 18 if it is offered, otherwise the newest version.
2. Copy the connection string (**Connection details**, pooled or direct, both work). It looks like
   `postgresql://user:password@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
   It becomes the Render secret `DATABASE_URL`. The app converts it to the right driver itself.

**Moving existing data (optional).** Restore your local backup into Neon:

```powershell
pg_restore --no-owner --no-acl -d "<neon connection string>" talentorbit_before_upgrade.dump
```

The next start of the API brings the schema to the latest migration.

### 4. Render (API)

1. **New → Blueprint**, choose the GitHub repository. Render reads `render.yaml` and creates `talentorbit-api`: Docker, **Free** plan, Singapore.
2. Fill in the secret values when prompted:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Neon connection string |
| `FRONTEND_URL` | `https://<project-id>.web.app` |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | entire Admin SDK JSON |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | OAuth client |
| `GOOGLE_REDIRECT_URI` | `https://<service>.onrender.com/api/v1/gmail/oauth/callback` |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | Fernet key (README §5). **Keep it stable**: changing it invalidates stored Gmail tokens. |
| `GEMINI_API_KEY` | Gemini key from Google AI Studio, on a project **without billing** |

3. In the service settings, open **Deploy Hook** and copy the URL. It becomes the GitHub secret `RENDER_DEPLOY_HOOK_URL`.
4. Create the first administrator once, after that person has signed in to the live app. Free services have no Shell, so run it from your computer against Neon:

```powershell
cd backend
$env:DATABASE_URL = "<neon connection string>"
.\.venv\Scripts\python scripts\bootstrap_admin.py --email you@example.com --confirm
Remove-Item Env:DATABASE_URL
```

### 5. GitHub

On the repository, open **Settings → Secrets and variables → Actions**.

Secrets:

| Name | Value |
|---|---|
| `RENDER_DEPLOY_HOOK_URL` | from Render |
| `FIREBASE_SERVICE_ACCOUNT` | Hosting deployer JSON |

Variables (these are public values that end up in the browser bundle):

| Name | Value |
|---|---|
| `VITE_API_BASE_URL` | `https://<service>.onrender.com` |
| `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_APP_ID` | from Firebase web config |

Finally, add the variable `DEPLOY_ENABLED` with the value `true`. Until it exists, the Deploy workflow is skipped (CI still runs on every push), so nothing half-configured goes live.

Optional: under **Settings → Environments → production**, add required reviewers if you want to approve each release manually. Also add a branch protection rule on `main` requiring the CI checks to pass.

## Day-to-day

- Open a pull request. CI runs every check, but nothing deploys.
- Merge or push to `main`. CI runs, then the Deploy workflow updates the API and the frontend.
- Watch progress under **Actions → Deploy**. The last step smoke-tests the live API and site.
- Roll back by reverting the commit on `main`, which redeploys the previous version. Render also has **Rollback** on earlier deploys. Database migrations are additive; restoring old data needs a backup.

## Backups

Neon's free plan keeps only a short restore history, so take your own copy regularly:

```powershell
pg_dump -Fc -d "<neon connection string>" -f talentorbit_$(Get-Date -Format yyyyMMdd).dump
```

## Running the pipeline's checks locally

```powershell
cd backend; .\.venv\Scripts\python -m pytest -q
cd ..\frontend; npm run lint; npm test; npm run build
docker run -d --rm --name talentorbit-e2e-db -e POSTGRES_USER=e2e -e POSTGRES_PASSWORD=e2e -e POSTGRES_DB=talentorbit_e2e -p 127.0.0.1:55434:5432 postgres:18-alpine
npm run test:e2e
docker build -f ..\backend\Dockerfile -t talentorbit-api ..
```
