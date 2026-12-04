from datetime import timedelta
from sqlalchemy import func
from backend.core.time import utcnow
from backend.models.models import Interaction, QualityPattern, PromptNamespace, PromptVersion
from backend.services.feedback_metrics import trusted_feedback, NEGATIVE_SIGNALS


class SignalEngine:
    @staticmethod
    def get_aggregated_metrics(db, namespace_id):
        since = utcnow() - timedelta(days=14)
        results = []
        for signal_type in NEGATIVE_SIGNALS:
            votes = trusted_feedback(db, [signal_type])
            rows = (
                db.query(
                    Interaction.prompt_version_id,
                    Interaction.query_category,
                    func.count(Interaction.id).label("total"),
                    func.count(votes.c.interaction_id).label("count"),
                    func.coalesce(func.sum(votes.c.weight), 0).label("weight"),
                )
                .outerjoin(votes, votes.c.interaction_id == Interaction.id)
                .filter(
                    Interaction.namespace_id == namespace_id,
                    Interaction.created_at >= since,
                    Interaction.status.in_(["succeeded", "failed"]),
                )
                .group_by(Interaction.prompt_version_id, Interaction.query_category)
                .all()
            )
            for row in rows:
                if row.count:
                    results.append(
                        {
                            "namespace_id": str(namespace_id),
                            "prompt_version_id": str(row.prompt_version_id),
                            "query_category": row.query_category or "general",
                            "signal_type": signal_type,
                            "signal_count": row.count,
                            "negative_rate": row.weight / row.total,
                            "confidence": min(1.0, row.count / 100),
                        }
                    )
        return results

    @staticmethod
    def aggregate_and_detect(db, namespace_id):
        ns = db.query(PromptNamespace).filter_by(id=namespace_id).first()
        active = (
            db.query(PromptVersion).filter_by(namespace_id=namespace_id, status="active").first()
        )
        if not ns or not active:
            return []
        policy = ns.iteration_policy or {}
        patterns = db.query(QualityPattern).filter_by(namespace_id=namespace_id).all()
        for pattern in patterns:
            pattern.status = "resolved"
        detected = []
        for row in SignalEngine.get_aggregated_metrics(db, namespace_id):
            if (
                row["prompt_version_id"] != str(active.id)
                or row["signal_count"] < policy.get("min_signals", 5)
                or row["negative_rate"] < policy.get("min_negative_rate", 0.3)
            ):
                continue
            pattern = next(
                (
                    p
                    for p in patterns
                    if p.prompt_version_id == active.id
                    and p.query_category == row["query_category"]
                    and p.signal_type == row["signal_type"]
                ),
                None,
            )
            if not pattern:
                pattern = QualityPattern(
                    namespace_id=namespace_id,
                    prompt_version_id=active.id,
                    pattern_type="high_negative_feedback",
                    query_category=row["query_category"],
                    signal_type=row["signal_type"],
                )
                db.add(pattern)
            pattern.signal_count, pattern.negative_rate, pattern.confidence, pattern.status = (
                row["signal_count"],
                row["negative_rate"],
                row["confidence"],
                "active",
            )
            detected.append(pattern)
        db.commit()
        return detected
