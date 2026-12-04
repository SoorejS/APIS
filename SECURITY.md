# Security

Application APIs require bearer credentials. Use strong keys, namespace restrictions and separate roles. The administrative key is for trusted services. Dashboard sign-in requires verified Google email, an explicit operator allowlist and a strong independent session secret. Credentials are server-only. Production CORS permits explicit configured origins.

The application enforces request budgets, bounded inference, redacted errors and metadata-only request logs. Feedback is deduplicated and trust weighted. Evaluation failures are inconclusive and cannot approve rollout. These controls do not replace secure deployment, access reviews, provider billing caps, independent evaluation or incident response.

Do not commit `.env`, OAuth credentials, API keys, user telemetry or backups. Existing historical database fixtures are excluded from container builds; do not use them for deployment. Report security issues privately to the repository maintainer through the repository hosting platform's security reporting facilities when available. Do not include credentials or user content in public issues.

Before release, run current dependency audits and the isolated tests, review configured model availability, test database migrations/backups on the target engine and verify Google OAuth/allowlist behavior with real accounts. See [operations](docs/OPERATIONS.md) for credential rotation and monitoring.
