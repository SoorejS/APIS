"""Migration tests use subprocesses so configuration cannot leak from the application engine."""

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import pytest

ROOT = Path(__file__).resolve().parents[2]


def alembic(db_path, *arguments):
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_path.as_posix()}"}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("legacy_tables", [False, True])
def test_populated_upgrade_schema_and_preserved_feedback(tmp_path, legacy_tables):
    path = tmp_path / "migration.db"
    alembic(path, "upgrade", "9ab7c33e8357")
    with sqlite3.connect(path) as db:
        db.create_function("now", 0, lambda: "2026-10-09 00:00:00")
        db.execute(
            "INSERT INTO prompt_namespaces(id,name) VALUES('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','migrate')"
        )
        db.execute(
            "INSERT INTO prompt_versions(id,namespace_id,version_string,content,status) VALUES('bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','v1','safe','active')"
        )
        db.execute(
            "INSERT INTO interactions(id,namespace_id,prompt_version_id,user_query,ai_response) VALUES('cccccccccccccccccccccccccccccccc','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb','q','a')"
        )
        for key in ["dddddddddddddddddddddddddddddddd", "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"]:
            db.execute(
                "INSERT INTO feedback_signals(id,interaction_id,signal_type,weight,is_adversarial) VALUES(?,'cccccccccccccccccccccccccccccccc','thumbs_down',1,0)",
                (key,),
            )
    if legacy_tables:
        from sqlalchemy import create_engine
        from backend.db.database import Base

        names = [
            "analysis_jobs",
            "benchmark_suites",
            "immutable_constraints",
            "failure_patterns",
            "optimization_experiments",
            "candidate_configurations",
            "living_benchmark_cases",
        ]
        engine = create_engine(f"sqlite:///{path.as_posix()}")
        Base.metadata.create_all(engine, tables=[Base.metadata.tables[name] for name in names])
        engine.dispose()
    alembic(path, "upgrade", "head")
    alembic(path, "check")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT COUNT(*) FROM feedback_signals").fetchone()[0] == 2
        assert db.execute("SELECT status FROM interactions").fetchone()[0] == "legacy_unverified"
        assert len({row[0] for row in db.execute("SELECT actor_id FROM feedback_signals")}) == 2
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert {"durable_tasks", "evaluation_datasets", "candidate_configurations"} <= {
            r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    alembic(path, "downgrade", "9ab7c33e8357")
    alembic(path, "upgrade", "head")
    alembic(path, "check")
