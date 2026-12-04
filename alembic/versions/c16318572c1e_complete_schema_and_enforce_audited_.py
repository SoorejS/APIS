"""complete schema and enforce audited lifecycle invariants

Revision ID: c16318572c1e
Revises: 9ab7c33e8357
Create Date: 2026-10-09 14:18:53.338578

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c16318572c1e"
down_revision: Union[str, Sequence[str], None] = "9ab7c33e8357"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _create_table(name, *items):
    """Adopt the seven legacy create_all tables without losing their rows."""
    inspector = sa.inspect(op.get_bind())
    if name not in inspector.get_table_names():
        return op.create_table(name, *items)
    existing = {c["name"]: c for c in inspector.get_columns(name)}
    for column in (c for c in items if isinstance(c, sa.Column)):
        if column.name not in existing:
            if not column.nullable and column.server_default is None:
                raise RuntimeError(
                    f"Legacy table {name} has an unsupported missing column {column.name}"
                )
            op.add_column(name, column)
        elif column.nullable and not existing[column.name]["nullable"]:
            with op.batch_alter_table(name) as batch:
                batch.alter_column(column.name, nullable=True, existing_type=column.type)


def _preflight():
    connection = op.get_bind()
    checks = [
        "SELECT namespace_id FROM prompt_versions GROUP BY namespace_id,version_string HAVING COUNT(*)>1",
        "SELECT namespace_id FROM prompt_versions WHERE status='active' GROUP BY namespace_id HAVING COUNT(*)>1",
        "SELECT namespace_id FROM prompt_deployments WHERE deployment_state IN ('canary_10','canary_25','canary_50') GROUP BY namespace_id HAVING COUNT(*)>1",
        "SELECT id FROM prompt_deployments WHERE rollout_percentage<0 OR rollout_percentage>100",
        "SELECT id FROM feedback_signals WHERE weight<0 OR weight>1",
    ]
    for query in checks:
        if connection.execute(sa.text(query)).first():
            raise RuntimeError(
                "Lifecycle invariant violated in legacy data; reconcile duplicate versions/active prompts/canaries or invalid ranges before upgrading. No rows were deleted."
            )


def upgrade() -> None:
    """Upgrade schema."""
    _preflight()
    if op.get_bind().dialect.name == "sqlite":
        inspector = sa.inspect(op.get_bind())
        for table in inspector.get_table_names():
            columns = [
                c
                for c in inspector.get_columns(table)
                if "now()" in str(c.get("default", "")).lower()
            ]
            if columns:
                with op.batch_alter_table(table) as batch:
                    for column in columns:
                        batch.alter_column(
                            column["name"],
                            server_default=sa.text("CURRENT_TIMESTAMP"),
                            existing_type=column["type"],
                        )
    _create_table(
        "rate_limit_buckets",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    with op.batch_alter_table("rate_limit_buckets", schema=None) as batch_op:
        if "ix_rate_limit_buckets_expires_at" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("rate_limit_buckets")
        }:
            batch_op.create_index(
                batch_op.f("ix_rate_limit_buckets_expires_at"), ["expires_at"], unique=False
            )

    _create_table(
        "analysis_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_hash", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("eligible_interactions", sa.Integer(), nullable=False),
        sa.Column("embedded_count", sa.Integer(), nullable=False),
        sa.Column("noise_count", sa.Integer(), nullable=False),
        sa.Column("valid_clusters", sa.Integer(), nullable=False),
        sa.Column("tests_generated", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("window_days", sa.Integer(), server_default="14", nullable=False),
        sa.Column("min_failures", sa.Integer(), server_default="5", nullable=False),
        sa.Column("is_demo", sa.Boolean(), server_default=sa.text("(false)"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("analysis_jobs", schema=None) as batch_op:
        if "ix_analysis_jobs_idempotency_hash" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("analysis_jobs")
        }:
            batch_op.create_index(
                batch_op.f("ix_analysis_jobs_idempotency_hash"), ["idempotency_hash"], unique=False
            )

    _create_table(
        "benchmark_suites",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("idempotency_hash", sa.String(length=128), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_hash"),
    )
    _create_table(
        "durable_tasks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.String(length=64), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    with op.batch_alter_table("durable_tasks", schema=None) as batch_op:
        if "ix_durable_tasks_namespace_id" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("durable_tasks")
        }:
            batch_op.create_index(
                batch_op.f("ix_durable_tasks_namespace_id"), ["namespace_id"], unique=False
            )
        if "ix_durable_tasks_status" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("durable_tasks")
        }:
            batch_op.create_index(batch_op.f("ix_durable_tasks_status"), ["status"], unique=False)

    _create_table(
        "evaluation_datasets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.String(length=100), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("cases", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("namespace_id", "version", name="uq_dataset_namespace_version"),
    )
    with op.batch_alter_table("evaluation_datasets", schema=None) as batch_op:
        if "ix_evaluation_datasets_namespace_id" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("evaluation_datasets")
        }:
            batch_op.create_index(
                batch_op.f("ix_evaluation_datasets_namespace_id"), ["namespace_id"], unique=False
            )

    _create_table(
        "immutable_constraints",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("constraint_text", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    _create_table(
        "failure_patterns",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("diagnosis", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("severity", sa.String(length=50), nullable=False),
        sa.Column("interaction_count", sa.Integer(), nullable=False),
        sa.Column("recurrence_rate", sa.Float(), nullable=False),
        sa.Column("recurrence_trend", sa.Float(), nullable=False),
        sa.Column("cluster_confidence", sa.Float(), nullable=False),
        sa.Column("cluster_cohesion", sa.Float(), nullable=False),
        sa.Column("diagnosis_confidence", sa.Float(), nullable=False),
        sa.Column("exemplar_interaction_ids", sa.JSON(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["analysis_jobs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    _create_table(
        "optimization_experiments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("parent_configuration_id", sa.UUID(), nullable=False),
        sa.Column("benchmark_suite_id", sa.UUID(), nullable=False),
        sa.Column("holdout_version", sa.String(length=50), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("ranking_policy", sa.String(length=50), nullable=False),
        sa.Column("promotion_thresholds", sa.JSON(), nullable=True),
        sa.Column("selected_candidate_id", sa.UUID(), nullable=True),
        sa.Column("baseline_benchmark_passed", sa.Integer(), nullable=False),
        sa.Column("baseline_benchmark_total", sa.Integer(), nullable=False),
        sa.Column("baseline_holdout_passed", sa.Integer(), nullable=False),
        sa.Column("baseline_holdout_total", sa.Integer(), nullable=False),
        sa.Column("best_candidate_score", sa.Float(), nullable=False),
        sa.Column("improvement_delta", sa.Float(), nullable=False),
        sa.Column("total_cost", sa.Float(), nullable=True),
        sa.Column("total_latency_ms", sa.Integer(), nullable=False),
        sa.Column("idempotency_hash", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("evaluation_evidence", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["benchmark_suite_id"],
            ["benchmark_suites.id"],
        ),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.ForeignKeyConstraint(
            ["parent_configuration_id"],
            ["prompt_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("optimization_experiments", schema=None) as batch_op:
        if "ix_optimization_experiments_idempotency_hash" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("optimization_experiments")
        }:
            batch_op.create_index(
                batch_op.f("ix_optimization_experiments_idempotency_hash"),
                ["idempotency_hash"],
                unique=False,
            )

    _create_table(
        "candidate_configurations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("experiment_id", sa.UUID(), nullable=False),
        sa.Column("parent_configuration_id", sa.UUID(), nullable=False),
        sa.Column("prompt_content", sa.Text(), nullable=False),
        sa.Column("hypothesis", sa.Text(), nullable=False),
        sa.Column("target_failure_patterns", sa.JSON(), nullable=True),
        sa.Column("proposed_change", sa.Text(), nullable=False),
        sa.Column("expected_effect", sa.Text(), nullable=False),
        sa.Column("potential_risk", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("benchmark_passed", sa.Integer(), nullable=False),
        sa.Column("benchmark_total", sa.Integer(), nullable=False),
        sa.Column("benchmark_score", sa.Float(), nullable=False),
        sa.Column("regression_score", sa.Float(), nullable=False),
        sa.Column("edge_case_score", sa.Float(), nullable=False),
        sa.Column("hard_negative_score", sa.Float(), nullable=False),
        sa.Column("holdout_passed", sa.Integer(), nullable=True),
        sa.Column("holdout_total", sa.Integer(), nullable=True),
        sa.Column("holdout_score", sa.Float(), nullable=True),
        sa.Column("baseline_latency_ms", sa.Integer(), nullable=False),
        sa.Column("candidate_latency_ms", sa.Integer(), nullable=False),
        sa.Column("baseline_token_cost", sa.Float(), nullable=True),
        sa.Column("candidate_token_cost", sa.Float(), nullable=True),
        sa.Column("efficiency_score", sa.Float(), nullable=False),
        sa.Column("ranking_score", sa.Float(), nullable=False),
        sa.Column("rejection_stage", sa.String(length=50), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("evaluation_evidence", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["experiment_id"],
            ["optimization_experiments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["parent_configuration_id"],
            ["prompt_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    _create_table(
        "living_benchmark_cases",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("suite_id", sa.UUID(), nullable=False),
        sa.Column("pattern_id", sa.UUID(), nullable=True),
        sa.Column("namespace_id", sa.UUID(), nullable=False),
        sa.Column("archetype", sa.String(length=50), nullable=False),
        sa.Column("input_prompt", sa.Text(), nullable=False),
        sa.Column("expected_output_criteria", sa.Text(), nullable=False),
        sa.Column("negative_constraint", sa.Text(), nullable=True),
        sa.Column("assertion_type", sa.String(length=50), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=True),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("is_validated", sa.Boolean(), nullable=False),
        sa.Column("validation_confidence", sa.Float(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["namespace_id"],
            ["prompt_namespaces.id"],
        ),
        sa.ForeignKeyConstraint(
            ["pattern_id"],
            ["failure_patterns.id"],
        ),
        sa.ForeignKeyConstraint(
            ["suite_id"],
            ["benchmark_suites.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("feedback_signals", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("actor_id", sa.String(length=100), server_default="legacy", nullable=False)
        )
    op.execute(sa.text("UPDATE feedback_signals SET actor_id = 'legacy:' || CAST(id AS VARCHAR)"))
    with op.batch_alter_table("feedback_signals", schema=None) as batch_op:
        batch_op.create_check_constraint("ck_feedback_weight", "weight >= 0 AND weight <= 1")
        batch_op.create_index("ix_feedback_interaction", ["interaction_id"], unique=False)
        batch_op.create_unique_constraint(
            "uq_feedback_vote", ["interaction_id", "actor_id", "signal_type"]
        )

    with op.batch_alter_table("interactions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("request_id", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column("status", sa.String(length=30), server_default="succeeded", nullable=False)
        )
        batch_op.add_column(sa.Column("model", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("prompt_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("input_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("output_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("cost", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("attempts", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "fallback_used", sa.Boolean(), server_default=sa.text("(false)"), nullable=False
            )
        )
        batch_op.add_column(sa.Column("error_code", sa.String(length=100), nullable=True))
        batch_op.create_index(
            "ix_interactions_namespace_time", ["namespace_id", "created_at"], unique=False
        )
        if "ix_interactions_request_id" not in {
            i["name"] for i in sa.inspect(op.get_bind()).get_indexes("interactions")
        }:
            batch_op.create_index(
                batch_op.f("ix_interactions_request_id"), ["request_id"], unique=False
            )
        batch_op.create_index(
            "ix_interactions_version_time", ["prompt_version_id", "created_at"], unique=False
        )

    with op.batch_alter_table("prompt_deployments", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "stage_started_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=True,
            )
        )
        batch_op.create_check_constraint(
            "ck_rollout_range", "rollout_percentage >= 0 AND rollout_percentage <= 100"
        )
        batch_op.create_index(
            "uq_namespace_live_canary",
            ["namespace_id"],
            unique=True,
            sqlite_where=sa.text("deployment_state IN ('canary_10','canary_25','canary_50')"),
            postgresql_where=sa.text("deployment_state IN ('canary_10','canary_25','canary_50')"),
        )

    with op.batch_alter_table("prompt_versions", schema=None) as batch_op:
        batch_op.create_unique_constraint(
            "uq_prompt_namespace_version", ["namespace_id", "version_string"]
        )
        batch_op.create_index(
            "uq_prompt_one_active",
            ["namespace_id"],
            unique=True,
            sqlite_where=sa.text("status = 'active'"),
            postgresql_where=sa.text("status = 'active'"),
        )

    # Earlier code stored simulated results without attributable execution evidence.
    # Preserve records, but quarantine them from live metrics and promotion.
    op.execute(sa.text("UPDATE interactions SET status='legacy_unverified'"))
    op.execute(
        sa.text(
            "UPDATE optimization_experiments SET status='legacy_unverified', error_message='Historical measurements lack attributable execution evidence'"
        )
    )
    op.execute(sa.text("UPDATE candidate_configurations SET status='legacy_unverified'"))
    for table in [
        "analysis_jobs",
        "failure_patterns",
        "benchmark_suites",
        "living_benchmark_cases",
    ]:
        op.execute(sa.text(f"UPDATE {table} SET is_demo=true"))
    op.execute(
        sa.text("UPDATE living_benchmark_cases SET is_validated=false, validation_confidence=0")
    )
    op.execute(
        sa.text(
            "UPDATE prompt_deployments SET deployment_state='legacy_unverified', rollout_percentage=0, rollback_reason='Historical deployment evidence is unverified; fresh evaluation is required'"
        )
    )
    op.execute(sa.text("UPDATE quality_patterns SET status='resolved'"))
    op.execute(sa.text("UPDATE drift_alerts SET resolved=true"))

    # ### end Alembic commands ###


def downgrade() -> None:
    """Downgrade schema."""
    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("prompt_versions", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_prompt_one_active",
            sqlite_where=sa.text("status = 'active'"),
            postgresql_where=sa.text("status = 'active'"),
        )
        batch_op.drop_constraint("uq_prompt_namespace_version", type_="unique")

    with op.batch_alter_table("prompt_deployments", schema=None) as batch_op:
        batch_op.drop_constraint("ck_rollout_range", type_="check")
        batch_op.drop_index(
            "uq_namespace_live_canary",
            sqlite_where=sa.text("deployment_state IN ('canary_10','canary_25','canary_50')"),
            postgresql_where=sa.text("deployment_state IN ('canary_10','canary_25','canary_50')"),
        )
        batch_op.drop_column("stage_started_at")

    with op.batch_alter_table("interactions", schema=None) as batch_op:
        batch_op.drop_index("ix_interactions_version_time")
        batch_op.drop_index(batch_op.f("ix_interactions_request_id"))
        batch_op.drop_index("ix_interactions_namespace_time")
        batch_op.drop_column("error_code")
        batch_op.drop_column("fallback_used")
        batch_op.drop_column("attempts")
        batch_op.drop_column("cost")
        batch_op.drop_column("output_tokens")
        batch_op.drop_column("input_tokens")
        batch_op.drop_column("prompt_hash")
        batch_op.drop_column("model")
        batch_op.drop_column("status")
        batch_op.drop_column("request_id")

    with op.batch_alter_table("feedback_signals", schema=None) as batch_op:
        batch_op.drop_constraint("ck_feedback_weight", type_="check")
        batch_op.drop_constraint("uq_feedback_vote", type_="unique")
        batch_op.drop_index("ix_feedback_interaction")
        batch_op.drop_column("actor_id")

    op.drop_table("living_benchmark_cases")
    op.drop_table("candidate_configurations")
    with op.batch_alter_table("optimization_experiments", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_optimization_experiments_idempotency_hash"))

    op.drop_table("optimization_experiments")
    op.drop_table("failure_patterns")
    op.drop_table("immutable_constraints")
    with op.batch_alter_table("evaluation_datasets", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_evaluation_datasets_namespace_id"))

    op.drop_table("evaluation_datasets")
    with op.batch_alter_table("durable_tasks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_durable_tasks_status"))
        batch_op.drop_index(batch_op.f("ix_durable_tasks_namespace_id"))

    op.drop_table("durable_tasks")
    op.drop_table("benchmark_suites")
    with op.batch_alter_table("analysis_jobs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_analysis_jobs_idempotency_hash"))

    op.drop_table("analysis_jobs")
    with op.batch_alter_table("rate_limit_buckets", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_rate_limit_buckets_expires_at"))

    op.drop_table("rate_limit_buckets")
    # ### end Alembic commands ###
