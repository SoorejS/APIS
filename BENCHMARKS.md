# Evaluation and benchmark evidence

Historical files under `backend/data` and earlier research documents contain simulated results and unsupported human-study claims. Their filenames, including “real_llm”, do not establish provenance. See `backend/data/PROVENANCE.json`. Those files are retained as historical fixtures and are not used as live dashboard measurements or production promotion evidence.

Production benchmark cases require structured, reviewed assertions: exact text, full JSON schema, typed tool arguments, explicit required/forbidden text or a supported boundary assertion. Cases are executed through the configured provider. Empty suites, unreviewed cases, mismatched namespaces, simulated execution and unavailable providers cannot pass a gate. Results include recorded per-case outputs and reasons.

The optimizer requires a positive benchmark improvement, equal nonempty denominators, no paired-case regression, and no holdout or hard-negative loss. The hierarchical rank shown to clients follows the same quality-first ordering used for selection. A selected candidate enters observed canary rollout. Sample limits are operational safeguards; statistical significance is not implied by passing these gates.

Holdout versions are immutable and content hashed. Queries must be unique. Candidate generation receives failure summaries, parent prompt and canonical constraints, without registered benchmark/holdout cases. A holdout used in ranking is a validation set. Claims about generalization require a separate final test set, including its own baseline execution. Exact query separation alone does not prove semantic independence.

The paired research protocol records both arms on validation and a disjoint final test set, raw outputs, model/request metadata, evaluator version, hashes, counts, Wilson intervals, McNemar results and paired bootstrap intervals. It does not synthesize human scores or financial costs. Human reviewer packets come from actual recorded provider outputs, randomize treatment assignment and store allocation separately. No human study has been established by this remediation.

Use [REPRODUCIBILITY.md](REPRODUCIBILITY.md) for commands. Live execution incurs provider usage and requires an explicit `--live` flag. Simulation mode is clearly labeled and cannot deploy prompts. No documented fixed score is an expected production outcome.
