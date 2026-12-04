# Reproducibility

Use Python 3.13 with the exact runtime pins in `backend/requirements.txt`; install test tools from `backend/requirements-dev.txt`. Use Node 24 and dashboard `npm ci`. CI runs isolated backend tests, populated SQLite migration upgrades/downgrades, dashboard lint/types/build, dependency audits and a separate PostgreSQL test job.

Create separate reviewed dataset documents with `{ "version": "name", "cases": [...], "sha256": "..." }`. Each case needs a unique query and explicit structured assertions. The hash is SHA-256 of `json.dumps(cases, sort_keys=True, ensure_ascii=False).encode()`. Each set needs at least five cases; use larger, domain-representative samples for empirical claims. Validation and final test queries must be disjoint. Review paraphrase, entity and template leakage independently.

Save baseline and preselected candidate prompt text in separate files. Run:

```bash
python -m backend.experiments.run_real_llm_experiment --baseline baseline.txt --candidate candidate.txt --validation validation.json --test-set final-test.json --output evidence/run-001.json --provider openai --live
python -m backend.experiments.reproduce_real_llm_experiment evidence/run-001.json
python -m backend.services.audit_engine --evidence evidence/run-001.json --output evidence/audit-001.json
python -m backend.experiments.human_eval evidence/run-001.json evidence/study-001
```

Use `--simulation` instead of `--live` only for a simulator exercise. Simulation evidence is explicitly labeled; it does not substantiate model performance. The historical score tables are not reproduction targets. Evidence paths are write-once; choose a new path per run.

Reconciliation recomputes assertions, counts, deltas and statistics from saved outputs and fails on discrepancies. It establishes arithmetic consistency, not that provider requests or human participation occurred. The audit reports unverifiable claims as inconclusive. Keep provider billing/request evidence independently. Share only `reviewer_packet.json` with reviewers; keep the private treatment allocation inaccessible to them. Collect independent ratings and compute agreement from actual records before claiming a human study.

Run local regression checks with `python -m pytest backend/tests`. Tests blank real credentials, use temporary database engines and mocked provider transports. Passing tests establishes behavior under those controlled conditions, not live provider availability, empirical model quality or deployment reliability.
