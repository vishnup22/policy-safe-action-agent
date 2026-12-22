"""Fixed-window counters shared by every process. Bucket names are hashed: they may name people."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from psa.store.models import RateLimitRow


def _bucket(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def count_hit(db: Session, *parts: str, now: datetime, window: timedelta) -> int:
    """Record one hit and return how many the current window has."""
    fresh = RateLimitRow.window_start <= now - window
    statement = insert(RateLimitRow).values(bucket=_bucket(*parts), window_start=now, count=1)
    statement = statement.on_conflict_do_update(
        index_elements=["bucket"],
        set_={
            "count": case((fresh, 1), else_=RateLimitRow.count + 1),
            "window_start": case((fresh, now), else_=RateLimitRow.window_start),
        },
    ).returning(RateLimitRow.count)
    return db.execute(statement).scalar_one()


def hits(db: Session, *parts: str, now: datetime, window: timedelta) -> int:
    row = db.execute(
        select(RateLimitRow.count).where(
            RateLimitRow.bucket == _bucket(*parts), RateLimitRow.window_start > now - window
        )
    ).scalar_one_or_none()
    return row or 0
