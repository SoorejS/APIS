import hashlib
import json
from backend.core.time import utcnow
from backend.models.models import (
    OptimizationExperiment,
    CandidateConfiguration,
    PromptVersion,
    PromptNamespace,
    ImmutableConstraint,
    EvaluationDataset,
    FailurePattern,
)
from backend.services.benchmark_evaluator import evaluate_candidate_on_living_benchmark
from backend.services.holdout_evaluator import evaluate_sealed_holdout
from backend.services.real_llm_engine import RealLLMExecutionEngine
from backend.services.candidate_generator import generate_candidate_configurations
from backend.services.candidate_ranking import rank_promoted_candidates, calculate_efficiency_score
from backend.services.promotion_gates import (
    evaluate_stage_1_benchmark_gate,
    evaluate_stage_2_holdout_gate,
)
from backend.services.canary import CanaryService
from backend.services.compiler import PromptCompilerService


def execute_optimization_experiment_sync(experiment_id, db):
    exp = db.query(OptimizationExperiment).filter_by(id=experiment_id).one()
    if exp.status == "completed":
        return exp
    try:
        parent = (
            db.query(PromptVersion)
            .filter_by(
                id=exp.parent_configuration_id, namespace_id=exp.namespace_id, status="active"
            )
            .one()
        )
        ns = db.query(PromptNamespace).filter_by(id=exp.namespace_id).one()
        suite = exp.benchmark_suite
        if suite.namespace_id != ns.id or suite.is_demo:
            raise ValueError("Cross-namespace or demo benchmark rejected")
        dataset = (
            db.query(EvaluationDataset)
            .filter_by(namespace_id=ns.id, version=exp.holdout_version)
            .one()
        )
        if (
            hashlib.sha256(json.dumps(dataset.cases, sort_keys=True).encode()).hexdigest()
            != dataset.sha256
        ):
            raise ValueError("Dataset integrity mismatch")
        policy = ns.iteration_policy or {}
        engine = RealLLMExecutionEngine(provider=policy.get("provider", "gemini"))
        exp.status = "evaluating_baseline"
        db.commit()
        base_system, _ = PromptCompilerService.compile_messages(ns, parent, None, "", db)
        previous = exp.evaluation_evidence or {}
        base_bm = previous.get("baseline_benchmark") or evaluate_candidate_on_living_benchmark(
            base_system, suite, engine
        )
        base_ho = previous.get("baseline_holdout") or evaluate_sealed_holdout(
            base_system, engine, cases=dataset.cases
        )
        exp.baseline_benchmark_passed, exp.baseline_benchmark_total = (
            base_bm["passed_count"],
            base_bm["total_count"],
        )
        exp.baseline_holdout_passed, exp.baseline_holdout_total = (
            base_ho["holdout_passed"],
            base_ho["holdout_total"],
        )
        exp.evaluation_evidence = {
            "baseline_benchmark": base_bm,
            "baseline_holdout": base_ho,
            "dataset_sha256": dataset.sha256,
            "evaluator_version": "structured-output-v2",
            "cost_available": False,
        }
        exp.status = "generating_candidates"
        db.commit()
        constraints = [
            c.constraint_text
            for c in db.query(ImmutableConstraint).filter_by(namespace_id=ns.id, is_active=True)
        ]
        constraints += list((ns.constraints or {}).get("must_preserve", [])) + list(
            (ns.constraints or {}).get("cannot_modify", [])
        )
        patterns = [
            {"id": str(p.id), "category": p.category, "diagnosis": p.diagnosis}
            for p in db.query(FailurePattern)
            .filter_by(namespace_id=ns.id, is_demo=False)
            .order_by(FailurePattern.created_at.desc())
            .limit(50)
        ]
        candidates = db.query(CandidateConfiguration).filter_by(experiment_id=exp.id).all()
        if not candidates:
            for proposal in generate_candidate_configurations(
                parent.content, patterns, constraints, exp.candidate_count
            ):
                candidate = CandidateConfiguration(
                    experiment_id=exp.id, parent_configuration_id=parent.id, **proposal
                )
                db.add(candidate)
                candidates.append(candidate)
            db.commit()
        eligible = []
        all_executions = base_bm["evidence"] + base_ho["evidence"]
        for candidate in candidates:
            if candidate.evaluation_evidence:
                bm = candidate.evaluation_evidence["benchmark"]
                ho = candidate.evaluation_evidence.get("holdout")
            else:
                system, _ = PromptCompilerService.compile_messages(
                    ns, PromptVersion(content=candidate.prompt_content), None, "", db
                )
                bm = evaluate_candidate_on_living_benchmark(system, suite, engine)
                candidate.benchmark_passed, candidate.benchmark_total, candidate.benchmark_score = (
                    bm["passed_count"],
                    bm["total_count"],
                    bm["overall_score"],
                )
                (
                    candidate.regression_score,
                    candidate.edge_case_score,
                    candidate.hard_negative_score,
                ) = bm["regression_score"], bm["edge_case_score"], bm["hard_negative_score"]
                passed, reason = evaluate_stage_1_benchmark_gate(
                    bm["passed_count"],
                    bm["total_count"],
                    base_bm["passed_count"],
                    base_bm["total_count"],
                    bm["regression_score"],
                    exp.promotion_thresholds or {},
                )
                # A net improvement may not hide a regression on a paired case.
                paired = zip(base_bm["evidence"], bm["evidence"], strict=True)
                passed &= not any(a["passed"] and not b["passed"] for a, b in paired)
                if not passed:
                    candidate.status = "rejected"
                    candidate.rejection_stage = "stage_1_benchmark"
                    candidate.rejection_reason = (
                        reason
                        if reason != "Stage 1 Gate Passed"
                        else "A previously passing benchmark case regressed"
                    )
                    candidate.evaluation_evidence = {"benchmark": bm}
                    all_executions += bm["evidence"]
                    db.commit()
                    continue
                ho = evaluate_sealed_holdout(system, engine, cases=dataset.cases)
                candidate.holdout_passed, candidate.holdout_total, candidate.holdout_score = (
                    ho["holdout_passed"],
                    ho["holdout_total"],
                    ho["holdout_score"],
                )
                candidate.evaluation_evidence = {"benchmark": bm, "holdout": ho}
            if ho is None:
                all_executions += bm["evidence"]
                continue
            passed, reason = evaluate_stage_2_holdout_gate(
                ho["holdout_passed"],
                ho["holdout_total"],
                base_ho["holdout_passed"],
                base_ho["holdout_total"],
                ho["hard_negative_passed"],
                base_ho["hard_negative_passed"],
                exp.promotion_thresholds or {},
            )
            if any(
                a["passed"] and not b["passed"]
                for a, b in zip(base_ho["evidence"], ho["evidence"], strict=True)
            ):
                passed = False
                reason = "A previously passing holdout case regressed"
            if not passed:
                candidate.status = "rejected"
                candidate.rejection_stage = "stage_2_holdout"
                candidate.rejection_reason = reason
            else:
                candidate.status = "ready_for_canary"
                base_times = [e["execution"]["latency_ms"] for e in base_bm["evidence"]]
                times = [e["execution"]["latency_ms"] for e in bm["evidence"]]
                candidate.baseline_latency_ms = round(sum(base_times) / len(base_times))
                candidate.candidate_latency_ms = round(sum(times) / len(times))
                candidate.efficiency_score = calculate_efficiency_score(
                    candidate.baseline_latency_ms, candidate.candidate_latency_ms, None, None
                )
                eligible.append(candidate)
            all_executions += bm["evidence"] + ho["evidence"]
            db.commit()
        if eligible:
            db.expire(parent)
            if parent.status != "active":
                raise ValueError("Active baseline changed during optimization")
            ranked = rank_promoted_candidates(
                [
                    {
                        "id": str(c.id),
                        "holdout_passed": c.holdout_passed,
                        "benchmark_passed": c.benchmark_passed,
                        "regression_score": c.regression_score,
                        "efficiency_score": c.efficiency_score,
                    }
                    for c in eligible
                ],
                exp.baseline_benchmark_passed,
                exp.baseline_holdout_passed,
            )
            winner = next(c for c in eligible if str(c.id) == ranked[0]["id"])
            for item in ranked:
                next(c for c in eligible if str(c.id) == item["id"]).ranking_score = item[
                    "ranking_score"
                ]
            runtime_version = (
                db.query(PromptVersion)
                .filter_by(namespace_id=ns.id, version_string=f"opt-{winner.id.hex[:12]}")
                .first()
            )
            if not runtime_version:
                runtime_version = PromptVersion(
                    namespace_id=ns.id,
                    version_string=f"opt-{winner.id.hex[:12]}",
                    content=winner.prompt_content,
                    status="candidate",
                    parent_version_id=parent.id,
                    change_rationale=winner.hypothesis,
                    success_metrics={
                        "experiment_id": str(exp.id),
                        "candidate_id": str(winner.id),
                        "dataset_sha256": dataset.sha256,
                    },
                )
                db.add(runtime_version)
                db.flush()
            current = CanaryService.get_active_deployment(db, ns.id)
            if not current:
                CanaryService.begin(db, ns.id, runtime_version.id)
            elif current.prompt_version_id != runtime_version.id:
                raise ValueError("Another canary is already active")
            winner.status = "canary"
            exp.selected_candidate_id = winner.id
            exp.best_candidate_score = winner.benchmark_score
            exp.improvement_delta = winner.benchmark_score - exp.baseline_score
        exp.total_latency_ms = sum(e["execution"]["latency_ms"] for e in all_executions)
        costs = [e["execution"].get("cost") for e in all_executions]
        exp.total_cost = sum(costs) if all(c is not None for c in costs) else None
        exp.status = "completed"
        exp.completed_at = utcnow()
        exp.error_message = None
        db.commit()
    except Exception as exc:
        db.rollback()
        exp.status = "failed"
        exp.error_message = type(exc).__name__
        exp.completed_at = utcnow()
        db.commit()
    db.refresh(exp)
    return exp
