# Contributing

Use Python 3.13 and Node 24. Install `backend/requirements-dev.txt` and run dashboard `npm ci`. Never point tests, demo seeds or verification scripts at an application database. Backend tests enforce a disposable database and blank provider credentials; provider transport tests use controlled responses.

Run `python -m pytest backend/tests`, `python -m compileall -q backend alembic`, and dashboard `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`. Run dependency audits when dependencies change. Keep runtime dependency pins and dashboard lockfile current. The small native glob adapter is a scoped compatibility replacement for the vulnerable fast-glob chain in Next's lint plugin; its API contract has a test.

Schema changes require an explicit Alembic migration, a clean schema diff and populated upgrade tests. Preserve legacy rows or stop with an actionable preflight error. Do not add production `create_all`, mock-success fallbacks, constant quality measurements or alternate promotion bypasses. Record model execution evidence and preserve canonical constraints.

Dashboards must render missing data honestly, use typed API contracts and display failed jobs. Review `dashboard/AGENTS.md` and bundled framework documentation before changes. Keep simulations isolated and explicitly labeled. Do not publish empirical or human-study claims without independently reviewed primary evidence.
