import hashlib
import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.exc import IntegrityError
from backend.db.database import get_db
from backend.models.models import (
    OptimizationExperiment,
    CandidateConfiguration,
    PromptNamespace,
    PromptVersion,
    BenchmarkSuite,
    EvaluationDataset,
)
from backend.schemas.optimize import (
    OptimizationExperimentCreate,
    OptimizationExperimentOut,
    CandidateConfigurationOut,
    OptimizationComparisonOut,
)
from backend.services.jobs import enqueue
from backend.services.canary import CanaryService

router = APIRouter()


@router.post("", response_model=OptimizationExperimentOut, status_code=202)
def start_autonomous_optimization(
    payload: OptimizationExperimentCreate,
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None),
):
    ns = db.query(PromptNamespace).filter_by(id=payload.namespace_id).first()
    parent = (
        db.query(PromptVersion)
        .filter_by(
            id=payload.parent_configuration_id, namespace_id=payload.namespace_id, status="active"
        )
        .first()
    )
    suite = (
        db.query(BenchmarkSuite)
        .filter_by(id=payload.benchmark_suite_id, namespace_id=payload.namespace_id, is_demo=False)
        .first()
    )
    dataset = (
        db.query(EvaluationDataset)
        .filter_by(namespace_id=payload.namespace_id, version=payload.holdout_version)
        .first()
    )
    if not all([ns, parent, suite, dataset]):
        raise HTTPException(
            404,
            "An active parent, production suite and registered holdout in the same namespace are required",
        )
    if not suite.cases or any(not c.is_validated for c in suite.cases):
        raise HTTPException(
            422, "Every production benchmark case must be reviewed before optimization"
        )
    if CanaryService.get_active_deployment(db, ns.id):
        raise HTTPException(409, "Observe the existing canary before starting another optimization")
    exp = OptimizationExperiment(**payload.model_dump(), status="queued")
    task = enqueue(db, "optimization", exp, idempotency_key)
    db.commit()
    return db.get(OptimizationExperiment, task.resource_id)


@router.get("", response_model=list[OptimizationExperimentOut])
def list_experiments(
    namespace_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = (
        db.query(OptimizationExperiment)
        .options(selectinload(OptimizationExperiment.candidates))
        .filter(OptimizationExperiment.status != "legacy_unverified")
    )
    if namespace_id:
        query = query.filter_by(namespace_id=namespace_id)
    return query.order_by(OptimizationExperiment.created_at.desc()).limit(limit).all()


def experiment_or_404(db, experiment_id):
    exp = db.query(OptimizationExperiment).filter_by(id=experiment_id).first()
    if not exp:
        raise HTTPException(404, "Experiment not found")
    return exp


@router.get("/{experiment_id}", response_model=OptimizationExperimentOut)
def get_optimization_experiment(experiment_id: UUID, db: Session = Depends(get_db)):
    return experiment_or_404(db, experiment_id)


@router.get("/{experiment_id}/candidates", response_model=list[CandidateConfigurationOut])
def list_experiment_candidates(experiment_id: UUID, db: Session = Depends(get_db)):
    experiment_or_404(db, experiment_id)
    return (
        db.query(CandidateConfiguration)
        .filter_by(experiment_id=experiment_id)
        .order_by(CandidateConfiguration.ranking_score.desc(), CandidateConfiguration.created_at)
        .all()
    )


@router.get("/{experiment_id}/comparison", response_model=OptimizationComparisonOut)
def get_experiment_comparison(experiment_id: UUID, db: Session = Depends(get_db)):
    exp = experiment_or_404(db, experiment_id)
    if exp.status == "legacy_unverified":
        raise HTTPException(
            409, "Historical measurements lack attributable evidence; run a new experiment"
        )
    candidates = list_experiment_candidates(experiment_id, db)
    selected = next((c for c in candidates if c.id == exp.selected_candidate_id), None)
    rejected = {}
    for candidate in candidates:
        if candidate.rejection_reason:
            rejected.setdefault(candidate.rejection_stage or "evaluation", []).append(
                candidate.rejection_reason
            )
    return OptimizationComparisonOut(
        experiment_id=exp.id,
        baseline={
            "score": exp.baseline_score,
            "benchmark_passed": exp.baseline_benchmark_passed,
            "benchmark_total": exp.baseline_benchmark_total,
            "holdout_passed": exp.baseline_holdout_passed,
            "holdout_total": exp.baseline_holdout_total,
        },
        candidates=candidates,
        selected_candidate=selected,
        rejection_summary=rejected,
        decision_rationale="Selected using paired evidence; canary observation is required before production activation."
        if selected
        else "No candidate selected; see persisted status and rejection evidence.",
        cluster_cohesion=None,
        diagnosis_confidence=None,
    )


@router.post("/{experiment_id}/promote", response_model=CandidateConfigurationOut)
def manual_promote_candidate(
    experiment_id: UUID, candidate_id: UUID, db: Session = Depends(get_db)
):
    exp = experiment_or_404(db, experiment_id)
    cand = (
        db.query(CandidateConfiguration)
        .filter_by(id=candidate_id, experiment_id=experiment_id)
        .first()
    )
    if (
        not cand
        or cand.id != exp.selected_candidate_id
        or not cand.evaluation_evidence
        or cand.status not in {"canary", "ready_for_canary"}
    ):
        raise HTTPException(
            409,
            "Only the evaluated selected candidate may enter canary; overrides cannot bypass gates",
        )
    return cand


class DatasetCreate(BaseModel):
    namespace_id: UUID
    version: str = Field(min_length=1, max_length=100)
    cases: list[dict] = Field(min_length=5, max_length=1000)


@router.post("/datasets/register", status_code=201)
def register_dataset(payload: DatasetCreate, db: Session = Depends(get_db)):
    from backend.schemas.evaluation_cases import validate_case_spec

    if not db.query(PromptNamespace).filter_by(id=payload.namespace_id).first():
        raise HTTPException(404, "Namespace not found")
    try:
        for case in payload.cases:
            validate_case_spec(case)
        if len({c["query"].strip().casefold() for c in payload.cases}) != len(payload.cases):
            raise ValueError("Holdout queries must be unique")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    digest = hashlib.sha256(json.dumps(payload.cases, sort_keys=True).encode()).hexdigest()
    dataset = EvaluationDataset(
        namespace_id=payload.namespace_id,
        version=payload.version,
        cases=payload.cases,
        sha256=digest,
    )
    db.add(dataset)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Dataset versions are immutable; register a new version") from None
    return {
        "id": str(dataset.id),
        "version": dataset.version,
        "sha256": digest,
        "case_count": len(dataset.cases),
    }


@router.get("/datasets/list/{namespace_id}")
def list_datasets(namespace_id: UUID, db: Session = Depends(get_db)):
    return [
        {"version": d.version, "sha256": d.sha256, "case_count": len(d.cases)}
        for d in db.query(EvaluationDataset).filter_by(namespace_id=namespace_id).limit(100)
    ]
