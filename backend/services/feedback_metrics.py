from sqlalchemy import func
from backend.models.models import FeedbackSignal

NEGATIVE_SIGNALS = ("thumbs_down", "incorrect", "too_long", "too_short", "hallucination")


def trusted_feedback(db, signal_types=NEGATIVE_SIGNALS):
    """At most one weighted observation per interaction; untrusted votes are excluded."""
    return (
        db.query(
            FeedbackSignal.interaction_id.label("interaction_id"),
            func.max(FeedbackSignal.weight).label("weight"),
        )
        .filter(
            FeedbackSignal.signal_type.in_(signal_types),
            FeedbackSignal.weight > 0,
            FeedbackSignal.weight <= 1,
            FeedbackSignal.is_adversarial.is_(False),
        )
        .group_by(FeedbackSignal.interaction_id)
        .subquery()
    )
