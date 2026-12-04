"""Explicit schema upgrades, SQLite backups and scoped telemetry retention."""

import argparse
import sqlite3
from datetime import timedelta
from pathlib import Path
from sqlalchemy import inspect, select
from alembic import command
from alembic.config import Config
from backend.core.config import settings
from backend.core.time import utcnow
from backend.db.database import engine, SessionLocal
from backend.models.models import Interaction, FeedbackSignal

ROOT = Path(__file__).resolve().parents[1]


def backup_sqlite(destination=None):
    if engine.dialect.name != "sqlite":
        raise ValueError("Use pg_dump for PostgreSQL; see operations documentation")
    source = Path(engine.url.database).resolve()
    if not source.is_file():
        raise ValueError("No database exists to back up")
    target = (
        Path(destination)
        if destination
        else ROOT / "backups" / f"apis-{utcnow().strftime('%Y%m%dT%H%M%S%fZ')}.sqlite"
    )
    target = target.resolve()
    if target == source or target.exists():
        raise ValueError("Backup destination must be a new file")
    target.parent.mkdir(parents=True, exist_ok=True)
    with (
        sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True) as original,
        sqlite3.connect(target) as copy,
    ):
        original.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Backup integrity check failed")
    return target


def migrate(adopt_legacy=False):
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if tables and engine.dialect.name == "sqlite":
        backup_sqlite()
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    if tables and "alembic_version" not in tables:
        if not adopt_legacy:
            raise ValueError(
                "Unversioned database: run migrate --adopt-legacy after reviewing the backup and legacy schema"
            )
        core = {
            "prompt_namespaces": {"id", "name", "constraints", "iteration_policy"},
            "prompt_versions": {"id", "namespace_id", "version_string", "content", "status"},
            "interactions": {
                "id",
                "namespace_id",
                "prompt_version_id",
                "user_query",
                "ai_response",
            },
            "feedback_signals": {"id", "interaction_id", "signal_type", "weight", "is_adversarial"},
            "quality_patterns": {"id", "namespace_id", "prompt_version_id", "status"},
            "iteration_jobs": {"id", "namespace_id", "prompt_version_id", "status"},
            "evaluation_runs": {"id", "namespace_id", "active_version_id", "candidate_version_id"},
            "failure_memories": {"id", "namespace_id", "failed_pattern", "attempted_fix", "reason"},
            "prompt_deployments": {
                "id",
                "namespace_id",
                "prompt_version_id",
                "deployment_state",
                "rollout_percentage",
            },
            "drift_alerts": {"id", "namespace_id", "drift_type", "resolved"},
        }
        if not core.keys() <= tables:
            raise ValueError("Unrecognized legacy schema; automatic adoption refused")
        for table in core:
            columns = {c["name"] for c in inspector.get_columns(table)}
            if not core[table] <= columns:
                raise ValueError(f"Unrecognized legacy table shape: {table}")
        command.stamp(config, "9ab7c33e8357")
    command.upgrade(config, "head")
    command.check(config)
    with engine.connect() as connection:
        if (
            engine.dialect.name == "sqlite"
            and connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        ):
            raise ValueError("Foreign-key integrity check failed")


def purge(retention_days=None):
    days = settings.INTERACTION_RETENTION_DAYS if retention_days is None else retention_days
    if days < 1:
        raise ValueError("Retention must be positive")
    with SessionLocal() as db:
        ids = select(Interaction.id).where(Interaction.created_at < utcnow() - timedelta(days=days))
        feedback = (
            db.query(FeedbackSignal)
            .filter(FeedbackSignal.interaction_id.in_(ids))
            .delete(synchronize_session=False)
        )
        interactions = (
            db.query(Interaction)
            .filter(Interaction.created_at < utcnow() - timedelta(days=days))
            .delete(synchronize_session=False)
        )
        db.commit()
    return {
        "interactions_deleted": interactions,
        "feedback_deleted": feedback,
        "retention_days": days,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    migrate_parser = sub.add_parser("migrate")
    migrate_parser.add_argument("--adopt-legacy", action="store_true")
    backup_parser = sub.add_parser("backup")
    backup_parser.add_argument("--output", type=Path)
    purge_parser = sub.add_parser("purge")
    purge_parser.add_argument("--days", type=int)
    args = parser.parse_args()
    if args.action == "migrate":
        migrate(args.adopt_legacy)
    elif args.action == "backup":
        print(backup_sqlite(args.output))
    else:
        print(purge(args.days))


if __name__ == "__main__":
    main()
