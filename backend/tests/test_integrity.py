import copy
import json
from datetime import timedelta
import numpy as np
import pytest
from backend.core.time import utcnow
from backend.models.models import (
    Interaction,
    FeedbackSignal,
    AnalysisJob,
    DurableTask,
    IterationJob,
    EvaluationRun,
    PromptDeployment,
)
from backend.services.jobs import enqueue
from backend.services.candidate_generator import generate_candidate_configurations
from backend.services.async_worker import execute_analysis_job_sync
from backend.services.statistical_engine import (
    calculate_mcnemar_test,
    calculate_paired_bootstrap_ci,
    calculate_wilson_confidence_interval,
)
from backend.experiments.run_real_llm_experiment import run_protocol, digest
from backend.experiments.reproduce_real_llm_experiment import verify_evidence
from backend.experiments.human_eval import prepare_study, HumanEvaluationFramework
from backend.services.audit_engine import run_comprehensive_audit
from backend.scripts.seed_demo_data import seed_data
from backend.worker import run_once, reconcile
from backend.providers.execution import Generation


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5])
def test_generated_count_domain_and_constraints(monkeypatch, count):
    async def generate(request):
        data = json.loads(request)
        assert data["parent_prompt"] == "Research synthesis domain"
        assert "cases" not in data and "holdout" not in data
        return json.dumps(
            [
                {
                    "prompt_content": f"Research synthesis rule {i}",
                    "hypothesis": f"Hypothesis {i}",
                    "target_failure_patterns": [],
                    "proposed_change": "change",
                    "expected_effect": "effect",
                    "potential_risk": "risk",
                }
                for i in range(count)
            ]
        )

    monkeypatch.setattr("backend.services.candidate_generator.GeminiProvider.generate", generate)
    result = generate_candidate_configurations(
        "Research synthesis domain", [], ["Safety constraint"], count
    )
    assert len(result) == count and all("Safety constraint" in c["prompt_content"] for c in result)


def test_generation_bad_count_is_not_silently_replaced(monkeypatch):
    async def generate(request):
        return "[]"

    monkeypatch.setattr("backend.services.candidate_generator.GeminiProvider.generate", generate)
    with pytest.raises(ValueError):
        generate_candidate_configurations("Parent", [], [], 3)


def test_analysis_respects_window_minimum_trust_and_empty_results(db, seed):
    ns, pv = seed
    for age, weight, adversarial in [(2, 1, False), (30, 1, False), (1, 0, True)]:
        record = Interaction(
            namespace_id=ns.id,
            prompt_version_id=pv.id,
            user_query="Failure",
            ai_response="Bad",
            created_at=utcnow() - timedelta(days=age),
        )
        db.add(record)
        db.flush()
        db.add(
            FeedbackSignal(
                interaction_id=record.id,
                signal_type="incorrect",
                weight=weight,
                is_adversarial=adversarial,
            )
        )
    job = AnalysisJob(namespace_id=ns.id, window_days=3, min_failures=3, status="queued")
    db.add(job)
    db.commit()
    result = execute_analysis_job_sync(job.id, db)
    assert (
        result.status == "completed"
        and result.eligible_interactions == 1
        and result.tests_generated == 0
    )


def test_worker_rejects_stale_lease_writes(db, seed):
    ns, _ = seed
    task = enqueue(db, "analysis", AnalysisJob(namespace_id=ns.id, status="queued"))
    db.commit()
    task.status = "running"
    task.lease_owner = "replacement"
    task.lease_until = utcnow() + timedelta(minutes=5)
    db.commit()
    db.info["task_lease"] = (task.id, "stale-worker")
    job = db.get(AnalysisJob, task.resource_id)
    job.status = "completed"
    with pytest.raises(RuntimeError, match="lease lost"):
        db.flush()
    db.rollback()
    db.info.pop("task_lease")


def test_autonomous_iteration_evaluation_to_observed_canary(db, seed, monkeypatch):
    ns, pv = seed
    ns.iteration_policy = {
        "provider": "openai",
        "min_signals": 3,
        "min_negative_rate": 0.2,
        "cooldown_hours": 24,
        "autonomous_enabled": True,
    }
    for i in range(5):
        record = Interaction(
            namespace_id=ns.id,
            prompt_version_id=pv.id,
            user_query=f"Question {i}",
            ai_response="bad",
            query_category="general",
            latency_ms=10,
        )
        db.add(record)
        db.flush()
        db.add(FeedbackSignal(interaction_id=record.id, signal_type="thumbs_down"))
    db.commit()

    async def generate(request):
        data = json.loads(request)
        if "parent" in data:
            return json.dumps(
                {
                    "candidate_prompt": "Improved instructions\nNever invent prices",
                    "rationale": "Address observed failures",
                }
            )

        def score(text):
            return 0.9 if "Improved" in text else 0.5

        return json.dumps(
            {"score_a": score(data["response_a"]), "score_b": score(data["response_b"])}
        )

    async def complete(provider, system, user, **kwargs):
        return Generation(system, provider, "test", 10)

    monkeypatch.setattr("backend.services.iteration.GeminiProvider.generate", generate)
    monkeypatch.setattr("backend.providers.registry.complete", complete)
    reconcile()
    db.expire_all()
    assert db.query(DurableTask).filter_by(kind="iteration").count() == 1
    assert run_once()
    db.expire_all()
    assert db.query(IterationJob).one().status == "completed"
    assert run_once()
    db.expire_all()
    assert db.query(EvaluationRun).one().decision == "approved_for_canary"
    assert db.query(PromptDeployment).one().rollout_percentage == 10
    assert db.get(type(pv), pv.id).status == "active"


def test_statistics_small_empty_and_rng_isolation():
    assert calculate_mcnemar_test([True], [False])["p_value"] == 1
    for operation in [
        lambda: calculate_mcnemar_test([], []),
        lambda: calculate_paired_bootstrap_ci([], []),
        lambda: calculate_wilson_confidence_interval(0, 0),
    ]:
        with pytest.raises(ValueError):
            operation()
    np.random.seed(5)
    expected = np.random.random()
    np.random.seed(5)
    calculate_paired_bootstrap_ci([True, False], [True, True], 20)
    assert np.random.random() == expected


def protocol_fixture():
    def dataset(label):
        cases = [
            {
                "query": f"{label} {i}",
                "assertion_type": "exact_match",
                "expected": {"text": "correct"},
            }
            for i in range(5)
        ]
        return {"version": label, "sha256": digest(cases), "cases": cases}

    class Engine:
        def execute_chat_completion(self, prompt, query):
            return {
                "response_text": "correct" if prompt == "candidate" else "wrong",
                "tool_calls": [],
                "simulation": False,
                "request_id": "test-fixture-not-live",
            }

    return run_protocol("baseline", "candidate", dataset("validation"), dataset("test"), Engine())


def test_evidence_reconciliation_and_independent_test_baseline():
    evidence = protocol_fixture()
    assert (
        evidence["sets"]["final_test"]["baseline_passed"] == 0
        and evidence["sets"]["final_test"]["delta_percentage_points"] == 100
    )
    assert verify_evidence(evidence)["status"] == "verified_arithmetic"
    damaged = copy.deepcopy(evidence)
    damaged["sets"]["final_test"]["candidate_passed"] = 4
    with pytest.raises(ValueError):
        verify_evidence(damaged)
    damaged = copy.deepcopy(evidence)
    damaged["sets"]["final_test"]["mcnemar"]["p_value"] = 0
    with pytest.raises(ValueError):
        verify_evidence(damaged)


def test_human_packets_have_no_treatment_metadata_and_no_fake_ratings(tmp_path):
    evidence = protocol_fixture()
    packets = prepare_study(evidence, tmp_path / "study")
    for packet in packets:
        assert set(packet) == {"case_id", "query", "expected", "A", "B"}
        assert set(packet["A"]) == {"response_text", "tool_calls"}
    with pytest.raises(ValueError):
        HumanEvaluationFramework.simulate_human_study()
    report = run_comprehensive_audit()
    assert not report["all_claims_verified"] and any(
        c["status"] == "inconclusive" for c in report["checks"]
    )


def test_demo_seed_never_overwrites_existing_database(tmp_path):
    path = tmp_path / "isolated-demo.db"
    seed_data(path)
    before = path.read_bytes()
    with pytest.raises(ValueError):
        seed_data(path)
    assert path.read_bytes() == before
    with pytest.raises(ValueError):
        seed_data(tmp_path / "production.db")
