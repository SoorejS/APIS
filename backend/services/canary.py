import hashlib
from sqlalchemy import func, case
from backend.core.config import settings
from backend.core.time import utcnow, aware, rfc3339
from backend.models.models import PromptVersion, Interaction, PromptDeployment, FeedbackSignal
from backend.services.feedback_metrics import trusted_feedback

LIVE_STATES = ("canary_10", "canary_25", "canary_50")


class CanaryService:
    @staticmethod
    def get_active_deployment(db, namespace_id):
        return (
            db.query(PromptDeployment)
            .filter(
                PromptDeployment.namespace_id == namespace_id,
                PromptDeployment.deployment_state.in_(LIVE_STATES),
            )
            .first()
        )

    @staticmethod
    def should_route_to_canary(deployment, subject=None):
        if not deployment or not subject:
            return False
        bucket = (
            int(hashlib.sha256(f"{deployment.id}:{subject}".encode()).hexdigest()[:16], 16) % 100
        )
        return bucket < deployment.rollout_percentage

    @staticmethod
    def evaluate_metrics(db, deployment_id):
        deployment = db.query(PromptDeployment).filter_by(id=deployment_id).first()
        if not deployment:
            return {}
        active = (
            db.query(PromptVersion)
            .filter_by(namespace_id=deployment.namespace_id, status="active")
            .first()
        )
        if not active:
            return {}
        since = deployment.stage_started_at or deployment.created_at
        votes = trusted_feedback(db)
        reviewed = (
            db.query(
                FeedbackSignal.interaction_id.label("interaction_id"),
                func.max(
                    case(
                        (
                            FeedbackSignal.signal_type.in_(
                                ["thumbs_down", "incorrect", "hallucination"]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ).label("failed"),
            )
            .filter(
                FeedbackSignal.signal_type.in_(
                    ["thumbs_up", "thumbs_down", "incorrect", "hallucination"]
                ),
                FeedbackSignal.is_adversarial.is_(False),
                FeedbackSignal.weight > 0,
            )
            .group_by(FeedbackSignal.interaction_id)
            .subquery()
        )

        def measure(version_id):
            query = db.query(Interaction).filter(
                Interaction.prompt_version_id == version_id,
                Interaction.created_at >= since,
                Interaction.status.in_(["succeeded", "failed"]),
            )
            total, latency = query.with_entities(
                func.count(Interaction.id), func.avg(Interaction.latency_ms)
            ).one()
            failed = query.filter(Interaction.status != "succeeded").count()
            negative_count, negative_weight = (
                db.query(
                    func.count(votes.c.interaction_id), func.coalesce(func.sum(votes.c.weight), 0)
                )
                .join(Interaction, Interaction.id == votes.c.interaction_id)
                .filter(
                    Interaction.prompt_version_id == version_id, Interaction.created_at >= since
                )
                .one()
            )
            quality = query.join(reviewed, reviewed.c.interaction_id == Interaction.id)
            categories = {
                category or "general": {"samples": count, "pass_rate": 1 - failures / count}
                for category, count, failures in quality.with_entities(
                    Interaction.query_category,
                    func.count(Interaction.id),
                    func.sum(reviewed.c.failed),
                ).group_by(Interaction.query_category)
            }
            reviewed_count, reviewed_failed = quality.with_entities(
                func.count(Interaction.id), func.coalesce(func.sum(reviewed.c.failed), 0)
            ).one()
            return {
                "total_interactions": total,
                "thumbs_down_rate": negative_weight / total if total else None,
                "avg_latency_ms": latency,
                "success_rate": 1 - failed / total if total else None,
                "quality_observations": reviewed_count,
                "quality_pass_rate": 1 - reviewed_failed / reviewed_count
                if reviewed_count
                else None,
                "categories": categories,
                "negative_observations": negative_count,
                "observed_at": rfc3339(utcnow()),
            }

        return {"baseline": measure(active.id), "candidate": measure(deployment.prompt_version_id)}

    @staticmethod
    def begin(db, namespace_id, prompt_version_id):
        if CanaryService.get_active_deployment(db, namespace_id):
            raise ValueError("A canary is already running for this namespace")
        deployment = PromptDeployment(
            namespace_id=namespace_id,
            prompt_version_id=prompt_version_id,
            deployment_state="canary_10",
            rollout_percentage=10,
            stage_started_at=utcnow(),
        )
        db.add(deployment)
        db.flush()
        return deployment

    @staticmethod
    def check_and_advance(db, deployment_id, custom_metrics=None):
        deployment = (
            db.query(PromptDeployment).filter_by(id=deployment_id).with_for_update().first()
        )
        if not deployment or deployment.deployment_state not in LIVE_STATES:
            return deployment
        # Injected observations are a test-only facility, never accepted by the API.
        if custom_metrics is not None and settings.ENVIRONMENT != "test":
            raise ValueError("Injected canary metrics are restricted to tests")
        metrics = (
            custom_metrics
            if custom_metrics is not None
            else CanaryService.evaluate_metrics(db, deployment_id)
        )
        if not metrics:
            return deployment
        base, cand = metrics.get("baseline", {}), metrics.get("candidate", {})
        deployment.baseline_metrics, deployment.current_metrics = base, cand
        enough = (
            min(base.get("total_interactions", 0), cand.get("total_interactions", 0))
            >= settings.CANARY_MIN_SAMPLES
        )
        observed = utcnow() - aware(deployment.stage_started_at or deployment.created_at)
        if not enough or observed.total_seconds() < settings.CANARY_OBSERVATION_SECONDS:
            db.commit()
            return deployment
        required = ("thumbs_down_rate", "avg_latency_ms", "success_rate")
        if any(base.get(k) is None or cand.get(k) is None for k in required):
            db.commit()
            return deployment
        reason = None
        if cand["success_rate"] < base["success_rate"] - 0.05:
            reason = "generation success rate regressed"
        elif cand["avg_latency_ms"] > max(
            base["avg_latency_ms"] * 1.5, base["avg_latency_ms"] + 100
        ):
            reason = "generation latency regressed"
        elif cand["thumbs_down_rate"] > base["thumbs_down_rate"] + 0.10:
            reason = "trusted negative-feedback rate regressed"
        elif min(
            base.get("quality_observations", 0), cand.get("quality_observations", 0)
        ) < settings.CANARY_MIN_QUALITY_SAMPLES or any(
            group.get("quality_pass_rate") is None for group in [base, cand]
        ):
            db.commit()
            return deployment
        elif cand["quality_pass_rate"] < base["quality_pass_rate"] - 0.05:
            reason = "reviewed quality rate regressed"
        elif any(
            category not in cand.get("categories", {})
            or cand["categories"][category]["samples"] < settings.CANARY_MIN_QUALITY_SAMPLES
            for category in base.get("categories", {})
        ):
            db.commit()
            return deployment
        elif any(
            cand["categories"][category]["pass_rate"] < group["pass_rate"] - 0.05
            for category, group in base.get("categories", {}).items()
            if group["samples"] >= settings.CANARY_MIN_QUALITY_SAMPLES
        ):
            reason = "reviewed category quality regressed"
        if reason:
            (
                deployment.deployment_state,
                deployment.rollout_percentage,
                deployment.rollback_reason,
            ) = "rolled_back", 0, reason
        else:
            states = {
                "canary_10": ("canary_25", 25),
                "canary_25": ("canary_50", 50),
                "canary_50": ("active", 100),
            }
            deployment.deployment_state, deployment.rollout_percentage = states[
                deployment.deployment_state
            ]
            deployment.stage_started_at = utcnow()
            if deployment.deployment_state == "active":
                db.query(PromptVersion).filter_by(
                    namespace_id=deployment.namespace_id, status="active"
                ).update({"status": "archived"})
                db.flush()
                candidate = db.query(PromptVersion).filter_by(id=deployment.prompt_version_id).one()
                candidate.status = "active"
                candidate.success_metrics = {
                    **(candidate.success_metrics or {}),
                    "evaluator_version": "observed_canary_v2",
                    "success_rate_delta": 100 * (cand["success_rate"] - base["success_rate"]),
                    "thumbs_down_delta": 100
                    * (cand["thumbs_down_rate"] - base["thumbs_down_rate"]),
                    "latency_delta": cand["avg_latency_ms"] - base["avg_latency_ms"],
                    "baseline_observations": base["total_interactions"],
                    "candidate_observations": cand["total_interactions"],
                }
        db.commit()
        db.refresh(deployment)
        return deployment
