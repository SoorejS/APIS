"""Run with python -m backend.worker. Leased SQL jobs survive API restarts."""

import argparse
import asyncio
import logging
import threading
import time
from datetime import timedelta
from uuid import uuid4
from sqlalchemy import or_, update
from backend.core.config import settings
from backend.core.time import utcnow
from backend.db.database import SessionLocal
from backend.models.models import (
    DurableTask,
    AnalysisJob,
    OptimizationExperiment,
    EvaluationRun,
    PromptNamespace,
    PromptVersion,
    PromptDeployment,
    RateLimitBucket,
    IterationJob,
)
from backend.core.logging import configure_logging

configure_logging()

logger = logging.getLogger("apis.worker")

RESOURCE_MODELS = {
    "analysis": AnalysisJob,
    "optimization": OptimizationExperiment,
    "evaluation": EvaluationRun,
    "iteration": IterationJob,
}


def sync_resource_state(db, task):
    resource = (
        db.get(RESOURCE_MODELS.get(task.kind), task.resource_id)
        if task.kind in RESOURCE_MODELS
        else None
    )
    if resource is not None and task.status in {"queued", "failed"}:
        resource.status = (
            "pending"
            if task.status == "queued" and task.kind in {"evaluation", "iteration"}
            else task.status
        )
        if task.status == "failed":
            resource.error_message = task.error_code


def claim_task(owner):
    now = utcnow()
    eligible = or_(
        DurableTask.status == "queued",
        (DurableTask.status == "running") & (DurableTask.lease_until < now),
    )
    with SessionLocal() as db:
        candidate = (
            db.query(DurableTask)
            .filter(eligible, DurableTask.attempts < 3)
            .order_by(DurableTask.created_at)
            .first()
        )
        if not candidate:
            return None
        result = db.execute(
            update(DurableTask)
            .execution_options(synchronize_session=False)
            .where(DurableTask.id == candidate.id, eligible, DurableTask.attempts < 3)
            .values(
                status="running",
                lease_owner=owner,
                lease_until=now + timedelta(seconds=settings.JOB_LEASE_SECONDS),
                attempts=DurableTask.attempts + 1,
            )
        )
        db.commit()
        return candidate.id if result.rowcount else None


def heartbeat(task_id, owner, stop):
    while not stop.wait(settings.JOB_LEASE_SECONDS / 3):
        with SessionLocal() as db:
            db.execute(
                update(DurableTask)
                .where(
                    DurableTask.id == task_id,
                    DurableTask.lease_owner == owner,
                    DurableTask.status == "running",
                )
                .values(lease_until=utcnow() + timedelta(seconds=settings.JOB_LEASE_SECONDS))
            )
            db.commit()


def run_once():
    owner = uuid4().hex
    task_id = claim_task(owner)
    if not task_id:
        return False
    stop = threading.Event()
    pulse = threading.Thread(target=heartbeat, args=(task_id, owner, stop), daemon=True)
    pulse.start()
    try:
        with SessionLocal() as db:
            task = db.query(DurableTask).filter_by(id=task_id, lease_owner=owner).one()
            db.info["task_lease"] = (task_id, owner)
            if task.kind == "analysis":
                from backend.services.async_worker import execute_analysis_job_sync

                result = execute_analysis_job_sync(task.resource_id, db)
            elif task.kind == "optimization":
                from backend.services.optimization_worker import (
                    execute_optimization_experiment_sync,
                )

                result = execute_optimization_experiment_sync(task.resource_id, db)
            elif task.kind == "iteration":
                from backend.services.iteration_workflow import IterationWorkflow

                job = db.query(IterationJob).filter_by(id=task.resource_id).one()
                result = asyncio.run(
                    IterationWorkflow.run_iteration_flow(db, job.namespace_id, job_id=job.id)
                )
                if result is None:
                    job.status = "cancelled"
                    job.error_message = "Policy no longer eligible"
                    db.commit()
                    result = job
                if result.status == "completed":
                    ns = db.query(PromptNamespace).filter_by(id=job.namespace_id).one()
                    if (ns.iteration_policy or {}).get("autonomous_enabled"):
                        from backend.services.jobs import enqueue

                        evaluation = EvaluationRun(
                            namespace_id=ns.id,
                            active_version_id=job.prompt_version_id,
                            candidate_version_id=job.candidate_version_id,
                            status="pending",
                        )
                        enqueue(db, "evaluation", evaluation, request_key=f"iteration:{job.id}")
                        db.commit()
            elif task.kind == "evaluation":
                from backend.services.evaluator import EvaluatorService

                run = db.query(EvaluationRun).filter_by(id=task.resource_id).one()
                result = asyncio.run(
                    EvaluatorService.run_offline_evaluation(
                        db, run.namespace_id, run.candidate_version_id, run_id=run.id
                    )
                )
            else:
                raise ValueError("Unknown persisted task kind")
            failed = result.status == "failed"
            task.status = (
                "queued" if failed and task.attempts < 3 else "failed" if failed else "completed"
            )
            task.error_code = getattr(result, "error_message", None) if failed else None
            task.completed_at = utcnow() if task.status in {"completed", "failed"} else None
            task.lease_until = None
            sync_resource_state(db, task)
            db.commit()
    except Exception as exc:
        with SessionLocal() as db:
            task = db.query(DurableTask).filter_by(id=task_id, lease_owner=owner).first()
            if task:
                task.status = "queued" if task.attempts < 3 else "failed"
                task.error_code = type(exc).__name__
                task.lease_until = None
                sync_resource_state(db, task)
                db.commit()
        logger.error(
            "job_failed", extra={"task_id": str(task_id), "error_type": type(exc).__name__}
        )
    finally:
        stop.set()
        pulse.join(timeout=2)
    return True


def batched_rows(query, model, batch_size=100):
    """Keyset traversal keeps memory bounded without starving later namespaces."""
    cursor = None
    while True:
        page = query.filter(model.id > cursor) if cursor is not None else query
        rows = page.order_by(model.id).limit(batch_size).all()
        if not rows:
            return
        cursor = rows[-1].id
        yield from rows


def reconcile():
    from backend.services.canary import CanaryService, LIVE_STATES
    from backend.services.drift import DriftDetector
    from backend.services.signal_engine import SignalEngine

    with SessionLocal() as db:
        for ns in batched_rows(db.query(PromptNamespace), PromptNamespace):
            DriftDetector.detect_drift(db, ns.id)
            SignalEngine.aggregate_and_detect(db, ns.id)
            from backend.services.policy import PolicyEngine

            if (
                (ns.iteration_policy or {}).get("autonomous_enabled")
                and not CanaryService.get_active_deployment(db, ns.id)
                and PolicyEngine.should_iterate(db, ns.id)
            ):
                active_tasks = (
                    db.query(DurableTask)
                    .filter_by(namespace_id=ns.id)
                    .filter(DurableTask.status.in_(["queued", "running"]))
                    .count()
                )
                if not active_tasks:
                    from backend.services.jobs import enqueue

                    active = (
                        db.query(PromptVersion).filter_by(namespace_id=ns.id, status="active").one()
                    )
                    enqueue(
                        db,
                        "iteration",
                        IterationJob(
                            namespace_id=ns.id, prompt_version_id=active.id, status="pending"
                        ),
                        request_key=f"auto:{active.id}:{int(time.time()) // 3600}",
                    )
                    db.commit()
        for deployment in batched_rows(
            db.query(PromptDeployment).filter(PromptDeployment.deployment_state.in_(LIVE_STATES)),
            PromptDeployment,
        ):
            CanaryService.check_and_advance(db, deployment.id)
        db.query(RateLimitBucket).filter(RateLimitBucket.expires_at < utcnow()).delete()
        exhausted = batched_rows(
            db.query(DurableTask).filter(
                DurableTask.status == "running",
                DurableTask.lease_until < utcnow(),
                DurableTask.attempts >= 3,
            ),
            DurableTask,
        )
        for task in exhausted:
            task.status = "failed"
            task.error_code = "lease_exhausted"
            task.completed_at = utcnow()
            sync_resource_state(db, task)
        db.commit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    last_reconcile = 0
    while True:
        worked = run_once()
        if time.monotonic() - last_reconcile > 60:
            try:
                reconcile()
            except Exception as exc:
                logger.error("reconcile_failed", extra={"error_type": type(exc).__name__})
            last_reconcile = time.monotonic()
        if args.once:
            return
        if not worked:
            time.sleep(settings.WORKER_POLL_SECONDS)


if __name__ == "__main__":
    main()
