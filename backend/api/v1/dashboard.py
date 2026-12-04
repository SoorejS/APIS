from datetime import datetime, timedelta
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.core.time import utcnow, aware, rfc3339
from backend.models.models import (
    Interaction,
    PromptNamespace,
    PromptVersion,
    PromptDeployment,
    DriftAlert,
    FeedbackSignal,
    DurableTask,
)
from backend.services.feedback_metrics import trusted_feedback

router = APIRouter()


def interaction_query(db, namespace_id=None, provider=None, start_date=None, end_date=None):
    start = aware(start_date) if start_date else utcnow() - timedelta(days=7)
    end = aware(end_date) if end_date else utcnow()
    if start > end or (end - start).days > 366:
        raise HTTPException(422, "Use an ordered time range of no more than 366 days")
    query = db.query(Interaction).filter(
        Interaction.created_at >= start,
        Interaction.created_at <= end,
        Interaction.status.in_(["succeeded", "failed"]),
    )
    if namespace_id:
        query = query.filter_by(namespace_id=namespace_id)
    if provider:
        if provider not in {"openai", "gemini", "claude", "ollama"}:
            raise HTTPException(422, "Unknown provider")
        query = query.filter_by(provider=provider)
    return query, start, end


def grouped_requests(query):
    return [
        {"time": str(day), "requests": count}
        for day, count in query.with_entities(
            func.date(Interaction.created_at), func.count(Interaction.id)
        )
        .group_by(func.date(Interaction.created_at))
        .order_by(func.date(Interaction.created_at))
        .all()
    ]


@router.get("/overview")
def get_dashboard_overview(db: Session = Depends(get_db)):
    query = db.query(Interaction).filter(Interaction.status.in_(["succeeded", "failed"]))
    count = query.count()
    providers = (
        query.with_entities(Interaction.provider, func.count(Interaction.id))
        .group_by(Interaction.provider)
        .all()
    )
    return {
        "observedAt": rfc3339(utcnow()),
        "metrics": {
            "totalRequests": count,
            "recentRequests": query.filter(
                Interaction.created_at >= utcnow() - timedelta(hours=24)
            ).count(),
            "activeNamespaces": db.query(PromptNamespace).count(),
            "activePromptVersions": db.query(PromptVersion).filter_by(status="active").count(),
            "avgLatency": query.with_entities(func.avg(Interaction.latency_ms)).scalar(),
            "activeCanaryRollouts": db.query(PromptDeployment)
            .filter(PromptDeployment.deployment_state.in_(["canary_10", "canary_25", "canary_50"]))
            .count(),
            "driftAlerts": db.query(DriftAlert).filter_by(resolved=False).count(),
            "providerFallbacks": query.filter_by(fallback_used=True).count(),
        },
        "charts": {
            "requestsOverTime": grouped_requests(
                query.filter(Interaction.created_at >= utcnow() - timedelta(days=14))
            ),
            "providerDistribution": [{"name": name, "usage": n} for name, n in providers if name],
        },
    }


@router.get("/activity")
def get_recent_activity(db: Session = Depends(get_db)):
    since = utcnow() - timedelta(hours=24)
    events = []
    for alert in (
        db.query(DriftAlert)
        .filter(DriftAlert.created_at >= since)
        .order_by(DriftAlert.created_at.desc())
        .limit(50)
    ):
        events.append(
            {
                "id": str(alert.id),
                "time": rfc3339(alert.created_at),
                "action": "Drift detected",
                "description": f"{alert.category}: {alert.drift_type}",
                "initials": "DR",
                "status": "warning",
            }
        )
    for dep in (
        db.query(PromptDeployment)
        .filter(PromptDeployment.updated_at >= since)
        .order_by(PromptDeployment.updated_at.desc())
        .limit(50)
    ):
        events.append(
            {
                "id": str(dep.id),
                "time": rfc3339(dep.updated_at),
                "action": dep.deployment_state,
                "description": dep.rollback_reason or f"Rollout at {dep.rollout_percentage}%",
                "initials": "DP",
                "status": "destructive"
                if dep.deployment_state == "rolled_back"
                else "success"
                if dep.deployment_state == "active"
                else "warning",
            }
        )
    return sorted(events, key=lambda e: e["time"] or "", reverse=True)[:50]


@router.get("/runtime")
def get_runtime_metrics(
    namespace_id: UUID | None = None,
    provider: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    db: Session = Depends(get_db),
):
    query, start, end = interaction_query(db, namespace_id, provider, start_date, end_date)
    total = query.count()
    failed = query.filter(Interaction.status != "succeeded").count()
    ids = query.with_entities(Interaction.id).subquery()
    feedback = db.query(FeedbackSignal).filter(
        FeedbackSignal.interaction_id.in_(db.query(ids.c.id)),
        FeedbackSignal.is_adversarial.is_(False),
        FeedbackSignal.weight > 0,
    )
    up = (
        feedback.filter_by(signal_type="thumbs_up")
        .with_entities(func.count(func.distinct(FeedbackSignal.interaction_id)))
        .scalar()
    )
    down = (
        feedback.filter_by(signal_type="thumbs_down")
        .with_entities(func.count(func.distinct(FeedbackSignal.interaction_id)))
        .scalar()
    )
    missing = query.filter(
        (Interaction.input_tokens.is_(None)) | (Interaction.output_tokens.is_(None))
    ).count()
    tokens = (
        query.with_entities(func.sum(Interaction.input_tokens + Interaction.output_tokens)).scalar()
        if not missing
        else None
    )
    latency = [
        {"time": str(day), "latency": value}
        for day, value in query.with_entities(
            func.date(Interaction.created_at), func.avg(Interaction.latency_ms)
        )
        .group_by(func.date(Interaction.created_at))
        .order_by(func.date(Interaction.created_at))
        .all()
    ]
    negative = [
        {"time": str(day), "negative": value}
        for day, value in feedback.filter_by(signal_type="thumbs_down")
        .with_entities(
            func.date(FeedbackSignal.created_at),
            func.count(func.distinct(FeedbackSignal.interaction_id)),
        )
        .group_by(func.date(FeedbackSignal.created_at))
        .order_by(func.date(FeedbackSignal.created_at))
        .all()
    ]
    providers = [
        {"name": name or "unavailable", "usage": n}
        for name, n in query.with_entities(
            Interaction.provider, func.count(Interaction.id)
        ).group_by(Interaction.provider)
    ]
    categories = [
        {"name": name or "general", "value": n}
        for name, n in query.with_entities(
            Interaction.query_category, func.count(Interaction.id)
        ).group_by(Interaction.query_category)
    ]
    return {
        "observedAt": rfc3339(utcnow()),
        "period": {"start": rfc3339(start), "end": rfc3339(end)},
        "metrics": {
            "totalRequests": total,
            "successRate": 100 * (total - failed) / total if total else None,
            "failureRate": 100 * failed / total if total else None,
            "thumbsUp": up,
            "thumbsDown": down,
            "avgLatency": query.with_entities(func.avg(Interaction.latency_ms)).scalar(),
            "totalTokens": tokens,
            "tokenCoverage": (total - missing) / total if total else None,
        },
        "charts": {
            "requestsOverTime": grouped_requests(query),
            "latencyTrend": latency,
            "feedbackTrend": negative,
            "providerDistribution": providers,
            "categoryBreakdown": categories,
        },
    }


@router.get("/prompts")
def get_prompts_timeline(
    namespace_id: UUID | None = None,
    status: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(PromptVersion, PromptNamespace.name).join(
        PromptNamespace, PromptNamespace.id == PromptVersion.namespace_id
    )
    if namespace_id:
        query = query.filter(PromptVersion.namespace_id == namespace_id)
    if status:
        query = query.filter(PromptVersion.status == status)
    rows = query.order_by(PromptVersion.created_at.desc()).offset(offset).limit(limit).all()
    ids = [version.id for version, name in rows]
    deployments = {}
    for dep in (
        db.query(PromptDeployment)
        .filter(PromptDeployment.prompt_version_id.in_(ids))
        .order_by(PromptDeployment.created_at.desc())
        .limit(1000)
    ):
        deployments.setdefault(dep.prompt_version_id, dep)
    result = []
    for version, name in rows:
        dep = deployments.get(version.id)
        deltas = []
        for key, label, unit in [
            ("success_rate_delta", "Success Rate", "pp"),
            ("thumbs_down_delta", "Thumbs Down", "pp"),
            ("latency_delta", "Latency", "ms"),
        ]:
            if (version.success_metrics or {}).get(
                "evaluator_version"
            ) == "observed_canary_v2" and key in version.success_metrics:
                value = version.success_metrics[key]
                deltas.append(
                    {
                        "label": label,
                        "value": f"{value:+.2f}{unit}",
                        "trend": "up" if value > 0 else "down" if value < 0 else "neutral",
                    }
                )
        result.append(
            {
                "id": str(version.id),
                "namespace_id": str(version.namespace_id),
                "namespace": name,
                "version": version.version_string,
                "status": version.status,
                "date": rfc3339(version.created_at),
                "rationale": version.change_rationale or "No change rationale recorded.",
                "prompt": version.content,
                "diff": version.diff_summary or {"added": [], "removed": [], "modified": []},
                "deltas": deltas,
                "deployment": {
                    "percentage": dep.rollout_percentage
                    if dep
                    else 100
                    if version.status == "active"
                    else 0,
                    "outcome": dep.deployment_state if dep else None,
                    "rollbackReason": dep.rollback_reason if dep else None,
                },
            }
        )
    return result


@router.get("/canary")
def get_canary_deployments(
    namespace_id: UUID | None = None,
    deployment_state: str | None = None,
    db: Session = Depends(get_db),
):
    query = (
        db.query(PromptDeployment, PromptVersion.version_string, PromptNamespace.name)
        .join(PromptVersion, PromptVersion.id == PromptDeployment.prompt_version_id)
        .join(PromptNamespace, PromptNamespace.id == PromptDeployment.namespace_id)
        .filter(PromptDeployment.deployment_state != "legacy_unverified")
    )
    if namespace_id:
        query = query.filter(PromptDeployment.namespace_id == namespace_id)
    if deployment_state:
        query = query.filter(PromptDeployment.deployment_state == deployment_state)
    results = []
    for dep, version, name in query.order_by(PromptDeployment.created_at.desc()).limit(100):
        metrics = []
        for key in ["total_interactions", "success_rate", "thumbs_down_rate", "avg_latency_ms"]:
            baseline = (dep.baseline_metrics or {}).get(key)
            current = (dep.current_metrics or {}).get(key)
            if baseline is not None and current is not None:
                delta = current - baseline
                metrics.append(
                    {
                        "name": key.replace("_", " ").title(),
                        "baseline": str(round(baseline, 3)),
                        "current": str(round(current, 3)),
                        "delta": f"{delta:+.3f}",
                        "status": "neutral"
                        if delta == 0
                        else "improvement"
                        if (delta > 0) == (key == "success_rate")
                        else "regression",
                    }
                )
        results.append(
            {
                "id": str(dep.id),
                "namespace": name,
                "version": version,
                "status": "canary"
                if dep.deployment_state.startswith("canary_")
                else dep.deployment_state,
                "stage": dep.deployment_state,
                "traffic": dep.rollout_percentage,
                "duration": f"{max(0, int((utcnow() - aware(dep.created_at)).total_seconds() / 60))} minutes",
                "startedAt": rfc3339(dep.created_at),
                "metrics": metrics,
                "rollbackReason": dep.rollback_reason,
            }
        )
    return results


@router.get("/drift")
def get_drift_metrics(
    namespace_id: UUID | None = None,
    severity: str | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
):
    query = db.query(DriftAlert, PromptNamespace.name).join(
        PromptNamespace, PromptNamespace.id == DriftAlert.namespace_id
    )
    if namespace_id:
        query = query.filter(DriftAlert.namespace_id == namespace_id)
    if severity:
        query = query.filter(DriftAlert.severity == severity)
    if category:
        query = query.filter(DriftAlert.category == category)
    alerts = [
        {
            "id": str(a.id),
            "namespace": name,
            "category": a.category,
            "metric": a.drift_type,
            "severity": a.severity,
            "recommendation": a.recommendation,
            "status": "resolved" if a.resolved else "active",
            "timestamp": rfc3339(a.created_at),
        }
        for a, name in query.order_by(DriftAlert.created_at.desc()).limit(100)
    ]
    interactions, start, end = interaction_query(
        db, namespace_id, start_date=utcnow() - timedelta(days=30)
    )
    if category:
        interactions = interactions.filter_by(query_category=category)
    rows = list(
        interactions.with_entities(
            func.date(Interaction.created_at),
            func.sum(Interaction.latency_ms),
            func.count(Interaction.latency_ms),
        )
        .group_by(func.date(Interaction.created_at))
        .order_by(func.date(Interaction.created_at))
    )
    daily = []
    for day, _, _ in rows:
        stamp = datetime.fromisoformat(str(day)).date()
        point = {"time": str(day)}
        for days in [7, 30]:
            window = [
                row
                for row in rows
                if stamp - timedelta(days=days - 1)
                <= datetime.fromisoformat(str(row[0])).date()
                <= stamp
            ]
            count = sum(row[2] for row in window)
            point[f"rolling{days}d"] = sum(row[1] or 0 for row in window) / count if count else None
        daily.append(point)

    def signal_series(types):
        votes = trusted_feedback(db, types)
        rows = (
            interactions.outerjoin(votes, votes.c.interaction_id == Interaction.id)
            .with_entities(
                func.date(Interaction.created_at),
                func.count(Interaction.id),
                func.coalesce(func.sum(votes.c.weight), 0),
            )
            .group_by(func.date(Interaction.created_at))
            .order_by(func.date(Interaction.created_at))
        )
        return [{"time": str(day), "rate": 100 * weight / total} for day, total, weight in rows]

    return {
        "observedAt": rfc3339(utcnow()),
        "alerts": alerts,
        "charts": {
            "latency": daily,
            "hallucination": signal_series(["hallucination"]),
            "thumbsDown": signal_series(["thumbs_down"]),
        },
    }


@router.get("/operations")
def operations(db: Session = Depends(get_db)):
    tasks = db.query(DurableTask)
    states = dict(
        tasks.with_entities(DurableTask.status, func.count(DurableTask.id))
        .group_by(DurableTask.status)
        .all()
    )
    return {
        "observedAt": rfc3339(utcnow()),
        "jobs": states,
        "oldestQueuedAt": rfc3339(
            tasks.filter_by(status="queued")
            .with_entities(func.min(DurableTask.created_at))
            .scalar()
        ),
        "expiredLeases": tasks.filter(
            DurableTask.status == "running", DurableTask.lease_until < utcnow()
        ).count(),
        "providerFailures": db.query(Interaction)
        .filter(
            Interaction.status == "failed", Interaction.created_at >= utcnow() - timedelta(hours=24)
        )
        .count(),
    }
