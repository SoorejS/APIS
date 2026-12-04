# Quickstart

Use Python 3.13 and Node 24. Commands run from the repository root unless stated otherwise.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put a newly generated value in `APIS_API_KEY`; generate a separate value for dashboard `NEXTAUTH_SECRET`. Keep them private. Set `DATABASE_URL=sqlite:///./local-apis.db` for local use, or configure PostgreSQL. Configure the provider keys and model names you intend to use. Missing keys produce explicit unavailable results.

```powershell
python -m backend.manage migrate
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In a second activated terminal run `python -m backend.worker`. The API does not run background model work inside its process. `/health` reports liveness; authenticated `/ready` verifies the database migration revision.

Existing unversioned databases from older `create_all` installations require `python -m backend.manage migrate --adopt-legacy`. SQLite migration first creates an integrity-checked backup in `backups/`. Reconcile duplicate active prompts, duplicate version names, multiple live canaries or invalid ranges if migration preflight reports them. It never deletes conflicting rows automatically. Review and test the upgrade on a copy before upgrading an important database.

Dashboard setup:

```powershell
Set-Location dashboard
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm ci
npm run dev
```

Set `APIS_BACKEND_URL=http://127.0.0.1:8000`, the same backend `APIS_API_KEY`, a separate strong `NEXTAUTH_SECRET`, `NEXTAUTH_URL=http://localhost:3000`, Google OAuth client ID/secret, and comma-separated `APIS_OPERATOR_EMAILS`. Register `http://localhost:3000/api/auth/callback/google` as the local OAuth callback. Only verified, allowlisted Google email addresses may sign in. None of these secrets use a `NEXT_PUBLIC_` variable.

Open the dashboard and use **Prompt Evolution → Set up an application** to create the namespace, required constraints and initial active prompt. Runtime no longer silently creates applications or substitutes mock responses. Later prompt changes require evaluation and observed canary rollout. Send requests to `/api/v1/runtime/generate` with `Authorization: Bearer <credential>` and JSON `{ "namespace": "your-name", "query": "your question", "session_id": "stable-session-id" }`.

For optimization, collect feedback, run failure analysis, review generated assertions in Living Benchmarks, register a versioned holdout in Optimize and start a cycle. The selected candidate starts at 10%; it does not become immediately active. Observe progress in Canary and job results in Optimize/Results.

Optional demo: `python -m backend.scripts.seed_demo_data --database ./isolated-demo.db`. This requires a new file ending in `demo.db`. Existing databases are never cleared. Demo benchmark rows remain excluded from production evaluation.

Container deployment: set a strong `POSTGRES_PASSWORD`, production API key and provider configuration in `.env`, then run `docker compose up --build -d`. Compose runs PostgreSQL, migrations, API and worker. Redis is not used. See [operations](docs/OPERATIONS.md) before deployment.

## Upgrade an existing installation

1. Keep the existing environment files and compare them with both `.env.example` templates. Use Python 3.13 and Node 24. Install the pinned backend dependencies and run `npm ci` in `dashboard`. Replace any explicit `GEMINI_MODEL=gemini-2.0-flash` setting with `gemini-3.6-flash` or another supported model available to your project. See [Google's model retirement schedule](https://aistudio.google.com/docs/deprecations#gemini-2.0-models).
2. Stop the API and worker, confirm the configured database, and back it up. Rehearse `python -m backend.manage migrate` on a copy. Use `--adopt-legacy` only for a recognized database created before Alembic versioning. Alembic head is `c16318572c1e`.
3. Apply the migration to the intended database, then restart the API and worker and rebuild/restart the dashboard. Check authenticated `/ready`, Google sign-in, a real model request, and a completed worker job in the target environment.
4. Add bearer authorization and stable session IDs to existing runtime clients. Rebuild the evaluation baseline from fresh observations and reviewed cases before starting a new canary. The migration preserves older records as unverified history, and the initial-activation endpoint serves new namespaces only.
