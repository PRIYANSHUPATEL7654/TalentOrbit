# Deploying TalentOrbit (Render + Firebase Hosting, GitHub Actions)

The target setup:

```
GitHub (main) ──push──▶ CI (tests, migrations, E2E, image build)
                          │ success
                          ▼
                      Deploy workflow
                          ├─▶ Render deploy hook → API container (migrations run in pre-deploy)
                          │     wait until /health reports the new commit
                          └─▶ Firebase Hosting (frontend PWA, live channel)
```

Every push to `main` that passes CI goes live automatically. The API is updated first, and the frontend only after the new API is serving. A failing CI run deploys nothing.

## Cost

Prices were current when this was written, so check before you sign up.

| Item | Plan | Approx. |
|---|---|---|
| Render web service | Starter | ~US$7/month |
| Render PostgreSQL | basic-256mb | ~US$6/month |
| Render disk (resumes) | 1 GB | ~US$0.25/month |
| Firebase Hosting | Spark (free) | US$0 |
| GitHub Actions | free minutes for public repos, 2,000 min/month for private | US$0 usually |
| Gemini | pay per use | depends on volume |

The paid Render plans are required, for three reasons:

- Pre-deploy commands, which run the migrations, only work on paid plans.
- Persistent disks only work on paid plans.
- Free Postgres databases expire after 30 days.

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

### 3. Render

1. **New → Blueprint**, choose the GitHub repository. Render reads `render.yaml` and creates:
   - `talentorbit-api`: Docker, Starter, Singapore, a 1 GB disk at `/var/data`.
   - `talentorbit-db`: PostgreSQL 18. If Render does not offer 18 yet, set `postgresMajorVersion: "17"`.
2. Fill in the secret values when prompted:

| Variable | Value |
|---|---|
| `FRONTEND_URL` | `https://<project-id>.web.app` |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | entire Admin SDK JSON |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | OAuth client |
| `GOOGLE_REDIRECT_URI` | `https://<service>.onrender.com/api/v1/gmail/oauth/callback` |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | Fernet key (README §5). **Keep it stable**: changing it invalidates stored Gmail tokens. |
| `GEMINI_API_KEY` | Gemini key |

3. In the service settings, open **Deploy Hook** and copy the URL. It becomes the GitHub secret `RENDER_DEPLOY_HOOK_URL`.
4. Create the first administrator once. In Render's **Shell**:
   `python scripts/bootstrap_admin.py --email you@example.com --confirm`
   Run it after that user has signed in to the app once.

**Moving existing data (optional).** Restore your local backup into Render's database. Use the *External Database URL* from the Render dashboard:

```powershell
pg_restore --no-owner --no-acl -d "<external database url>" talentorbit_before_upgrade.dump
```

The pre-deploy step then brings the schema to the latest migration.

### 4. GitHub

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

Optional: under **Settings → Environments → production**, add required reviewers if you want to approve each release manually. Also add a branch protection rule on `main` requiring the CI checks to pass.

## Day-to-day

- Open a pull request. CI runs every check, but nothing deploys.
- Merge or push to `main`. CI runs, then the Deploy workflow updates the API and the frontend.
- Watch progress under **Actions → Deploy**. The last step smoke-tests the live API and site.
- Roll back by reverting the commit on `main`, which redeploys the previous version. Render also has **Rollback** on earlier deploys. Database migrations are additive, but restoring old data needs a database backup; Render takes daily backups on paid plans.

## Running the pipeline's checks locally

```powershell
cd backend; .\.venv\Scripts\python -m pytest -q
cd ..\frontend; npm run lint; npm test; npm run build
docker run -d --rm --name talentorbit-e2e-db -e POSTGRES_USER=e2e -e POSTGRES_PASSWORD=e2e -e POSTGRES_DB=talentorbit_e2e -p 127.0.0.1:55434:5432 postgres:18-alpine
npm run test:e2e
docker build -f ..\backend\Dockerfile -t talentorbit-api ..
```
