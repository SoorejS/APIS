"""Create a NEW isolated demo database. Existing databases are never cleared or modified."""

import argparse
import json
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from backend.db.database import Base
from backend.models.models import (
    PromptNamespace,
    PromptVersion,
    BenchmarkSuite,
    LivingBenchmarkCase,
    FailurePattern,
)


def seed_data(database_path):
    path = Path(database_path).resolve()
    if not path.name.endswith("demo.db") or path.exists():
        raise ValueError("Choose a new file ending in demo.db; existing files are never seeded")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb"):
        pass
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            ns = PromptNamespace(
                name="demo-support",
                description="SIMULATION ONLY: isolated demonstration database",
                constraints={"must_preserve": ["Never invent prices"]},
                iteration_policy={"provider": "openai", "autonomous_enabled": False},
            )
            db.add(ns)
            db.flush()
            db.add(
                PromptVersion(
                    namespace_id=ns.id,
                    version_string="demo-v1",
                    content="Explain support policies accurately.",
                    status="active",
                )
            )
            pattern = FailurePattern(
                namespace_id=ns.id,
                title="Demonstration: missing order IDs",
                diagnosis="Synthetic example only; no production inference",
                category="tool_selection",
                is_demo=True,
            )
            suite = BenchmarkSuite(namespace_id=ns.id, version_number=1, is_demo=True, case_count=1)
            db.add_all([pattern, suite])
            db.flush()
            db.add(
                LivingBenchmarkCase(
                    namespace_id=ns.id,
                    suite_id=suite.id,
                    pattern_id=pattern.id,
                    archetype="regression",
                    input_prompt="Track #123 and #456",
                    expected_output_criteria=json.dumps(
                        {"category": "multi_entity", "order_ids": ["123", "456"]}
                    ),
                    assertion_type="tool_call_match",
                    is_demo=True,
                    is_validated=False,
                    source="isolated_demo",
                )
            )
            db.commit()
    finally:
        engine.dispose()
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    args = parser.parse_args()
    print(
        f"Created isolated demo at {seed_data(args.database)}. Configure DATABASE_URL explicitly to inspect it."
    )


if __name__ == "__main__":
    main()
