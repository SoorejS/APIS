from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from uuid import UUID
from typing import List

from backend.db.database import get_db
from backend.models.models import IterationJob, QualityPattern, PromptVersion
from backend.services.jobs import enqueue
from backend.services.policy import PolicyEngine
from backend.schemas.admin_schemas import IterationJobOut, QualityPatternOut

router = APIRouter()


@router.post(
    "/namespaces/{namespace_id}/iterate",
    response_model=IterationJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_namespace_iteration(namespace_id: UUID, db: Session = Depends(get_db)):
    """
    Directly trigger the full adaptive iteration job for a namespace.
    Performs signal aggregation, policy evaluation, LLM optimization, diff generation, and candidate persistence.
    """
    try:
        if not PolicyEngine.should_iterate(db, namespace_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="ShouldIterate() gating policy evaluated to False (insufficient signal or within cooldown).",
            )
        active = (
            db.query(PromptVersion).filter_by(namespace_id=namespace_id, status="active").first()
        )
        if not active:
            raise HTTPException(404, "Active version not found")
        job = IterationJob(namespace_id=namespace_id, prompt_version_id=active.id, status="pending")
        enqueue(db, "iteration", job)
        db.commit()
        db.refresh(job)
        return job
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Could not enqueue iteration") from None


@router.get("/namespaces/{namespace_id}/iterations", response_model=List[IterationJobOut])
def list_namespace_iterations(
    namespace_id: UUID,
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """
    List all iteration jobs for a specific namespace.
    """
    jobs = (
        db.query(IterationJob)
        .filter(IterationJob.namespace_id == namespace_id)
        .order_by(IterationJob.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return jobs


@router.get("/namespaces/{namespace_id}/patterns", response_model=List[QualityPatternOut])
def list_namespace_quality_patterns(
    namespace_id: UUID, db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=500)
):
    """
    List active quality patterns maintained by the supervised worker.
    """
    patterns = (
        db.query(QualityPattern)
        .filter(QualityPattern.namespace_id == namespace_id, QualityPattern.status == "active")
        .limit(limit)
        .all()
    )
    return patterns
