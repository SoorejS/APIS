"""Database-backed request budgets shared by API processes."""

from datetime import timedelta
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException
from backend.core.time import utcnow
from backend.db.database import SessionLocal
from backend.models.models import RateLimitBucket


def consume_budget(key: str, maximum: int, seconds: int):
    now = utcnow()
    bucket_key = f"{key}:{int(now.timestamp()) // seconds}"
    with SessionLocal() as db:
        result = db.execute(
            update(RateLimitBucket)
            .where(RateLimitBucket.key == bucket_key, RateLimitBucket.count < maximum)
            .values(count=RateLimitBucket.count + 1)
        )
        if result.rowcount:
            db.commit()
            return
        try:
            db.add(
                RateLimitBucket(
                    key=bucket_key, count=1, expires_at=now + timedelta(seconds=seconds)
                )
            )
            db.commit()
            return
        except IntegrityError:
            db.rollback()
        result = db.execute(
            update(RateLimitBucket)
            .where(RateLimitBucket.key == bucket_key, RateLimitBucket.count < maximum)
            .values(count=RateLimitBucket.count + 1)
        )
        db.commit()
        if not result.rowcount:
            raise HTTPException(
                429, "Request budget exceeded", headers={"Retry-After": str(seconds)}
            )
