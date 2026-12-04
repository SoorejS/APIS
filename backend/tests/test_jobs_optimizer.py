import hashlib
import json
from datetime import timedelta
from uuid import UUID
import pytest
from backend.core.config import settings
from backend.core.time import utcnow
from backend.db.database import SessionLocal
from backend.models.models import (
    AnalysisJob,
    DurableTask,
    BenchmarkSuite,
    LivingBenchmarkCase,
    EvaluationDataset,
    OptimizationExperiment,
    PromptVersion,
    PromptNamespace,
    PromptDeployment,
)
from backend.services.jobs import enqueue
from backend.worker import claim_task, run_once


@pytest.fixture
def evaluation_resources(db, seed):
    ns, active = seed
    suite = BenchmarkSuite(namespace_id=ns.id, version_number=1, is_demo=False, case_count=2)
    db.add(suite)
    db.commit()
    for index, arch in enumerate(["regression", "hard_negative"]):
        db.add(
            LivingBenchmarkCase(
                suite_id=suite.id,
                namespace_id=ns.id,
                archetype=arch,
                input_prompt=f"Benchmark {index}",
                expected_output_criteria=json.dumps({"text": "correct"}),
                assertion_type="exact_match",
                is_validated=True,
                is_demo=False,
            )
        )
    cases = [
        {"query": f"Holdout {i}", "assertion_type": "exact_match", "expected": {"text": "correct"}}
        for i in range(5)
    ]
    digest = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    db.add(EvaluationDataset(namespace_id=ns.id, version="test-v1", cases=cases, sha256=digest))
    db.commit()
    return ns, active, suite, cases


def test_job_idempotency_capacity_and_restart(client, db, seed, monkeypatch):
    ns, active = seed
    monkeypatch.setattr(settings, "MAX_ACTIVE_JOBS", 1)
    payload = {"namespace_id": str(ns.id), "window_days": 2, "min_failures": 3}
    headers = {"Idempotency-Key": "stable-request"}
    first = client.post("/api/v1/failures/analyze", json=payload, headers=headers)
    assert first.status_code == 202, first.text
    duplicate = client.post("/api/v1/failures/analyze", json=payload, headers=headers)
    assert duplicate.status_code == 202 and first.json()["id"] == duplicate.json()["id"]
    assert (
        client.post(
            "/api/v1/failures/analyze", json={**payload, "window_days": 3}, headers=headers
        ).status_code
        == 409
    )
    assert client.post("/api/v1/failures/analyze", json=payload).status_code == 429
    assert run_once()
    response = client.get(f"/api/v1/failures/jobs/{first.json()['id']}").json()
    assert response["status"] == "completed" and response["eligible_interactions"] == 0
    assert db.query(DurableTask).one().status == "completed"


def test_expired_lease_reclaimed_once(db, seed):
    ns, _ = seed
    job = AnalysisJob(namespace_id=ns.id, status="queued")
    task = enqueue(db, "analysis", job)
    db.commit()
    assert claim_task("dead-worker") == task.id
    assert claim_task("other-worker") is None
    db.refresh(task)
    task.lease_until = utcnow() - timedelta(seconds=1)
    db.commit()
    assert claim_task("replacement") == task.id
    db.refresh(task)
    assert task.attempts == 2 and task.lease_owner == "replacement"


def test_worker_retries_visible_then_terminal(client, db, seed, monkeypatch):
    ns, _ = seed
    task = enqueue(db, "analysis", AnalysisJob(namespace_id=ns.id, status="queued"))
    db.commit()

    def failure(*args):
        raise RuntimeError("private secret must never appear")

    monkeypatch.setattr("backend.services.async_worker.execute_analysis_job_sync", failure)
    for attempt in range(3):
        assert run_once()
        db.expire_all()
        job = db.get(AnalysisJob, task.resource_id)
        assert job.status == ("queued" if attempt < 2 else "failed")
    assert not run_once() and job.error_message == "RuntimeError"


def test_optimization_real_outputs_canary_and_persisted_comparison(
    client, db, evaluation_resources, monkeypatch
):
    ns, active, suite, cases = evaluation_resources

    class Engine:
        def __init__(self, **kwargs):
            pass

        def execute_chat_completion(self, system, user):
            return {
                "response_text": "correct" if "Improved" in system else "wrong",
                "tool_calls": [],
                "latency_ms": 20,
                "simulation": False,
                "cost": None,
                "provider": "fixture",
                "model": "fixture",
            }

    monkeypatch.setattr("backend.services.optimization_worker.RealLLMExecutionEngine", Engine)

    def generate(parent, patterns, constraints, count):
        return [
            {
                "prompt_content": "Improved " + "\n".join(constraints),
                "hypothesis": "repair",
                "proposed_change": "explicit assertions",
                "expected_effect": "better",
                "potential_risk": "latency",
                "target_failure_patterns": [],
            }
            for _ in range(count)
        ]

    monkeypatch.setattr(
        "backend.services.optimization_worker.generate_candidate_configurations", generate
    )
    payload = {
        "namespace_id": str(ns.id),
        "parent_configuration_id": str(active.id),
        "benchmark_suite_id": str(suite.id),
        "holdout_version": "test-v1",
        "candidate_count": 1,
    }
    queued = client.post("/api/v2/optimize", json=payload)
    assert queued.status_code == 202, queued.text
    assert run_once()
    db.expire_all()
    exp = db.get(OptimizationExperiment, UUID(queued.json()["id"]))
    assert exp.status == "completed", exp.error_message
    assert exp.baseline_benchmark_passed == 0 and exp.selected_candidate_id
    assert exp.total_latency_ms == 280 and not exp.evaluation_evidence["cost_available"]
    assert db.query(PromptVersion).filter_by(status="active").one().id == active.id
    dep = db.query(PromptDeployment).one()
    assert dep.rollout_percentage == 10
    assert db.get(PromptVersion, dep.prompt_version_id).content.startswith("Improved")
    with SessionLocal() as separate:
        stored = separate.get(OptimizationExperiment, exp.id)
        assert stored.baseline_score == 0
    comparison = client.get(f"/api/v2/optimize/{exp.id}/comparison")
    assert (
        comparison.status_code == 200
        and comparison.json()["selected_candidate"]["status"] == "canary"
    )
    assert client.post("/api/v2/optimize", json=payload).status_code == 409


@pytest.mark.parametrize(
    "field,value",
    [
        ("ranking_policy", "unsupported"),
        ("candidate_count", 6),
        ("promotion_thresholds", {"min_benchmark_improvement_count": 0}),
        ("promotion_thresholds", {"max_holdout_drop_count": 1}),
        ("promotion_thresholds", {"unknown": 2}),
    ],
)
def test_unsupported_optimization_policy(client, evaluation_resources, field, value):
    ns, pv, suite, _ = evaluation_resources
    payload = {
        "namespace_id": str(ns.id),
        "parent_configuration_id": str(pv.id),
        "benchmark_suite_id": str(suite.id),
        "holdout_version": "test-v1",
        field: value,
    }
    assert client.post("/api/v2/optimize", json=payload).status_code == 422


def test_cross_namespace_resources_rejected(client, db, evaluation_resources):
    ns, pv, suite, cases = evaluation_resources
    other = PromptNamespace(name="other")
    db.add(other)
    db.commit()
    response = client.post(
        "/api/v2/optimize",
        json={
            "namespace_id": str(other.id),
            "parent_configuration_id": str(pv.id),
            "benchmark_suite_id": str(suite.id),
            "holdout_version": "test-v1",
        },
    )
    assert response.status_code == 404
    assert (
        client.post(
            "/api/v1/failures/benchmarks/evaluate",
            json={
                "namespace_id": str(other.id),
                "prompt_version_id": str(pv.id),
                "suite_id": str(suite.id),
            },
        ).status_code
        == 404
    )


def test_dataset_version_and_unique_queries(client, evaluation_resources):
    ns, pv, suite, cases = evaluation_resources
    payload = {"namespace_id": str(ns.id), "version": "new-v1", "cases": cases}
    assert client.post("/api/v2/optimize/datasets/register", json=payload).status_code == 201
    assert client.post("/api/v2/optimize/datasets/register", json=payload).status_code == 409
    assert (
        client.post(
            "/api/v2/optimize/datasets/register",
            json={**payload, "version": "new-v2", "cases": [cases[0]] * 5},
        ).status_code
        == 422
    )


def test_benchmark_drafts_review_and_live_demo_separation(
    client, db, evaluation_resources, monkeypatch
):
    ns, pv, suite, _ = evaluation_resources
    draft = LivingBenchmarkCase(
        suite_id=suite.id,
        namespace_id=ns.id,
        archetype="edge_case",
        input_prompt="What?",
        expected_output_criteria="{}",
        assertion_type="exact_match",
        is_validated=False,
    )
    demo = BenchmarkSuite(namespace_id=ns.id, version_number=2, is_demo=True)
    db.add_all([draft, demo])
    db.commit()
    assert len(client.get("/api/v1/failures/benchmarks?demo=false").json()) == 1
    assert len(client.get("/api/v1/failures/benchmarks?demo=true").json()) == 1
    payload = {
        "namespace_id": str(ns.id),
        "prompt_version_id": str(pv.id),
        "suite_id": str(suite.id),
    }
    assert client.post("/api/v1/failures/benchmarks/evaluate", json=payload).status_code == 422
    path = f"/api/v1/failures/benchmarks/cases/{draft.id}/validate"
    assert (
        client.patch(
            path,
            json={"assertion_type": "json_schema", "expected": {"json_schema": {"type": "bad"}}},
        ).status_code
        == 422
    )
    approval = {"assertion_type": "exact_match", "expected": {"text": "correct"}}
    assert client.patch(path, json=approval).status_code == 200
    assert client.patch(path, json=approval).status_code == 409

    class Engine:
        def __init__(self, **kwargs):
            pass

        def execute_chat_completion(self, system, user):
            return {
                "response_text": "wrong",
                "tool_calls": [],
                "latency_ms": 1,
                "simulation": False,
            }

    monkeypatch.setattr("backend.api.v1.failures.RealLLMExecutionEngine", Engine)
    response = client.post("/api/v1/failures/benchmarks/evaluate", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["overall_pass_rate"] == 0 and len(response.json()["case_results"]) == 3
