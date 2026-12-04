import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Header, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload
from backend.db.database import get_db
from backend.models.models import (
    FailurePattern,
    BenchmarkSuite,
    LivingBenchmarkCase,
    AnalysisJob,
    PromptNamespace,
    PromptVersion,
)
from backend.schemas.failures import (
    FailurePatternOut,
    BenchmarkSuiteOut,
    LivingBenchmarkCaseOut,
    AnalysisJobCreate,
    AnalysisJobOut,
    BenchmarkEvaluationRequest,
    BenchmarkEvaluationOut,
)
from backend.services.jobs import enqueue
from backend.services.benchmark_evaluator import evaluate_candidate_on_living_benchmark
from backend.services.real_llm_engine import RealLLMExecutionEngine
from backend.providers.execution import ProviderError

router = APIRouter()


@router.post("/analyze", response_model=AnalysisJobOut, status_code=202)
def enqueue_failure_analysis(
    payload: AnalysisJobCreate,
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None),
):
    if not db.query(PromptNamespace).filter_by(id=payload.namespace_id).first():
        raise HTTPException(404, "Namespace not found")
    job = AnalysisJob(**payload.model_dump(), status="queued", progress=0)
    task = enqueue(db, "analysis", job, idempotency_key)
    db.commit()
    return db.get(AnalysisJob, task.resource_id)


@router.get("/jobs/{job_id}", response_model=AnalysisJobOut)
def get_analysis_job_status(job_id: UUID, db: Session = Depends(get_db)):
    job = db.query(AnalysisJob).filter_by(id=job_id).first()
    if not job:
        raise HTTPException(404, "Analysis job not found")
    return job


@router.get("/patterns", response_model=list[FailurePatternOut])
def list_failure_patterns(
    namespace_id: UUID | None = None,
    demo: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(FailurePattern).filter(FailurePattern.is_demo == demo)
    if namespace_id:
        query = query.filter_by(namespace_id=namespace_id)
    return query.order_by(FailurePattern.created_at.desc()).offset(offset).limit(limit).all()


@router.get("/benchmarks", response_model=list[BenchmarkSuiteOut])
def list_benchmark_suites(
    namespace_id: UUID | None = None,
    demo: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = (
        db.query(BenchmarkSuite)
        .options(selectinload(BenchmarkSuite.cases))
        .filter(BenchmarkSuite.is_demo == demo)
    )
    if namespace_id:
        query = query.filter_by(namespace_id=namespace_id)
    return query.order_by(BenchmarkSuite.created_at.desc()).offset(offset).limit(limit).all()


class CaseApproval(BaseModel):
    expected: dict
    assertion_type: str


@router.patch("/benchmarks/cases/{case_id}/validate", response_model=LivingBenchmarkCaseOut)
def validate_case(case_id: UUID, payload: CaseApproval, db: Session = Depends(get_db)):
    from backend.schemas.evaluation_cases import validate_case_spec

    case = db.query(LivingBenchmarkCase).filter_by(id=case_id).first()
    if not case:
        raise HTTPException(404, "Case not found")
    if case.is_validated:
        raise HTTPException(409, "Reviewed cases are immutable; create a new suite version")
    try:
        validate_case_spec(
            {
                "query": case.input_prompt,
                "assertion_type": payload.assertion_type,
                "expected": payload.expected,
                "category": payload.expected.get("category"),
            }
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    expected = {k: v for k, v in payload.expected.items() if k != "review_required"}
    case.expected_output_criteria = json.dumps(expected, sort_keys=True)
    case.assertion_type = payload.assertion_type
    case.is_validated = True
    case.validation_confidence = 1.0
    db.commit()
    db.refresh(case)
    return case


@router.post("/benchmarks/evaluate", response_model=BenchmarkEvaluationOut)
def evaluate_prompt_on_benchmark_suite(
    payload: BenchmarkEvaluationRequest, db: Session = Depends(get_db)
):
    suite = (
        db.query(BenchmarkSuite)
        .filter_by(id=payload.suite_id, namespace_id=payload.namespace_id)
        .first()
    )
    version = (
        db.query(PromptVersion)
        .filter_by(id=payload.prompt_version_id, namespace_id=payload.namespace_id)
        .first()
    )
    ns = db.query(PromptNamespace).filter_by(id=payload.namespace_id).first()
    if not suite or not version or not ns:
        raise HTTPException(404, "Suite and prompt must belong to the requested namespace")
    provider = (ns.iteration_policy or {}).get("provider", "gemini")
    try:
        engine = RealLLMExecutionEngine(model_name=payload.model_name, provider=provider)
        from backend.services.compiler import PromptCompilerService

        system, _ = PromptCompilerService.compile_messages(ns, version, None, "", db)
        result = evaluate_candidate_on_living_benchmark(system, suite, engine)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except ProviderError as exc:
        raise HTTPException(503, exc.code) from None
    cases = {str(c.id): c for c in suite.cases}
    breakdown = {}
    records = []
    for item in result["evidence"]:
        case = cases[item["case_id"]]
        group = breakdown.setdefault(case.archetype, {"passed": 0, "total": 0})
        group["total"] += 1
        group["passed"] += int(item["passed"])
        records.append(
            {
                "case_id": case.id,
                "archetype": case.archetype,
                "passed": item["passed"],
                "score": float(item["passed"]),
                "actual_output": item["execution"]["response_text"],
                "rationale": item["reason"],
            }
        )
    for group in breakdown.values():
        group["pass_rate"] = 100 * group["passed"] / group["total"]
    return BenchmarkEvaluationOut(
        suite_version=suite.version_number,
        prompt_version_id=version.id,
        total_cases=result["total_count"],
        passed_cases=result["passed_count"],
        overall_pass_rate=result["overall_score"],
        archetype_breakdown=breakdown,
        case_results=records,
    )
