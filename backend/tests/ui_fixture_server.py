"""Disposable end-to-end fixture with explicitly mocked inference, never paid APIs."""

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
target = Path(os.environ["APIS_UI_FIXTURE_DIR"]).resolve()
if not target.is_relative_to(ROOT / ".test-artifacts"):
    raise RuntimeError("UI fixture must use the disposable test artifact directory")
database = target / "ui.sqlite"
if database.exists():
    raise RuntimeError("Refusing to reuse a fixture database")
os.environ.update(
    DATABASE_URL=f"sqlite:///{database.as_posix()}",
    ENVIRONMENT="test",
    APIS_SCOPED_KEYS="[]",
    OPENAI_API_KEY="",
    GEMINI_API_KEY="",
    ANTHROPIC_API_KEY="",
    REQUESTS_PER_MINUTE="10000",
)
from alembic import command
from alembic.config import Config

command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
from backend.main import app
from backend.db.database import SessionLocal
from backend.models.models import (
    PromptNamespace,
    PromptVersion,
    Interaction,
    FailurePattern,
    BenchmarkSuite,
    LivingBenchmarkCase,
    EvaluationDataset,
)
from backend.providers.execution import Generation
import backend.providers.registry as provider_module
from backend.providers.gemini import GeminiProvider
from backend.worker import run_once


async def fixture_complete(provider, system, user, **kwargs):
    return Generation(
        "correct" if "Improved" in system else "wrong",
        provider,
        "explicit-ui-test-fixture",
        12,
        input_tokens=20,
        output_tokens=1,
        request_id="ui-fixture",
    )


async def fixture_generate(request):
    payload = json.loads(request)
    count = int(re.search(r"exactly (\d+)", payload["task"])[1])
    return json.dumps(
        [
            {
                "prompt_content": f"Improved support instructions {i}",
                "hypothesis": f"UI fixture candidate {i}",
                "target_failure_patterns": [],
                "proposed_change": "Explicit test rule",
                "expected_effect": "Test assertion success",
                "potential_risk": "Mock inference does not establish model quality",
            }
            for i in range(count)
        ]
    )


provider_module.complete = fixture_complete
GeminiProvider.generate = staticmethod(fixture_generate)
with SessionLocal() as db:
    ns = PromptNamespace(
        name="audit-ui",
        constraints={"must_preserve": ["Never invent prices"]},
        iteration_policy={"provider": "openai", "autonomous_enabled": False},
    )
    db.add(ns)
    db.flush()
    active = PromptVersion(
        namespace_id=ns.id,
        version_string="v1",
        content="Baseline support instructions",
        status="active",
        diff_summary={
            "added": [],
            "removed": [],
            "modified": [{"before": "Be generic", "after": "Be specific"}],
        },
    )
    db.add(active)
    db.flush()
    suite = BenchmarkSuite(namespace_id=ns.id, version_number=1, case_count=5, is_demo=False)
    db.add(suite)
    db.flush()
    for i in range(5):
        db.add(
            LivingBenchmarkCase(
                namespace_id=ns.id,
                suite_id=suite.id,
                archetype="regression" if i < 4 else "hard_negative",
                input_prompt=f"Reviewed benchmark {i}",
                expected_output_criteria=json.dumps({"text": "correct"}),
                assertion_type="exact_match",
                is_validated=True,
                is_demo=False,
                validation_confidence=1,
            )
        )
        db.add(
            Interaction(
                namespace_id=ns.id,
                prompt_version_id=active.id,
                user_query=f"Observed question {i}",
                ai_response="wrong",
                provider="openai",
                latency_ms=12,
            )
        )
    cases = [
        {
            "query": f"Distinct validation query {i}",
            "assertion_type": "exact_match",
            "expected": {"text": "correct"},
        }
        for i in range(5)
    ]
    db.add(
        EvaluationDataset(
            namespace_id=ns.id,
            version="reviewed-v1",
            cases=cases,
            sha256=hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
        )
    )
    for demo in [False, True]:
        db.add(
            FailurePattern(
                namespace_id=ns.id,
                title="Demo fixture pattern" if demo else "Live fixture pattern",
                diagnosis="Explicit browser fixture observation",
                category="syntax",
                is_demo=demo,
                interaction_count=5,
                cluster_cohesion=0.8,
                diagnosis_confidence=0.7,
            )
        )
    db.commit()
    (target / "seed.json").write_text(
        json.dumps(
            {"namespace_id": str(ns.id), "active_id": str(active.id), "suite_id": str(suite.id)}
        ),
        encoding="utf-8",
    )


def work():
    while True:
        if not run_once():
            threading.Event().wait(0.1)


if __name__ == "__main__":
    import uvicorn

    threading.Thread(target=work, daemon=True).start()
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("APIS_UI_BACKEND_PORT", "8018")),
        log_level="warning",
    )
