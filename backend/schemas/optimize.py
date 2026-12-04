from pydantic import BaseModel, Field, ConfigDict, field_validator
from typing import List, Optional, Dict, Any, Literal
from datetime import datetime
from uuid import UUID


# ── Candidate Configuration Schemas ─────────────────────────────────────────


class CandidateConfigurationOut(BaseModel):
    id: UUID
    experiment_id: UUID
    parent_configuration_id: UUID
    prompt_content: str
    hypothesis: str
    target_failure_patterns: Optional[List[str]] = []
    proposed_change: str
    expected_effect: str
    potential_risk: str
    status: str  # candidate, evaluating_stage_1, evaluating_stage_2, promoted, rejected, failed
    benchmark_passed: int = 0
    benchmark_total: int = 0
    benchmark_score: float = 0.0
    regression_score: float = 0.0
    edge_case_score: float = 0.0
    hard_negative_score: float = 0.0
    holdout_passed: Optional[int] = None
    holdout_total: Optional[int] = None
    holdout_score: Optional[float] = None
    baseline_latency_ms: int = 0
    candidate_latency_ms: int = 0
    baseline_token_cost: Optional[float] = None
    candidate_token_cost: Optional[float] = None
    efficiency_score: float = 0.0
    ranking_score: float = 0.0
    rejection_stage: Optional[str] = None
    rejection_reason: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# ── Optimization Experiment Schemas ─────────────────────────────────────────


class OptimizationExperimentCreate(BaseModel):
    namespace_id: UUID
    parent_configuration_id: UUID
    benchmark_suite_id: UUID
    holdout_version: str = Field(default="holdout_v1", min_length=1, max_length=100)
    candidate_count: int = Field(default=3, ge=1, le=5)
    ranking_policy: Literal["hierarchical_quality_first"] = "hierarchical_quality_first"
    promotion_thresholds: Optional[Dict[str, int]] = {
        "min_benchmark_improvement_count": 1,
        "max_holdout_drop_count": 0,
        "max_hard_neg_drop_count": 0,
    }

    @field_validator("promotion_thresholds")
    @classmethod
    def safe_thresholds(cls, value):
        allowed = {
            "min_benchmark_improvement_count",
            "max_holdout_drop_count",
            "max_hard_neg_drop_count",
        }
        if value is None:
            return {
                "min_benchmark_improvement_count": 1,
                "max_holdout_drop_count": 0,
                "max_hard_neg_drop_count": 0,
            }
        if set(value) - allowed or value.get("min_benchmark_improvement_count", 1) < 1:
            raise ValueError("Unsupported thresholds or non-positive improvement requirement")
        if (
            value.get("max_holdout_drop_count", 0) != 0
            or value.get("max_hard_neg_drop_count", 0) != 0
        ):
            raise ValueError("Production promotion requires zero tolerated regressions")
        return value


class OptimizationExperimentOut(BaseModel):
    id: UUID
    namespace_id: UUID
    parent_configuration_id: UUID
    benchmark_suite_id: UUID
    holdout_version: str
    candidate_count: int
    status: str
    ranking_policy: str
    promotion_thresholds: Optional[Dict[str, Any]] = None
    selected_candidate_id: Optional[UUID] = None
    baseline_benchmark_passed: int = 0
    baseline_benchmark_total: int = 0
    baseline_holdout_passed: int = 0
    baseline_holdout_total: int = 0
    best_candidate_score: float = 0.0
    improvement_delta: float = 0.0
    total_cost: Optional[float] = None
    total_latency_ms: int = 0
    idempotency_hash: Optional[str] = None
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    candidates: Optional[List[CandidateConfigurationOut]] = []

    model_config = ConfigDict(from_attributes=True)


# ── Comparison & Analysis Schemas ──────────────────────────────────────────


class OptimizationComparisonOut(BaseModel):
    experiment_id: UUID
    baseline: Dict[str, Any]
    candidates: List[CandidateConfigurationOut]
    selected_candidate: Optional[CandidateConfigurationOut] = None
    rejection_summary: Dict[str, List[str]]
    decision_rationale: str
