# Architecture

The browser calls the Next.js server proxy. Verified Google sign-in and an explicit email allowlist protect the dashboard; the proxy supplies the backend service credential and a hashed operator identity. FastAPI separately authenticates every application endpoint, checks roles, applies namespace restrictions and enforces persisted request budgets.

Runtime selects the active prompt or a stable session bucket in an observed canary. A compiler combines canonical namespace constraints and active immutable constraint rows into the trusted system message, with user query and context in a separate message. Actual provider execution records success or failure, selected model, attempts, usage when available, prompt hash, request ID and latency. Unknown providers and missing credentials fail explicitly.

Feedback is authenticated, enum constrained and idempotent per actor/interaction/type. Consumers deduplicate interactions, honor weight and exclude adversarial observations. These controls reduce replay amplification; they are not a guarantee against collusion among authorized identities.

The control path is persisted: feedback → policy → iteration job → candidate version → paired evaluation → 10% canary → observation → 25% → 50% → activation or rollback. Automatic iteration is opt-in. An alternative optimizer evaluates reviewed benchmark outputs, then registered holdout outputs, ranks eligible candidates and materializes its winner as a runtime prompt version through the same canary service. Initial activation is the only direct activation path.

`DurableTask` is a SQL-backed queue. Workers claim jobs with an atomic conditional update, renewable leases and bounded retries. A lease fence rejects stale-worker writes. Completed analysis/evaluation/optimization work is reusable after a worker restart. Job requests support idempotency where exposed. The worker reconciles drift, quality patterns and canary state every minute. Run it as a supervised process.

SQLAlchemy sessions enforce namespace scoping for API reads/writes; worker sessions deliberately run as trusted internal services and validate linked resource namespaces. Database constraints enforce one active prompt, unique version names, one live canary, bounded rollout/feedback ranges and unique votes. Alembic manages schema; production startup never calls `create_all`.

Failure clustering uses stable lexical word/bigram features with HDBSCAN. It is not a neural semantic embedding model. Generated diagnoses are model judgments; their confidence values are not calibrated empirical probabilities. Generated benchmark assertions remain drafts until reviewed. Registered datasets and reviewed cases are immutable through the application.

Observed metrics expose missing data as null. Cost remains unknown when the provider supplies no monetary measurement. Request logs contain metadata, not prompt contents. Evaluation evidence contains model outputs and must be treated as sensitive retained application data. See [operations](docs/OPERATIONS.md) for backups, retention and monitoring.

Evaluation reduces risk but cannot prove general correctness. Holdout data used to select candidates is validation data; final claims require a separate test set that was not used for selection. Authenticated user review is a quality signal, not ground-truth factual correctness. Provider and PostgreSQL deployment checks must be performed in the actual target environment.
