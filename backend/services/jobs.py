import hashlib
from uuid import uuid4
from fastapi import HTTPException
from datetime import timedelta
from sqlalchemy import update, text
from backend.core.config import settings
from backend.core.time import utcnow
from backend.models.models import DurableTask, RateLimitBucket


def enqueue(db, kind, resource, request_key=None):
    if request_key is not None and (not request_key or len(request_key) > 200):
        raise HTTPException(422, "Idempotency key must contain 1 to 200 characters")
    # Serialize admission across processes in the same transaction as the job.
    # This also prevents simultaneous uses of the same idempotency key racing.
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(418602731)"))
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert

        db.execute(
            insert(RateLimitBucket)
            .values(key="job-admission-lock", count=0, expires_at=utcnow() + timedelta(days=36500))
            .on_conflict_do_nothing(index_elements=["key"])
        )
        db.execute(
            update(RateLimitBucket)
            .where(RateLimitBucket.key == "job-admission-lock")
            .values(count=0)
        )
    else:
        raise RuntimeError("Unsupported queue database dialect")
    principal = db.info.get("principal")
    raw = f"{principal.subject if principal else 'worker'}:{resource.namespace_id}:{kind}:{request_key or uuid4().hex}"
    key = hashlib.sha256(raw.encode()).hexdigest()
    existing = db.query(DurableTask).filter_by(idempotency_key=key).first()
    if existing:
        stored = db.get(type(resource), existing.resource_id)
        ignored = {"_sa_instance_state", "id", "status", "progress"}
        if not stored or any(
            getattr(stored, k) != v for k, v in resource.__dict__.items() if k not in ignored
        ):
            raise HTTPException(409, "Idempotency key was already used for a different request")
        return existing
    active = db.query(DurableTask).filter(DurableTask.status.in_(["queued", "running"])).count()
    if active >= settings.MAX_ACTIVE_JOBS:
        raise HTTPException(429, "Worker queue is at capacity")
    db.add(resource)
    db.flush()
    task = DurableTask(
        namespace_id=resource.namespace_id,
        kind=kind,
        resource_id=resource.id,
        idempotency_key=key,
        status="queued",
    )
    db.add(task)
    return task
