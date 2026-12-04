from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.models.models import Interaction, FeedbackSignal
from backend.schemas.schemas import FeedbackSubmitRequest, FeedbackSubmitResponse

router = APIRouter()


@router.post("/", response_model=FeedbackSubmitResponse)
def submit_feedback(
    request: FeedbackSubmitRequest, http_request: Request, db: Session = Depends(get_db)
):
    # 1. Verify Interaction
    interaction = db.query(Interaction).filter(Interaction.id == request.interaction_id).first()
    if not interaction:
        raise HTTPException(status_code=404, detail="Interaction not found")
    actor = http_request.state.principal.subject
    existing = (
        db.query(FeedbackSignal)
        .filter_by(interaction_id=interaction.id, actor_id=actor, signal_type=request.signal_type)
        .first()
    )
    if existing:
        return FeedbackSubmitResponse(status="success", signal_id=existing.id)

    # 2. Store Feedback
    signal = FeedbackSignal(
        interaction_id=interaction.id,
        signal_type=request.signal_type,
        actor_id=actor,
        weight=1.0,  # Baseline weight
        is_adversarial=False,  # To be updated by Signal Engine
    )

    db.add(signal)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        signal = (
            db.query(FeedbackSignal)
            .filter_by(
                interaction_id=interaction.id, actor_id=actor, signal_type=request.signal_type
            )
            .one()
        )
    db.refresh(signal)

    return FeedbackSubmitResponse(status="success", signal_id=signal.id)
