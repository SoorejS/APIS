from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from uuid import UUID
from typing import List, Optional
from pydantic import BaseModel, ConfigDict

from backend.db.database import get_db
from backend.models.models import EvaluationRun, PromptVersion
from backend.services.jobs import enqueue

router = APIRouter()


class EvaluationRequest(BaseModel):
    candidate_version_id: UUID
    simulate_regression: Optional[bool] = False


class EvaluationRunOut(BaseModel):
    id: UUID
    namespace_id: UUID
    active_version_id: UUID
    candidate_version_id: UUID
    status: str
    overall_active_score: Optional[float] = None
    overall_candidate_score: Optional[float] = None
    category_scores: Optional[dict] = None
    decision: Optional[str] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


@router.post(
    "/namespaces/{namespace_id}/evaluations/run",
    response_model=EvaluationRunOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_offline_evaluation(
    namespace_id: UUID, payload: EvaluationRequest, db: Session = Depends(get_db)
):
    """
    Trigger an offline prompt evaluation comparing a candidate prompt versus the active prompt.
    Queue paired evaluation. An improving candidate without category regressions
    may enter observed canary rollout; this endpoint never directly activates it.
    """
    try:
        if payload.simulate_regression:
            raise HTTPException(422, "Simulation is not a production evaluation mode")
        active = (
            db.query(PromptVersion).filter_by(namespace_id=namespace_id, status="active").first()
        )
        candidate = (
            db.query(PromptVersion)
            .filter_by(namespace_id=namespace_id, id=payload.candidate_version_id)
            .first()
        )
        if not active or not candidate or active.id == candidate.id:
            raise HTTPException(
                404, "Distinct active and candidate versions in the namespace are required"
            )
        run = EvaluationRun(
            namespace_id=namespace_id,
            active_version_id=active.id,
            candidate_version_id=candidate.id,
            status="pending",
        )
        enqueue(db, "evaluation", run)
        db.commit()
        db.refresh(run)
        return run
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Could not enqueue evaluation") from None


@router.get("/namespaces/{namespace_id}/evaluations", response_model=List[EvaluationRunOut])
def list_namespace_evaluations(
    namespace_id: UUID,
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """
    List all offline evaluation runs for a namespace.
    """
    runs = (
        db.query(EvaluationRun)
        .filter(EvaluationRun.namespace_id == namespace_id)
        .order_by(EvaluationRun.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return runs
