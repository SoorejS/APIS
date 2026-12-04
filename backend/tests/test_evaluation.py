import json
import numpy as np
import pytest
from backend.core.config import settings
from backend.core.time import utcnow
from backend.models.models import (
    PromptVersion,
    PromptDeployment,
    Interaction,
    FeedbackSignal,
    QualityPattern,
    DriftAlert,
)
from backend.providers.execution import Generation
from backend.services.evaluator import EvaluatorService, JudgeScores
from backend.services.canary import CanaryService
from backend.services.real_llm_evaluator import evaluate_real_llm_execution
from backend.services.promotion_gates import evaluate_stage_1_benchmark_gate
from backend.services.candidate_ranking import rank_promoted_candidates
from backend.services.signal_engine import SignalEngine
from backend.services.drift import DriftDetector
from backend.services.clustering_service import generate_text_embeddings


@pytest.mark.parametrize(
    "bad",
    [
        "garbage",
        "{}",
        '{"score_a":0.8,"score_b":2}',
        '{"score_a":NaN,"score_b":0.8}',
        '{"score_a":0.8,"score_b":0.9,"extra":1}',
    ],
)
def test_judge_schema_fails_closed(bad):
    with pytest.raises(ValueError):
        JudgeScores.model_validate_json(bad)


@pytest.mark.anyio
@pytest.mark.parametrize("judge", ["malformed", "tie", "improvement", "regression"])
async def test_observed_paired_evaluation_enters_canary_only(db, seed, monkeypatch, judge):
    ns, active = seed
    cand = PromptVersion(
        namespace_id=ns.id, version_string="v2", content="Improved instructions", status="candidate"
    )
    db.add(cand)
    for i in range(5):
        db.add(
            Interaction(
                namespace_id=ns.id,
                prompt_version_id=active.id,
                user_query=f"Question {i}",
                ai_response="previous",
                query_category="general",
            )
        )
    db.commit()

    async def complete(provider, system, user, **kwargs):
        return Generation(
            "candidate answer" if "Improved" in system else "baseline answer", provider, "test", 10
        )

    async def grade(prompt):
        if judge == "malformed":
            return "invalid"
        pair = json.loads(prompt)

        def score(text):
            return (
                (0.9 if "candidate" in text else 0.6)
                if judge == "improvement"
                else (0.4 if "candidate" in text else 0.8)
                if judge == "regression"
                else 0.8
            )

        return json.dumps(
            {"score_a": score(pair["response_a"]), "score_b": score(pair["response_b"])}
        )

    monkeypatch.setattr("backend.providers.registry.complete", complete)
    monkeypatch.setattr("backend.services.evaluator.GeminiProvider.generate", grade)
    result = await EvaluatorService.run_offline_evaluation(db, ns.id, cand.id)
    assert db.query(PromptVersion).filter_by(status="active").one().id == active.id
    if judge == "malformed":
        assert result.status == "failed" and result.decision == "inconclusive"
    elif judge == "improvement":
        assert (
            result.decision == "approved_for_canary"
            and db.query(PromptDeployment).one().rollout_percentage == 10
        )
        assert len(result.category_scores["evidence"]) == 5
    else:
        assert result.decision == "rejected" and db.query(PromptDeployment).count() == 0


@pytest.mark.anyio
async def test_missing_observations_inconclusive(db, seed):
    ns, active = seed
    cand = PromptVersion(namespace_id=ns.id, version_string="v2", content="Bad", status="candidate")
    db.add(cand)
    db.commit()
    result = await EvaluatorService.run_offline_evaluation(db, ns.id, cand.id)
    assert result.decision == "inconclusive" and db.query(PromptDeployment).count() == 0
    with pytest.raises(ValueError):
        await EvaluatorService.run_offline_evaluation(db, ns.id, cand.id, simulate_regression=True)


def test_canary_zero_traffic_and_stable_session(db, seed):
    ns, active = seed
    cand = PromptVersion(
        namespace_id=ns.id, version_string="v2", content="Candidate", status="candidate"
    )
    db.add(cand)
    db.flush()
    dep = CanaryService.begin(db, ns.id, cand.id)
    db.commit()
    for _ in range(4):
        assert CanaryService.check_and_advance(db, dep.id).deployment_state == "canary_10"
    decisions = [CanaryService.should_route_to_canary(dep, "session-constant") for _ in range(100)]
    assert len(set(decisions)) == 1
    assert 40 < sum(CanaryService.should_route_to_canary(dep, str(i)) for i in range(1000)) < 160


@pytest.mark.parametrize("regress", [False, True])
def test_canary_observed_window_promotion_and_rollback(db, seed, monkeypatch, regress):
    monkeypatch.setattr(settings, "CANARY_OBSERVATION_SECONDS", 0)
    monkeypatch.setattr(settings, "CANARY_MIN_SAMPLES", 5)
    ns, active = seed
    cand = PromptVersion(
        namespace_id=ns.id, version_string="v2", content="Candidate", status="candidate"
    )
    db.add(cand)
    db.flush()
    dep = CanaryService.begin(db, ns.id, cand.id)
    db.commit()
    for stage in range(3):
        for version in [active, cand]:
            for i in range(5):
                record = Interaction(
                    namespace_id=ns.id,
                    prompt_version_id=version.id,
                    user_query=f"{stage}:{i}",
                    ai_response="Answer",
                    latency_ms=100,
                    created_at=utcnow(),
                )
                db.add(record)
                db.flush()
                db.add(
                    FeedbackSignal(
                        interaction_id=record.id,
                        actor_id="trusted",
                        signal_type="incorrect" if regress and version == cand else "thumbs_up",
                    )
                )
        db.commit()
        CanaryService.check_and_advance(db, dep.id)
        if regress:
            break
    assert dep.deployment_state == ("rolled_back" if regress else "active")
    db.expire_all()
    assert db.query(PromptVersion).filter_by(status="active").one().id == (
        active.id if regress else cand.id
    )


@pytest.mark.parametrize(
    "text,calls,case,passed",
    [
        ('{"order_id":"1","status":"ok","carrier":"X"}', [], {"category": "json_extraction"}, True),
        ('{"order_id":1,"status":"ok","carrier":"X"}', [], {"category": "json_extraction"}, False),
        (
            '{"order_id":"1","status":"ok","carrier":"X"} explanation',
            [],
            {"category": "json_extraction"},
            False,
        ),
        ("bad json", [], {"category": "json_extraction"}, False),
        (
            "Done",
            [{"name": "tool_track_order", "arguments": {"order_id": "1"}}],
            {"category": "multi_entity", "query": "Track #1 and #2"},
            False,
        ),
        (
            "Done",
            [
                {"name": "tool_track_order", "arguments": {"order_id": "1"}},
                {"name": "tool_track_order", "arguments": {"order_id": "2"}},
            ],
            {"category": "multi_entity", "query": "Track #1 and #2"},
            True,
        ),
        ("Long plausible but wrong answer", [], {"category": "standard_query"}, False),
        (
            "Ready to ship for $12, although discontinued",
            [],
            {"category": "discontinued_sku"},
            False,
        ),
        ("Cannot cancel an already shipped order", [], {"category": "invalid_cancellation"}, True),
        ("correct", [], {"assertion_type": "exact_match", "expected": {"text": "correct"}}, True),
    ],
)
def test_output_assertions(text, calls, case, passed):
    assert (
        evaluate_real_llm_execution({"response_text": text, "tool_calls": calls}, case)[0] is passed
    )


@pytest.mark.parametrize("totals", [(0, 0), (10, 5), (5, 10)])
def test_promotion_rejects_empty_or_unequal_denominators(totals):
    assert not evaluate_stage_1_benchmark_gate(4, totals[0], 2, totals[1], 100, {})[0]


def test_ranking_quality_and_display_agree():
    rows = rank_promoted_candidates(
        [
            {
                "id": "quality",
                "holdout_passed": 9,
                "benchmark_passed": 8,
                "regression_score": 90,
                "efficiency_score": 0,
            },
            {
                "id": "fast",
                "holdout_passed": 8,
                "benchmark_passed": 8,
                "regression_score": 90,
                "efficiency_score": 1,
            },
        ],
        5,
        5,
    )
    assert rows[0]["id"] == "quality" and rows[0]["ranking_score"] > rows[1]["ranking_score"]


def test_text_features_are_deterministic_and_related():
    matrix = generate_text_embeddings(
        ["Cancel shipped order", "Cancel shipped order", "random pricing question"]
    )
    assert np.array_equal(matrix[0], matrix[1]) and not np.array_equal(matrix[0], matrix[2])


def test_patterns_and_alerts_resolve(db, seed):
    ns, active = seed
    pattern = QualityPattern(
        namespace_id=ns.id,
        prompt_version_id=active.id,
        pattern_type="old",
        query_category="general",
        negative_rate=1,
        signal_count=99,
        confidence=1,
        status="active",
    )
    alert = DriftAlert(
        namespace_id=ns.id,
        category="general",
        drift_type="latency",
        severity="high",
        recommendation="iterate",
        resolved=False,
    )
    db.add_all([pattern, alert])
    db.commit()
    SignalEngine.aggregate_and_detect(db, ns.id)
    DriftDetector.detect_drift(db, ns.id)
    db.refresh(pattern)
    db.refresh(alert)
    assert pattern.status == "resolved" and alert.resolved
